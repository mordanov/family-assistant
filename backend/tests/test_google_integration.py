from datetime import datetime
from typing import Any
from urllib.parse import parse_qs, urlencode, urlparse
from uuid import UUID, uuid4

import pytest

from app.core.errors import ApiError
from app.domains.google.client import GoogleProviderError
from app.domains.google.contracts import (
    GoogleCalendarInfo,
    GoogleEventInfo,
    GoogleIdentity,
    GoogleTokenGrant,
)
from app.domains.google.service import require_calendar_access
from app.domains.identity.models import ROLE_MEMBER, Device, Family, User
from app.domains.identity.sessions import authenticate, issue
from tests.test_identity import API, Env, bearer, enrolled_device
from tests.test_identity import env as env  # noqa: F401


class GoogleFixture:
    scopes = (
        "openid email https://www.googleapis.com/auth/calendar.readonly "
        "https://www.googleapis.com/auth/calendar.events"
    )

    def __init__(self) -> None:
        self.revoked: list[str] = []
        self.event_writes: list[dict[str, str]] = []
        self.create_timeout_after_write = False
        self.patch_timeout_after_write = False
        self.delete_timeout_after_write = False
        self.fail_next_get_event = False
        self.refresh_revoked = False
        self.revoke_error: GoogleProviderError | None = None
        self.identity = GoogleIdentity(subject="google-user-1", email="member@example.test")
        self.calendar_infos = [
            GoogleCalendarInfo(
                provider_calendar_id="primary",
                summary="Private",
                timezone="Europe/Madrid",
                access_role="owner",
            ),
            GoogleCalendarInfo(
                provider_calendar_id="family",
                summary="Family",
                timezone="Europe/Madrid",
                access_role="writer",
            ),
            GoogleCalendarInfo(
                provider_calendar_id="busy",
                summary="Busy",
                timezone="UTC",
                access_role="reader",
            ),
        ]
        self.events = {
            "family": [
                GoogleEventInfo(
                    event_id="lesson-1",
                    summary="Lesson",
                    start_at=datetime.fromisoformat("2027-01-02T10:00:00+01:00"),
                    end_at=datetime.fromisoformat("2027-01-02T11:00:00+01:00"),
                    timezone="Europe/Madrid",
                    etag='"lesson-etag-1"',
                )
            ]
        }

    def authorization_url(self, redirect_uri: str, state: str) -> str:
        return "https://accounts.google.com/o/oauth2/v2/auth?" + urlencode(
            {
                "client_id": "fixture-client-id",
                "redirect_uri": redirect_uri,
                "response_type": "code",
                "scope": self.scopes,
                "state": state,
                "access_type": "offline",
                "prompt": "consent",
            }
        )

    async def exchange_code(self, code: str, redirect_uri: str) -> GoogleTokenGrant:
        assert code == "provider-code"
        assert redirect_uri == "https://assistant.example.test/api/v1/integrations/google/callback"
        return GoogleTokenGrant(
            access_token="fixture-access-token",
            refresh_token="fixture-refresh-token",
            scopes=tuple(self.scopes.split()),
            expires_in=3600,
        )

    async def identify(self, access_token: str) -> GoogleIdentity:
        assert access_token == "fixture-access-token"
        return self.identity

    async def list_calendars(self, access_token: str) -> list[GoogleCalendarInfo]:
        assert access_token in {"fixture-access-token", "refreshed-access-token"}
        return self.calendar_infos

    async def list_events(
        self,
        access_token: str,
        calendar_id: str,
        time_min: datetime,
        time_max: datetime,
        query: str | None = None,
    ) -> list[GoogleEventInfo]:
        assert access_token == "refreshed-access-token"
        return [
            event
            for event in self.events.get(calendar_id, [])
            if event.start_at is not None
            and event.end_at is not None
            and event.start_at < time_max
            and time_min < event.end_at
            and (query is None or query.casefold() in event.summary.casefold())
        ]

    async def get_event(
        self, access_token: str, calendar_id: str, event_id: str
    ) -> GoogleEventInfo | None:
        assert access_token == "refreshed-access-token"
        if self.fail_next_get_event:
            self.fail_next_get_event = False
            raise GoogleProviderError("google_timeout")
        return next(
            (event for event in self.events.get(calendar_id, []) if event.event_id == event_id),
            None,
        )

    async def create_event(
        self, access_token: str, calendar_id: str, event_id: str, payload: dict[str, Any]
    ) -> GoogleEventInfo:
        assert access_token == "refreshed-access-token"
        if any(event.event_id == event_id for event in self.events.get(calendar_id, [])):
            raise GoogleProviderError("google_conflict")
        self.event_writes.append({"operation": "create", "event_id": event_id})
        start = payload["start"]
        end = payload["end"]
        marker = payload["extendedProperties"]["private"]["miveralta_action"]
        event = GoogleEventInfo(
            event_id=event_id,
            summary=payload["summary"],
            start_at=datetime.fromisoformat(start["dateTime"]),
            end_at=datetime.fromisoformat(end["dateTime"]),
            timezone=start["timeZone"],
            etag=f'"{event_id}-etag"',
            action_marker=marker,
        )
        self.events.setdefault(calendar_id, []).append(event)
        if self.create_timeout_after_write:
            self.create_timeout_after_write = False
            self.fail_next_get_event = True
            raise GoogleProviderError("google_timeout")
        return event

    async def patch_event(
        self,
        access_token: str,
        calendar_id: str,
        event_id: str,
        etag: str,
        payload: dict[str, Any],
    ) -> GoogleEventInfo:
        assert access_token == "refreshed-access-token"
        event = await self.get_event(access_token, calendar_id, event_id)
        if event is None or event.etag != etag:
            raise GoogleProviderError("google_conflict")
        self.event_writes.append({"operation": "reschedule", "event_id": event_id})
        changed = GoogleEventInfo(
            event_id=event.event_id,
            summary=payload.get("summary", event.summary),
            start_at=datetime.fromisoformat(payload["start"]["dateTime"]),
            end_at=datetime.fromisoformat(payload["end"]["dateTime"]),
            timezone=payload["start"]["timeZone"],
            etag=f'"{event_id}-etag-2"',
            recurring_event_id=event.recurring_event_id,
        )
        self.events[calendar_id] = [
            changed if item.event_id == event_id else item for item in self.events[calendar_id]
        ]
        if self.patch_timeout_after_write:
            self.patch_timeout_after_write = False
            self.fail_next_get_event = True
            raise GoogleProviderError("google_timeout")
        return changed

    async def delete_event(
        self, access_token: str, calendar_id: str, event_id: str, etag: str
    ) -> None:
        assert access_token == "refreshed-access-token"
        event = await self.get_event(access_token, calendar_id, event_id)
        if event is None or event.etag != etag:
            raise GoogleProviderError("google_conflict")
        self.event_writes.append({"operation": "cancel", "event_id": event_id})
        self.events[calendar_id] = [
            GoogleEventInfo(
                event_id=item.event_id,
                summary=item.summary,
                start_at=item.start_at,
                end_at=item.end_at,
                timezone=item.timezone,
                etag=f'"{item.event_id}-cancelled"',
                status="cancelled",
                recurring_event_id=item.recurring_event_id,
            )
            if item.event_id == event_id
            else item
            for item in self.events[calendar_id]
        ]
        if self.delete_timeout_after_write:
            self.delete_timeout_after_write = False
            self.fail_next_get_event = True
            raise GoogleProviderError("google_timeout")

    async def refresh(self, refresh_token: str) -> GoogleTokenGrant:
        if self.refresh_revoked:
            raise GoogleProviderError("google_invalid_grant", unauthorized=True)
        assert refresh_token == "fixture-refresh-token"
        return GoogleTokenGrant(
            access_token="refreshed-access-token",
            refresh_token=None,
            scopes=tuple(self.scopes.split()),
            expires_in=3600,
        )

    async def revoke(self, refresh_token: str) -> None:
        self.revoked.append(refresh_token)
        if self.revoke_error is not None:
            raise self.revoke_error


def configure_google(env: Env) -> GoogleFixture:
    env.app.state.settings = env.app.state.settings.model_copy(
        update={
            "google_oauth_client_id": "fixture-client-id",
            "google_oauth_client_secret": "fixture-client-secret",
            "google_oauth_redirect_uri": (
                "https://assistant.example.test/api/v1/integrations/google/callback"
            ),
        }
    )
    provider = GoogleFixture()
    env.app.state.google_client = provider
    return provider


async def begin_and_complete(env: Env, headers: dict[str, str]) -> dict[str, object]:
    start = await env.member.post(f"{API}/integrations/google/connect", headers=headers)
    assert start.status_code == 200, start.text
    auth = urlparse(start.json()["authorization_url"])
    query = parse_qs(auth.query)
    state = query["state"][0]
    assert auth.scheme == "https"
    assert auth.netloc == "accounts.google.com"
    assert "https://www.googleapis.com/auth/calendar.readonly" in query["scope"][0]

    callback = await env.member.get(
        f"{API}/integrations/google/callback",
        params={"state": state, "code": "provider-code"},
        follow_redirects=False,
    )
    assert callback.status_code == 302, callback.text
    location = urlparse(callback.headers["location"])
    callback_params = parse_qs(location.query)
    assert location.scheme == "miveralta"
    assert location.netloc == "google-oauth"
    assert set(callback_params) == {"code"}
    return {"state": state, "completion_code": callback_params["code"][0]}


async def device_in_another_family(env: Env) -> str:
    async with env.app.state.db.sessionmaker.begin() as db:
        family = Family(name="Other family", timezone="UTC")
        db.add(family)
        await db.flush()
        user = User(family_id=family.id, display_name="Other member", role=ROLE_MEMBER)
        db.add(user)
        await db.flush()
        device = Device(
            user_id=user.id,
            name="Other family device",
            platform="android",
            app_version="test",
        )
        db.add(device)
        await db.flush()
        session = await issue(db, env.app.state.settings, device)
        return session.access_token


async def test_google_integration_reports_unconfigured_and_requires_member(env: Env) -> None:
    unauthenticated = await env.member.get(f"{API}/integrations/google/status")
    assert unauthenticated.status_code == 401

    member = await enrolled_device(env)
    headers = bearer(member["access_token"])
    status = await env.member.get(f"{API}/integrations/google/status", headers=headers)
    assert status.status_code == 200, status.text
    assert status.json() == {
        "provider": "google",
        "status": "not_configured",
        "connections": [],
    }
    all_status = await env.member.get(f"{API}/integrations", headers=headers)
    google_status = next(item for item in all_status.json() if item["provider"] == "google")
    assert google_status["status"] == "not_configured"

    connect = await env.member.post(f"{API}/integrations/google/connect", headers=headers)
    assert connect.status_code == 503
    assert connect.json()["error"]["code"] == "unavailable"


async def test_google_oauth_state_is_bound_and_callback_code_is_single_use(env: Env) -> None:
    configure_google(env)
    owner = await enrolled_device(env, "Google owner")
    other_device = await enrolled_device(
        env,
        "Google owner second device",
        decision={"type": "attach_device", "user_id": owner["me"]["user"]["id"]},
    )
    owner_headers = bearer(owner["access_token"])
    other_headers = bearer(other_device["access_token"])
    completion = await begin_and_complete(env, owner_headers)

    other_device_redeem = await env.member.post(
        f"{API}/integrations/google/callback/redeem",
        json={"code": completion["completion_code"]},
        headers=other_headers,
    )
    assert other_device_redeem.status_code == 404

    redeemed = await env.member.post(
        f"{API}/integrations/google/callback/redeem",
        json={"code": completion["completion_code"]},
        headers=owner_headers,
    )
    assert redeemed.status_code == 200, redeemed.text
    data = redeemed.json()
    assert data["email"] == "member@example.test"
    assert len(data["calendars"]) == 3
    assert all(not calendar["sharing_enabled"] for calendar in data["calendars"])
    assert all(not calendar["actions_enabled"] for calendar in data["calendars"])

    replay = await env.member.post(
        f"{API}/integrations/google/callback/redeem",
        json={"code": completion["completion_code"]},
        headers=owner_headers,
    )
    assert replay.status_code == 404

    rows = await env.sql(
        "SELECT refresh_token_encrypted FROM google_connections WHERE owner_id = :owner_id",
        owner_id=UUID(owner["me"]["user"]["id"]),
    )
    assert len(rows) == 1
    assert "fixture-refresh-token" not in rows[0][0]


async def test_google_state_replay_expiry_and_foreign_state_are_rejected(env: Env) -> None:
    configure_google(env)
    owner = await enrolled_device(env, "Google owner")
    foreign = await enrolled_device(env, "Google foreign")
    owner_headers = bearer(owner["access_token"])
    foreign_headers = bearer(foreign["access_token"])

    start = await env.member.post(f"{API}/integrations/google/connect", headers=owner_headers)
    query = parse_qs(urlparse(start.json()["authorization_url"]).query)
    state = query["state"][0]
    wrong_state = await env.member.get(
        f"{API}/integrations/google/callback",
        params={"state": "not-the-issued-state", "code": "provider-code"},
        follow_redirects=False,
    )
    assert wrong_state.status_code == 400

    callback = await env.member.get(
        f"{API}/integrations/google/callback",
        params={"state": state, "code": "provider-code"},
        follow_redirects=False,
    )
    assert callback.status_code == 302
    callback_code = parse_qs(urlparse(callback.headers["location"]).query)["code"][0]
    replayed_callback = await env.member.get(
        f"{API}/integrations/google/callback",
        params={"state": state, "code": "provider-code"},
        follow_redirects=False,
    )
    assert replayed_callback.status_code == 400
    denied = await env.member.post(
        f"{API}/integrations/google/callback/redeem",
        json={"code": callback_code},
        headers=foreign_headers,
    )
    assert denied.status_code == 404
    redeemed = await env.member.post(
        f"{API}/integrations/google/callback/redeem",
        json={"code": callback_code},
        headers=owner_headers,
    )
    assert redeemed.status_code == 200

    expired_start = await env.member.post(
        f"{API}/integrations/google/connect", headers=owner_headers
    )
    expired_state = parse_qs(urlparse(expired_start.json()["authorization_url"]).query)["state"][0]
    await env.sql(
        "UPDATE google_oauth_flows SET expires_at = now() - interval '1 second' "
        "WHERE state_hash IS NOT NULL AND status = 'pending'"
    )
    expired = await env.member.get(
        f"{API}/integrations/google/callback",
        params={"state": expired_state, "code": "provider-code"},
        follow_redirects=False,
    )
    assert expired.status_code == 400


async def test_google_callback_completion_code_expires(env: Env) -> None:
    configure_google(env)
    owner = await enrolled_device(env, "Google owner")
    headers = bearer(owner["access_token"])
    completion = await begin_and_complete(env, headers)
    await env.sql(
        "UPDATE google_oauth_flows SET expires_at = now() - interval '1 second' "
        "WHERE status = 'ready'"
    )
    redemption = await env.member.post(
        f"{API}/integrations/google/callback/redeem",
        json={"code": completion["completion_code"]},
        headers=headers,
    )
    assert redemption.status_code == 404


async def test_google_sharing_and_action_permissions_are_explicit_and_capability_checked(
    env: Env,
) -> None:
    configure_google(env)
    owner = await enrolled_device(env, "Google owner")
    family_member = await enrolled_device(env, "Family member")
    owner_headers = bearer(owner["access_token"])
    family_headers = bearer(family_member["access_token"])
    completion = await begin_and_complete(env, owner_headers)
    redeemed = await env.member.post(
        f"{API}/integrations/google/callback/redeem",
        json={"code": completion["completion_code"]},
        headers=owner_headers,
    )
    calendars = {item["summary"]: item for item in redeemed.json()["calendars"]}

    unsupported = await env.member.patch(
        f"{API}/integrations/google/calendars/{calendars['Busy']['id']}",
        json={"sharing_enabled": True, "actions_enabled": True},
        headers=owner_headers,
    )
    assert unsupported.status_code == 409

    family_enable = await env.member.patch(
        f"{API}/integrations/google/calendars/{calendars['Family']['id']}",
        json={"sharing_enabled": True, "actions_enabled": False},
        headers=owner_headers,
    )
    assert family_enable.status_code == 200
    async with env.app.state.db.sessionmaker() as db:
        family_principal = await authenticate(
            db, env.app.state.settings, family_member["access_token"]
        )
        shared_calendar = await require_calendar_access(
            db, family_principal, UUID(calendars["Family"]["id"])
        )
        assert shared_calendar.sharing_enabled
        with pytest.raises(ApiError) as no_action_permission:
            await require_calendar_access(
                db, family_principal, UUID(calendars["Family"]["id"]), for_action=True
            )
        assert no_action_permission.value.status_code == 409
        with pytest.raises(ApiError) as private_calendar:
            await require_calendar_access(db, family_principal, UUID(calendars["Private"]["id"]))
        assert private_calendar.value.status_code == 404

    private_calendars = await env.member.get(
        f"{API}/integrations/google/calendars", headers=family_headers
    )
    assert [item["summary"] for item in private_calendars.json()] == ["Family"]

    action_enable = await env.member.patch(
        f"{API}/integrations/google/calendars/{calendars['Family']['id']}",
        json={"sharing_enabled": True, "actions_enabled": True},
        headers=owner_headers,
    )
    assert action_enable.status_code == 200
    assert action_enable.json()["actions_enabled"] is True
    async with env.app.state.db.sessionmaker() as db:
        family_principal = await authenticate(
            db, env.app.state.settings, family_member["access_token"]
        )
        enabled_calendar = await require_calendar_access(
            db,
            family_principal,
            UUID(calendars["Family"]["id"]),
            for_action=True,
        )
        assert enabled_calendar.actions_enabled


async def test_shared_calendar_event_reads_are_allowed_but_writes_remain_owner_only(
    env: Env,
) -> None:
    configure_google(env)
    owner = await enrolled_device(env, "Google owner")
    family_member = await enrolled_device(env, "Family member")
    owner_headers = bearer(owner["access_token"])
    completion = await begin_and_complete(env, owner_headers)
    redeemed = await env.member.post(
        f"{API}/integrations/google/callback/redeem",
        json={"code": completion["completion_code"]},
        headers=owner_headers,
    )
    calendar = next(item for item in redeemed.json()["calendars"] if item["summary"] == "Family")
    enabled = await env.member.patch(
        f"{API}/integrations/google/calendars/{calendar['id']}",
        json={"sharing_enabled": True, "actions_enabled": False},
        headers=owner_headers,
    )
    assert enabled.status_code == 200

    events = await env.member.get(
        f"{API}/integrations/google/calendars/{calendar['id']}/events",
        params={
            "time_min": "2027-01-02T00:00:00+01:00",
            "time_max": "2027-01-03T00:00:00+01:00",
        },
        headers=bearer(family_member["access_token"]),
    )
    assert events.status_code == 200, events.text
    assert [event["summary"] for event in events.json()] == ["Lesson"]

    write = await env.member.post(
        f"{API}/integrations/google/calendar-actions",
        json={
            "calendar_id": calendar["id"],
            "operation": "create",
            "summary": "Family event",
            "start_at": "2027-01-02T12:00:00+01:00",
            "end_at": "2027-01-02T13:00:00+01:00",
            "timezone": "Europe/Madrid",
        },
        headers={
            **bearer(family_member["access_token"]),
            "Idempotency-Key": str(uuid4()),
        },
    )
    assert write.status_code == 404


async def test_google_refresh_detects_revocation_and_disconnect_erases_token(env: Env) -> None:
    provider = configure_google(env)
    owner = await enrolled_device(env, "Google owner")
    headers = bearer(owner["access_token"])
    completion = await begin_and_complete(env, headers)
    redeemed = await env.member.post(
        f"{API}/integrations/google/callback/redeem",
        json={"code": completion["completion_code"]},
        headers=headers,
    )
    connection_id = redeemed.json()["id"]
    calendars = await env.member.post(
        f"{API}/integrations/google/connections/{connection_id}/refresh-calendars",
        headers=headers,
    )
    assert calendars.status_code == 200

    disconnected = await env.member.delete(
        f"{API}/integrations/google/connections/{connection_id}", headers=headers
    )
    assert disconnected.status_code == 204
    assert provider.revoked == ["fixture-refresh-token"]
    rows = await env.sql(
        "SELECT refresh_token_encrypted, status FROM google_connections WHERE id = :id",
        id=UUID(connection_id),
    )
    assert rows == [(None, "disconnected")]


async def test_google_disconnect_retains_token_and_can_retry_provider_revocation(
    env: Env,
) -> None:
    provider = configure_google(env)
    owner = await enrolled_device(env, "Google owner")
    headers = bearer(owner["access_token"])
    completion = await begin_and_complete(env, headers)
    redeemed = await env.member.post(
        f"{API}/integrations/google/callback/redeem",
        json={"code": completion["completion_code"]},
        headers=headers,
    )
    connection_id = UUID(redeemed.json()["id"])
    family_calendar = next(
        item for item in redeemed.json()["calendars"] if item["summary"] == "Family"
    )
    calendar_id = UUID(family_calendar["id"])
    enabled = await env.member.patch(
        f"{API}/integrations/google/calendars/{calendar_id}",
        json={"sharing_enabled": True, "actions_enabled": True},
        headers=headers,
    )
    assert enabled.status_code == 200
    provider.revoke_error = GoogleProviderError("google_unavailable")

    disconnected = await env.member.delete(
        f"{API}/integrations/google/connections/{connection_id}", headers=headers
    )

    assert disconnected.status_code == 503
    connection_rows = await env.sql(
        "SELECT refresh_token_encrypted, status FROM google_connections WHERE id = :id",
        id=connection_id,
    )
    assert connection_rows[0][0] is not None
    assert connection_rows[0][1] == "revocation_pending"
    calendar_rows = await env.sql(
        "SELECT sharing_enabled, actions_enabled FROM google_calendars WHERE id = :id",
        id=calendar_id,
    )
    assert calendar_rows == [(False, False)]
    connection_status = await env.member.get(f"{API}/integrations/google/status", headers=headers)
    assert connection_status.json()["connections"][0]["status"] == "revocation_pending"
    reconnect = await env.member.post(f"{API}/integrations/google/connect", headers=headers)
    assert reconnect.status_code == 409

    provider.revoke_error = None
    retried = await env.member.delete(
        f"{API}/integrations/google/connections/{connection_id}", headers=headers
    )
    assert retried.status_code == 204
    rows = await env.sql(
        "SELECT refresh_token_encrypted, status FROM google_connections WHERE id = :id",
        id=connection_id,
    )
    assert rows == [(None, "disconnected")]
    assert provider.revoked == ["fixture-refresh-token", "fixture-refresh-token"]


async def test_calendar_event_create_requires_confirmation_and_is_idempotent(env: Env) -> None:
    provider = configure_google(env)
    owner = bearer((await enrolled_device(env, "Calendar action owner"))["access_token"])
    completion = await begin_and_complete(env, owner)
    redeemed = await env.member.post(
        f"{API}/integrations/google/callback/redeem",
        json={"code": completion["completion_code"]},
        headers=owner,
    )
    family_calendar = next(
        item for item in redeemed.json()["calendars"] if item["summary"] == "Family"
    )
    calendar_id = family_calendar["id"]
    enabled = await env.member.patch(
        f"{API}/integrations/google/calendars/{calendar_id}",
        json={"sharing_enabled": False, "actions_enabled": True},
        headers=owner,
    )
    assert enabled.status_code == 200

    search = await env.member.get(
        f"{API}/integrations/google/calendars/{calendar_id}/events",
        params={
            "time_min": "2027-01-02T00:00:00+01:00",
            "time_max": "2027-01-03T00:00:00+01:00",
        },
        headers=owner,
    )
    assert search.status_code == 200
    assert [item["summary"] for item in search.json()] == ["Lesson"]

    start_at = "2027-01-02T10:30:00+01:00"
    end_at = "2027-01-02T11:30:00+01:00"
    idempotency_key = str(uuid4())
    create_body = {
        "calendar_id": calendar_id,
        "operation": "create",
        "summary": "Music lesson",
        "start_at": start_at,
        "end_at": end_at,
        "timezone": "Europe/Madrid",
    }
    staged = await env.member.post(
        f"{API}/integrations/google/calendar-actions",
        json=create_body,
        headers={**owner, "Idempotency-Key": idempotency_key},
    )
    assert staged.status_code == 201
    assert staged.json()["status"] == "pending"
    assert [item["summary"] for item in staged.json()["conflicts"]] == ["Lesson"]
    assert provider.event_writes == []
    replayed_stage = await env.member.post(
        f"{API}/integrations/google/calendar-actions",
        json=create_body,
        headers={**owner, "Idempotency-Key": idempotency_key},
    )
    assert replayed_stage.status_code == 200
    assert replayed_stage.json()["id"] == staged.json()["id"]

    action_id = staged.json()["id"]
    body = {"action_digest": staged.json()["action_digest"]}
    provider.create_timeout_after_write = True
    unknown = await env.member.post(
        f"{API}/integrations/google/calendar-actions/{action_id}/resolve",
        json=body,
        headers=owner,
    )
    assert unknown.status_code == 200
    assert unknown.json()["status"] == "outcome_unknown"
    assert len(provider.event_writes) == 1
    confirmed = await env.member.post(
        f"{API}/integrations/google/calendar-actions/{action_id}/resolve",
        json=body,
        headers=owner,
    )
    replayed = await env.member.post(
        f"{API}/integrations/google/calendar-actions/{action_id}/resolve",
        json=body,
        headers=owner,
    )
    assert confirmed.status_code == 200
    assert confirmed.json()["status"] == "succeeded"
    assert replayed.json() == confirmed.json()
    assert len(provider.event_writes) == 1
    assert provider.event_writes[0]["event_id"] == confirmed.json()["result_event"]["event_id"]
    assert confirmed.json()["result_event"]["start_at"].startswith("2027-01-02T10:30:00")


async def test_calendar_series_action_rechecks_selected_occurrence_before_writing(env: Env) -> None:
    provider = configure_google(env)
    owner = bearer((await enrolled_device(env, "Calendar series owner"))["access_token"])
    completion = await begin_and_complete(env, owner)
    redeemed = await env.member.post(
        f"{API}/integrations/google/callback/redeem",
        json={"code": completion["completion_code"]},
        headers=owner,
    )
    calendar = next(item for item in redeemed.json()["calendars"] if item["summary"] == "Family")
    calendar_id = calendar["id"]
    await env.member.patch(
        f"{API}/integrations/google/calendars/{calendar_id}",
        json={"sharing_enabled": False, "actions_enabled": True},
        headers=owner,
    )

    occurrence = GoogleEventInfo(
        event_id="weekly-occurrence",
        summary="Piano lesson",
        start_at=datetime.fromisoformat("2027-01-09T10:00:00+01:00"),
        end_at=datetime.fromisoformat("2027-01-09T11:00:00+01:00"),
        timezone="Europe/Madrid",
        etag='"occurrence-etag-1"',
        recurring_event_id="weekly-series",
    )
    provider.events["family"].append(occurrence)
    provider.events["family"].append(
        GoogleEventInfo(
            event_id="weekly-series",
            summary="Piano lesson",
            start_at=datetime.fromisoformat("2027-01-02T10:00:00+01:00"),
            end_at=datetime.fromisoformat("2027-01-02T11:00:00+01:00"),
            timezone="Europe/Madrid",
            etag='"series-etag-1"',
        )
    )
    staged = await env.member.post(
        f"{API}/integrations/google/calendar-actions",
        json={
            "calendar_id": calendar_id,
            "operation": "reschedule",
            "event_id": occurrence.event_id,
            "expected_etag": occurrence.etag,
            "scope": "series",
            "start_at": "2027-01-09T12:00:00+01:00",
            "end_at": "2027-01-09T13:00:00+01:00",
            "timezone": "Europe/Madrid",
        },
        headers={**owner, "Idempotency-Key": str(uuid4())},
    )
    assert staged.status_code == 201
    assert staged.json()["conflicts"] == []

    provider.events["family"][1] = GoogleEventInfo(
        event_id=occurrence.event_id,
        summary=occurrence.summary,
        start_at=occurrence.start_at,
        end_at=occurrence.end_at,
        timezone=occurrence.timezone,
        etag='"occurrence-etag-2"',
        recurring_event_id=occurrence.recurring_event_id,
    )
    confirmed = await env.member.post(
        f"{API}/integrations/google/calendar-actions/{staged.json()['id']}/resolve",
        json={"action_digest": staged.json()["action_digest"]},
        headers=owner,
    )

    assert confirmed.status_code == 200
    assert confirmed.json()["status"] == "stale"
    assert confirmed.json()["failure_code"] == "google_event_changed"
    assert provider.event_writes == []


async def test_calendar_update_and_cancel_reconcile_uncertain_provider_outcomes(env: Env) -> None:
    provider = configure_google(env)
    owner = bearer((await enrolled_device(env, "Calendar recovery owner"))["access_token"])
    completion = await begin_and_complete(env, owner)
    redeemed = await env.member.post(
        f"{API}/integrations/google/callback/redeem",
        json={"code": completion["completion_code"]},
        headers=owner,
    )
    calendar = next(item for item in redeemed.json()["calendars"] if item["summary"] == "Family")
    calendar_id = calendar["id"]
    await env.member.patch(
        f"{API}/integrations/google/calendars/{calendar_id}",
        json={"sharing_enabled": False, "actions_enabled": True},
        headers=owner,
    )
    provider.events["family"].append(
        GoogleEventInfo(
            event_id="appointment-1",
            summary="Appointment",
            start_at=datetime.fromisoformat("2027-01-02T12:00:00+01:00"),
            end_at=datetime.fromisoformat("2027-01-02T13:00:00+01:00"),
            timezone="Europe/Madrid",
            etag='"appointment-etag-1"',
        )
    )

    staged_reschedule = await env.member.post(
        f"{API}/integrations/google/calendar-actions",
        json={
            "calendar_id": calendar_id,
            "operation": "reschedule",
            "event_id": "appointment-1",
            "expected_etag": '"appointment-etag-1"',
            "summary": "Appointment",
            "start_at": "2027-01-02T14:00:00+01:00",
            "end_at": "2027-01-02T15:00:00+01:00",
            "timezone": "Europe/Madrid",
        },
        headers={**owner, "Idempotency-Key": str(uuid4())},
    )
    provider.patch_timeout_after_write = True
    unknown_reschedule = await env.member.post(
        f"{API}/integrations/google/calendar-actions/{staged_reschedule.json()['id']}/resolve",
        json={"action_digest": staged_reschedule.json()["action_digest"]},
        headers=owner,
    )
    assert unknown_reschedule.json()["status"] == "outcome_unknown"
    confirmed_reschedule = await env.member.post(
        f"{API}/integrations/google/calendar-actions/{staged_reschedule.json()['id']}/resolve",
        json={"action_digest": staged_reschedule.json()["action_digest"]},
        headers=owner,
    )
    assert confirmed_reschedule.json()["status"] == "succeeded"
    assert confirmed_reschedule.json()["result_event"]["start_at"].startswith("2027-01-02T14:00:00")

    staged_cancel = await env.member.post(
        f"{API}/integrations/google/calendar-actions",
        json={
            "calendar_id": calendar_id,
            "operation": "cancel",
            "event_id": "appointment-1",
            "expected_etag": confirmed_reschedule.json()["result_event"]["etag"],
        },
        headers={**owner, "Idempotency-Key": str(uuid4())},
    )
    provider.delete_timeout_after_write = True
    unknown_cancel = await env.member.post(
        f"{API}/integrations/google/calendar-actions/{staged_cancel.json()['id']}/resolve",
        json={"action_digest": staged_cancel.json()["action_digest"]},
        headers=owner,
    )
    assert unknown_cancel.json()["status"] == "outcome_unknown"
    confirmed_cancel = await env.member.post(
        f"{API}/integrations/google/calendar-actions/{staged_cancel.json()['id']}/resolve",
        json={"action_digest": staged_cancel.json()["action_digest"]},
        headers=owner,
    )

    assert confirmed_cancel.json()["status"] == "succeeded"
    assert [write["operation"] for write in provider.event_writes] == ["reschedule", "cancel"]


async def test_google_revocation_disables_shared_calendar_access(env: Env) -> None:
    provider = configure_google(env)
    owner = await enrolled_device(env, "Google owner")
    headers = bearer(owner["access_token"])
    completion = await begin_and_complete(env, headers)
    redeemed = await env.member.post(
        f"{API}/integrations/google/callback/redeem",
        json={"code": completion["completion_code"]},
        headers=headers,
    )
    calendar = next(item for item in redeemed.json()["calendars"] if item["summary"] == "Family")
    enabled = await env.member.patch(
        f"{API}/integrations/google/calendars/{calendar['id']}",
        json={"sharing_enabled": True, "actions_enabled": True},
        headers=headers,
    )
    assert enabled.status_code == 200
    provider.refresh_revoked = True
    refreshed = await env.member.post(
        f"{API}/integrations/google/connections/{redeemed.json()['id']}/refresh-calendars",
        headers=headers,
    )
    assert refreshed.status_code == 503

    status = await env.member.get(f"{API}/integrations/google/status", headers=headers)
    assert status.json()["status"] == "needs_reauth"
    family_calendars = await env.member.get(f"{API}/integrations/google/calendars", headers=headers)
    assert family_calendars.json() == []
    rows = await env.sql(
        "SELECT refresh_token_encrypted, status FROM google_connections WHERE id = :id",
        id=UUID(redeemed.json()["id"]),
    )
    assert rows == [(None, "needs_reauth")]


async def test_google_discovery_revoking_calendar_capability_disables_permissions(env: Env) -> None:
    provider = configure_google(env)
    owner = await enrolled_device(env, "Google owner")
    family_member = await enrolled_device(env, "Family member")
    owner_headers = bearer(owner["access_token"])
    family_headers = bearer(family_member["access_token"])
    completion = await begin_and_complete(env, owner_headers)
    redeemed = await env.member.post(
        f"{API}/integrations/google/callback/redeem",
        json={"code": completion["completion_code"]},
        headers=owner_headers,
    )
    family_calendar = next(
        item for item in redeemed.json()["calendars"] if item["summary"] == "Family"
    )
    enabled = await env.member.patch(
        f"{API}/integrations/google/calendars/{family_calendar['id']}",
        json={"sharing_enabled": True, "actions_enabled": True},
        headers=owner_headers,
    )
    assert enabled.status_code == 200
    provider.calendar_infos = [
        GoogleCalendarInfo(
            provider_calendar_id="family",
            summary="Family",
            timezone="Europe/Madrid",
            access_role="freeBusyReader",
        )
    ]
    refreshed = await env.member.post(
        f"{API}/integrations/google/connections/{redeemed.json()['id']}/refresh-calendars",
        headers=owner_headers,
    )
    assert refreshed.status_code == 200
    owner_calendar = refreshed.json()[0]
    assert owner_calendar["sharing_enabled"] is False
    assert owner_calendar["actions_enabled"] is False

    family_view = await env.member.get(
        f"{API}/integrations/google/calendars", headers=family_headers
    )
    assert family_view.json() == []
    cannot_share = await env.member.patch(
        f"{API}/integrations/google/calendars/{family_calendar['id']}",
        json={"sharing_enabled": True, "actions_enabled": False},
        headers=owner_headers,
    )
    assert cannot_share.status_code == 409


async def test_google_connection_and_calendars_are_owner_and_family_scoped(env: Env) -> None:
    configure_google(env)
    owner = await enrolled_device(env, "Google owner")
    other_family_token = await device_in_another_family(env)
    owner_headers = bearer(owner["access_token"])
    completion = await begin_and_complete(env, owner_headers)
    redeemed = await env.member.post(
        f"{API}/integrations/google/callback/redeem",
        json={"code": completion["completion_code"]},
        headers=owner_headers,
    )
    connection_id = redeemed.json()["id"]
    family_calendar = next(
        item for item in redeemed.json()["calendars"] if item["summary"] == "Family"
    )
    enabled = await env.member.patch(
        f"{API}/integrations/google/calendars/{family_calendar['id']}",
        json={"sharing_enabled": True, "actions_enabled": False},
        headers=owner_headers,
    )
    assert enabled.status_code == 200
    foreign_headers = bearer(other_family_token)

    hidden = await env.member.get(f"{API}/integrations/google/connections", headers=foreign_headers)
    assert hidden.status_code == 200
    assert hidden.json() == []
    calendars = await env.member.get(
        f"{API}/integrations/google/calendars", headers=foreign_headers
    )
    assert calendars.json() == []

    disconnect = await env.member.delete(
        f"{API}/integrations/google/connections/{connection_id}", headers=foreign_headers
    )
    assert disconnect.status_code == 404


async def test_google_connection_list_reports_multiple_accounts(env: Env) -> None:
    provider = configure_google(env)
    owner = await enrolled_device(env, "Google owner")
    headers = bearer(owner["access_token"])
    first = await begin_and_complete(env, headers)
    first_redeem = await env.member.post(
        f"{API}/integrations/google/callback/redeem",
        json={"code": first["completion_code"]},
        headers=headers,
    )
    assert first_redeem.status_code == 200

    provider.identity = GoogleIdentity(subject="google-user-2", email="second@example.test")
    second = await begin_and_complete(env, headers)
    second_redeem = await env.member.post(
        f"{API}/integrations/google/callback/redeem",
        json={"code": second["completion_code"]},
        headers=headers,
    )
    assert second_redeem.status_code == 200
    connections = await env.member.get(f"{API}/integrations/google/connections", headers=headers)
    assert {item["email"] for item in connections.json()} == {
        "member@example.test",
        "second@example.test",
    }
