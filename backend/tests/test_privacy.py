import json
import uuid
from datetime import timedelta
from io import BytesIO
from pathlib import Path
from zipfile import ZipFile

import pytest

from app.core.clock import utcnow
from app.domains.capture.attachments import attachment_path
from app.domains.google.crypto import encrypt_refresh_token
from app.domains.google.models import (
    GoogleCalendarEventRefRow,
    GoogleCalendarRow,
    GoogleConnectionRow,
)
from app.domains.identity import audit
from app.domains.movies.models import MovieActionRow
from app.domains.notifications.models import (
    NotificationDeliveryRow,
    PushRegistrationRow,
    ReminderActionReceiptRow,
    ReminderRow,
)
from app.domains.privacy.processing import process_once, prune_expired_data
from app.domains.recipes.models import RecipeDraftRow
from tests.test_identity import API, Env, admin_post, bearer, enrolled_device
from tests.test_identity import env as env  # noqa: F401


class GoogleRevocationRecorder:
    def __init__(self) -> None:
        self.tokens: list[str] = []

    async def revoke(self, refresh_token: str) -> None:
        self.tokens.append(refresh_token)


class FailingGoogleRevocationRecorder:
    async def revoke(self, refresh_token: str) -> None:
        raise RuntimeError("Google revocation unavailable")


@pytest.mark.parametrize("operation", ["export", "delete"])
async def test_user_privacy_request_is_idempotent_and_private_to_requester(
    env: Env, operation: str
) -> None:
    member = await enrolled_device(env)
    key = uuid.uuid4()
    headers = {**bearer(member["access_token"]), "Idempotency-Key": str(key)}
    body = {"operation": operation, "scope": "user"}

    created = await env.member.post(f"{API}/privacy/requests", json=body, headers=headers)
    assert created.status_code == 202, created.text
    request_id = created.json()["id"]
    assert created.json()["operation"] == operation
    assert created.json()["scope"] == "user"

    replay = await env.member.post(f"{API}/privacy/requests", json=body, headers=headers)
    assert replay.status_code == 202
    assert replay.json()["id"] == request_id

    mismatch = await env.member.post(
        f"{API}/privacy/requests",
        json={"operation": "export" if operation == "delete" else "delete", "scope": "user"},
        headers=headers,
    )
    assert mismatch.status_code == 409

    other = await enrolled_device(env, "Other")
    denied = await env.member.get(
        f"{API}/privacy/requests/{request_id}", headers=bearer(other["access_token"])
    )
    assert denied.status_code == 404


async def test_user_deletion_requires_exact_confirmation_and_revokes_session(env: Env) -> None:
    member = await enrolled_device(env)
    headers = {
        **bearer(member["access_token"]),
        "Idempotency-Key": str(uuid.uuid4()),
    }
    created = await env.member.post(
        f"{API}/privacy/requests",
        json={"operation": "delete", "scope": "user"},
        headers=headers,
    )
    request_id = created.json()["id"]
    action_digest = created.json()["action_digest"]

    wrong = await env.member.post(
        f"{API}/privacy/requests/{request_id}/confirm",
        json={"action_digest": "0" * 64},
        headers=bearer(member["access_token"]),
    )
    assert wrong.status_code == 409
    still_pending = await env.member.get(
        f"{API}/privacy/requests/{request_id}",
        headers=bearer(member["access_token"]),
    )
    assert still_pending.json()["status"] == "awaiting_confirmation"

    confirmed = await env.member.post(
        f"{API}/privacy/requests/{request_id}/confirm",
        json={"action_digest": action_digest},
        headers=bearer(member["access_token"]),
    )
    assert confirmed.status_code == 202, confirmed.text
    assert confirmed.json()["status"] == "pending"
    revoked = await env.member.get(f"{API}/auth/me", headers=bearer(member["access_token"]))
    assert revoked.status_code == 401


async def test_user_deletion_reports_external_records_that_remain(env: Env) -> None:
    member = await enrolled_device(env)
    user_id = uuid.UUID(member["me"]["user"]["id"])
    family_id = uuid.UUID(member["me"]["family"]["id"])
    async with env.app.state.db.sessionmaker.begin() as db:
        db.add(
            RecipeDraftRow(
                family_id=family_id,
                owner_id=user_id,
                normalized_draft={"title": "Partner recipe"},
                status="saved",
                partner_recipe_id=41,
                partner_version=3,
                partner_canonical_url="https://kitchen.example/recipes/41",
            )
        )
        db.add(
            MovieActionRow(
                family_id=family_id,
                owner_id=user_id,
                tmdb_id=7,
                tmdb_type="movie",
                category="family_movie",
                request_hash="a" * 64,
                idempotency_key=uuid.uuid4(),
                action_digest="b" * 64,
                status="succeeded",
                result_media_id=uuid.uuid4(),
                result_created=True,
                result_canonical_url="https://movies.example/media/7",
                expires_at=utcnow() + timedelta(days=1),
                completed_at=utcnow(),
            )
        )
        connection = GoogleConnectionRow(
            family_id=family_id,
            owner_id=user_id,
            provider_subject="google-subject",
            email="member@example.test",
            refresh_token_encrypted=encrypt_refresh_token(env.app.state.settings, "refresh-token"),
            granted_scopes="calendar",
        )
        db.add(connection)
        await db.flush()
        calendar = GoogleCalendarRow(
            connection_id=connection.id,
            provider_calendar_id="primary",
            summary="Calendar",
            access_role="owner",
        )
        db.add(calendar)
        await db.flush()
        db.add(
            GoogleCalendarEventRefRow(
                family_id=family_id,
                owner_id=user_id,
                connection_id=connection.id,
                calendar_id=calendar.id,
                provider_event_id="external-event",
                scope="occurrence",
                etag="etag",
                status="active",
            )
        )

    created = await env.member.post(
        f"{API}/privacy/requests",
        json={"operation": "delete", "scope": "user"},
        headers={
            **bearer(member["access_token"]),
            "Idempotency-Key": str(uuid.uuid4()),
        },
    )
    confirmed = await env.member.post(
        f"{API}/privacy/requests/{created.json()['id']}/confirm",
        json={"action_digest": created.json()["action_digest"]},
        headers=bearer(member["access_token"]),
    )
    assert confirmed.status_code == 202, confirmed.text
    assert confirmed.json()["partner_data_remaining"] == [
        "kitchen",
        "movies",
        "google_calendar",
    ]
    google_provider = GoogleRevocationRecorder()
    for _ in range(20):
        state = await env.sql(
            "SELECT status FROM privacy_requests WHERE id = :id",
            id=created.json()["id"],
        )
        if state == [("completed",)]:
            break
        assert await process_once(env.app.state.db, env.app.state.settings, google_provider)
    assert state == [("completed",)]
    assert google_provider.tokens == ["refresh-token"]
    for query in (
        "SELECT count(*) FROM recipe_drafts",
        "SELECT count(*) FROM movie_actions",
        "SELECT count(*) FROM google_calendar_event_refs",
        "SELECT count(*) FROM google_connections",
    ):
        remaining = await env.sql(query)
        assert remaining == [(0,)]
    report = await env.sql(
        "SELECT metadata -> 'partner_data_remaining' FROM privacy_requests WHERE id = :id",
        id=created.json()["id"],
    )
    assert report == [(["kitchen", "movies", "google_calendar"],)]


async def test_google_revocation_failure_preserves_user_deletion_data(env: Env) -> None:
    member = await enrolled_device(env)
    user_id = uuid.UUID(member["me"]["user"]["id"])
    family_id = uuid.UUID(member["me"]["family"]["id"])
    async with env.app.state.db.sessionmaker.begin() as db:
        db.add(
            GoogleConnectionRow(
                family_id=family_id,
                owner_id=user_id,
                provider_subject="google-subject",
                email="member@example.test",
                refresh_token_encrypted=encrypt_refresh_token(
                    env.app.state.settings, "refresh-token"
                ),
                granted_scopes="calendar",
            )
        )

    created = await env.member.post(
        f"{API}/privacy/requests",
        json={"operation": "delete", "scope": "user"},
        headers={
            **bearer(member["access_token"]),
            "Idempotency-Key": str(uuid.uuid4()),
        },
    )
    confirmed = await env.member.post(
        f"{API}/privacy/requests/{created.json()['id']}/confirm",
        json={"action_digest": created.json()["action_digest"]},
        headers=bearer(member["access_token"]),
    )
    assert confirmed.status_code == 202, confirmed.text

    assert await process_once(
        env.app.state.db,
        env.app.state.settings,
        FailingGoogleRevocationRecorder(),
    )
    state = await env.sql(
        "SELECT status FROM privacy_requests WHERE id = :id",
        id=created.json()["id"],
    )
    assert state == [("pending",)]
    assert await env.sql("SELECT count(*) FROM google_connections") == [(1,)]


async def test_failed_user_deletion_can_be_retried_by_admin(env: Env) -> None:
    member = await enrolled_device(env)
    user_id = uuid.UUID(member["me"]["user"]["id"])
    family_id = uuid.UUID(member["me"]["family"]["id"])
    async with env.app.state.db.sessionmaker.begin() as db:
        db.add(
            GoogleConnectionRow(
                family_id=family_id,
                owner_id=user_id,
                provider_subject="google-subject",
                email="member@example.test",
                refresh_token_encrypted=encrypt_refresh_token(
                    env.app.state.settings, "refresh-token"
                ),
                granted_scopes="calendar",
            )
        )

    created = await env.member.post(
        f"{API}/privacy/requests",
        json={"operation": "delete", "scope": "user"},
        headers={
            **bearer(member["access_token"]),
            "Idempotency-Key": str(uuid.uuid4()),
        },
    )
    request_id = created.json()["id"]
    confirmed = await env.member.post(
        f"{API}/privacy/requests/{request_id}/confirm",
        json={"action_digest": created.json()["action_digest"]},
        headers=bearer(member["access_token"]),
    )
    assert confirmed.status_code == 202, confirmed.text

    await env.sql(
        "UPDATE privacy_requests SET status = 'failed', "
        "failure_code = 'privacy_processing_failed' WHERE id = :id",
        id=request_id,
    )
    await env.sql(
        "UPDATE jobs SET status = 'failed', attempts = max_attempts, completed_at = now() "
        "WHERE dedupe_key = :dedupe_key",
        dedupe_key=f"privacy.process:{request_id}",
    )
    failed = await env.sql(
        "SELECT status, failure_code FROM privacy_requests WHERE id = :id",
        id=request_id,
    )
    assert failed == [("failed", "privacy_processing_failed")]

    failed_requests = await env.admin.get(f"{API}/admin/privacy/requests/failed")
    assert failed_requests.status_code == 200, failed_requests.text
    assert [item["id"] for item in failed_requests.json()] == [request_id]

    retried = await admin_post(env, f"/privacy/requests/{request_id}/retry")
    assert retried.status_code == 202, retried.text
    assert retried.json()["status"] == "pending"
    assert retried.json()["failure_code"] is None
    await env.sql(
        "UPDATE jobs SET priority = 100 WHERE status = 'pending' "
        "AND payload ->> 'request_id' = :request_id",
        request_id=request_id,
    )
    assert await process_once(
        env.app.state.db,
        env.app.state.settings,
        GoogleRevocationRecorder(),
    )
    completed = await env.sql(
        "SELECT status FROM privacy_requests WHERE id = :id",
        id=request_id,
    )
    assert completed == [("completed",)]
    assert await env.sql("SELECT count(*) FROM google_connections") == [(0,)]


async def test_user_export_contains_own_private_capture_and_excludes_another_member(
    env: Env,
) -> None:
    owner = await enrolled_device(env)
    other = await enrolled_device(env, "Other")
    for session, text_value in (
        (owner, "owner-private-note"),
        (other, "other-private-note"),
    ):
        response = await env.member.post(
            f"{API}/captures",
            json={
                "source": "chat_text",
                "text": text_value,
                "client_created_at": "2026-12-08T12:00:00Z",
            },
            headers={
                **bearer(session["access_token"]),
                "Idempotency-Key": str(uuid.uuid4()),
            },
        )
        assert response.status_code == 202, response.text
    for session, item_name in ((owner, "owner-apples"), (other, "other-pears")):
        response = await env.member.post(
            f"{API}/shopping/items",
            json={"name": item_name},
            headers={
                **bearer(session["access_token"]),
                "Idempotency-Key": str(uuid.uuid4()),
            },
        )
        assert response.status_code == 201, response.text

    created = await env.member.post(
        f"{API}/privacy/requests",
        json={"operation": "export", "scope": "user"},
        headers={
            **bearer(owner["access_token"]),
            "Idempotency-Key": str(uuid.uuid4()),
        },
    )
    request_id = created.json()["id"]

    for _ in range(20):
        state = await env.sql(
            "SELECT status FROM privacy_requests WHERE id = :id",
            id=request_id,
        )
        if state == [("completed",)]:
            break
        assert await process_once(env.app.state.db, env.app.state.settings)
    assert state == [("completed",)]

    download = await env.member.get(
        f"{API}/privacy/requests/{request_id}/download",
        headers=bearer(owner["access_token"]),
    )
    assert download.status_code == 200, download.text
    assert download.headers["cache-control"] == "private, no-store"
    assert download.headers["x-content-type-options"] == "nosniff"
    with ZipFile(BytesIO(download.content)) as archive:
        exported = json.loads(archive.read("data.json"))
    content = json.dumps(exported)
    assert "owner-private-note" in content
    assert "other-private-note" not in content
    assert "owner-apples" in content
    assert "other-pears" not in content


async def test_family_export_includes_family_captures_but_excludes_private_captures(
    env: Env,
) -> None:
    member = await enrolled_device(env)
    capture_ids: dict[str, str] = {}
    for visibility in ("private", "family"):
        created_capture = await env.member.post(
            f"{API}/captures",
            json={
                "source": "chat_text",
                "text": f"{visibility}-export-note",
                "visibility": visibility,
                "client_created_at": "2026-12-08T12:00:00Z",
            },
            headers={
                **bearer(member["access_token"]),
                "Idempotency-Key": str(uuid.uuid4()),
            },
        )
        assert created_capture.status_code == 202
        capture_ids[visibility] = created_capture.json()["id"]
    request = await env.member.post(
        f"{API}/privacy/requests",
        json={"operation": "export", "scope": "family"},
        headers={
            **bearer(member["access_token"]),
            "Idempotency-Key": str(uuid.uuid4()),
        },
    )
    request_id = request.json()["id"]
    for _ in range(20):
        state = await env.sql(
            "SELECT status FROM privacy_requests WHERE id = :id",
            id=request_id,
        )
        if state == [("completed",)]:
            break
        assert await process_once(env.app.state.db, env.app.state.settings)
    assert state == [("completed",)]
    download = await env.member.get(
        f"{API}/privacy/requests/{request_id}/download",
        headers=bearer(member["access_token"]),
    )
    with ZipFile(BytesIO(download.content)) as archive:
        content = json.dumps(json.loads(archive.read("data.json")))
    assert "family-export-note" in content
    assert "private-export-note" not in content


async def test_user_deletion_removes_private_capture_and_preserves_family_capture(env: Env) -> None:
    owner = await enrolled_device(env)
    other = await enrolled_device(env, "Other")
    capture_ids: dict[str, str] = {}
    for visibility in ("private", "family"):
        response = await env.member.post(
            f"{API}/captures",
            json={
                "source": "chat_text",
                "text": f"{visibility}-note",
                "visibility": visibility,
                "client_created_at": "2026-12-08T12:00:00Z",
            },
            headers={
                **bearer(owner["access_token"]),
                "Idempotency-Key": str(uuid.uuid4()),
            },
        )
        assert response.status_code == 202, response.text
        capture_ids[visibility] = response.json()["id"]

    for member in (owner, other):
        device_id = (
            await env.sql(
                "SELECT id FROM devices WHERE user_id = :id",
                id=member["me"]["user"]["id"],
            )
        )[0][0]
        async with env.app.state.db.sessionmaker.begin() as db:
            db.add(
                PushRegistrationRow(
                    family_id=uuid.UUID(member["me"]["family"]["id"]),
                    member_id=uuid.UUID(member["me"]["user"]["id"]),
                    device_id=device_id,
                    token=f"push-token-{member['me']['user']['id']}",
                    permission="granted",
                    status="enabled",
                )
            )
    async with env.app.state.db.sessionmaker.begin() as db:
        family_reminder = ReminderRow(
            family_id=uuid.UUID(owner["me"]["family"]["id"]),
            owner_id=uuid.UUID(other["me"]["user"]["id"]),
            title="Family reminder",
            due_at=utcnow() + timedelta(days=1),
            timezone="UTC",
            recipient_type="family",
        )
        db.add(family_reminder)
        await db.flush()
        for member in (owner, other):
            db.add(
                NotificationDeliveryRow(
                    reminder_id=family_reminder.id,
                    recipient_member_id=uuid.UUID(member["me"]["user"]["id"]),
                    occurrence_at=family_reminder.due_at,
                    notification_id=uuid.uuid4(),
                    status="sent",
                )
            )
        db.add(
            ReminderActionReceiptRow(
                member_id=uuid.UUID(owner["me"]["user"]["id"]),
                idempotency_key=uuid.uuid4(),
                reminder_id=family_reminder.id,
                request_hash="c" * 64,
                result={},
            )
        )

    created = await env.member.post(
        f"{API}/privacy/requests",
        json={"operation": "delete", "scope": "user"},
        headers={
            **bearer(owner["access_token"]),
            "Idempotency-Key": str(uuid.uuid4()),
        },
    )
    await env.member.post(
        f"{API}/privacy/requests/{created.json()['id']}/confirm",
        json={"action_digest": created.json()["action_digest"]},
        headers=bearer(owner["access_token"]),
    )

    request_id = created.json()["id"]
    for _ in range(20):
        state = await env.sql(
            "SELECT status FROM privacy_requests WHERE id = :id",
            id=request_id,
        )
        if state == [("completed",)]:
            break
        assert await process_once(env.app.state.db, env.app.state.settings)
    assert state == [("completed",)]

    private = await env.member.get(
        f"{API}/captures/{capture_ids['private']}",
        headers=bearer(other["access_token"]),
    )
    shared = await env.member.get(
        f"{API}/captures/{capture_ids['family']}",
        headers=bearer(other["access_token"]),
    )
    assert private.status_code == 404
    assert shared.status_code == 200
    private_row = await env.sql(
        "SELECT count(*) FROM captures WHERE id = :id",
        id=capture_ids["private"],
    )
    assert private_row == [(0,)]
    registrations = await env.sql("SELECT member_id FROM push_registrations")
    assert registrations == [(uuid.UUID(other["me"]["user"]["id"]),)]
    deliveries = await env.sql("SELECT recipient_member_id FROM notification_deliveries")
    assert deliveries == [(uuid.UUID(other["me"]["user"]["id"]),)]
    receipts = await env.sql("SELECT count(*) FROM reminder_action_receipts")
    assert receipts == [(0,)]
    account = await env.sql(
        "SELECT status, display_name FROM users WHERE id = :id",
        id=owner["me"]["user"]["id"],
    )
    assert account == [("disabled", "Former member")]


async def test_user_deletion_removes_only_their_shopping_idempotency_records(env: Env) -> None:
    owner = await enrolled_device(env)
    other = await enrolled_device(env, "Other")
    for member in (owner, other):
        response = await env.member.post(
            f"{API}/shopping/items",
            json={"name": "apples"},
            headers={
                **bearer(member["access_token"]),
                "Idempotency-Key": str(uuid.uuid4()),
            },
        )
        assert response.status_code in {200, 201}, response.text

    before = await env.sql("SELECT count(*) FROM shopping_idempotency")
    assert before == [(2,)]
    created = await env.member.post(
        f"{API}/privacy/requests",
        json={"operation": "delete", "scope": "user"},
        headers={
            **bearer(owner["access_token"]),
            "Idempotency-Key": str(uuid.uuid4()),
        },
    )
    await env.member.post(
        f"{API}/privacy/requests/{created.json()['id']}/confirm",
        json={"action_digest": created.json()["action_digest"]},
        headers=bearer(owner["access_token"]),
    )
    for _ in range(20):
        state = await env.sql(
            "SELECT status FROM privacy_requests WHERE id = :id",
            id=created.json()["id"],
        )
        if state == [("completed",)]:
            break
        assert await process_once(env.app.state.db, env.app.state.settings)
    assert state == [("completed",)]

    remaining = await env.sql("SELECT member_id FROM shopping_idempotency")
    assert remaining == [(uuid.UUID(other["me"]["user"]["id"]),)]


async def test_family_deletion_requires_admin_and_removes_assistant_family_data(env: Env) -> None:
    member = await enrolled_device(env)
    capture = await env.member.post(
        f"{API}/captures",
        json={
            "source": "chat_text",
            "text": "family-record-to-delete",
            "visibility": "family",
            "client_created_at": "2026-12-08T12:00:00Z",
        },
        headers={
            **bearer(member["access_token"]),
            "Idempotency-Key": str(uuid.uuid4()),
        },
    )
    assert capture.status_code == 202
    requested = await env.admin.post(
        f"{API}/admin/privacy/requests",
        json={"operation": "delete", "scope": "family"},
        headers={
            "X-CSRF-Token": env.csrf,
            "Idempotency-Key": str(uuid.uuid4()),
        },
    )
    assert requested.status_code == 202, requested.text
    request_id = requested.json()["id"]
    denied = await env.member.post(
        f"{API}/privacy/requests",
        json={"operation": "delete", "scope": "family"},
        headers={
            **bearer(member["access_token"]),
            "Idempotency-Key": str(uuid.uuid4()),
        },
    )
    assert denied.status_code == 403

    confirmed = await admin_post(
        env,
        f"/privacy/requests/{request_id}/confirm",
        {"action_digest": requested.json()["action_digest"]},
    )
    assert confirmed.status_code == 202, confirmed.text
    for _ in range(20):
        state = await env.sql(
            "SELECT status FROM privacy_requests WHERE id = :id",
            id=request_id,
        )
        if state == [("completed",)]:
            break
        assert await process_once(env.app.state.db, env.app.state.settings)
    assert state == [("completed",)]
    remaining = await env.sql(
        "SELECT count(*) FROM captures WHERE id = :id",
        id=capture.json()["id"],
    )
    assert remaining == [(0,)]


async def test_attachment_usage_is_visible_and_upload_budget_is_enforced(env: Env) -> None:
    member = await enrolled_device(env)
    auth = bearer(member["access_token"])
    uploaded = await env.member.post(
        f"{API}/attachments",
        data={"kind": "file"},
        files={"file": ("note.txt", b"hello", "text/plain")},
        headers={**auth, "Idempotency-Key": str(uuid.uuid4())},
    )
    assert uploaded.status_code == 201, uploaded.text

    usage = await env.member.get(f"{API}/privacy/usage", headers=auth)
    assert usage.status_code == 200, usage.text
    assert usage.json()["user_bytes"] == 5
    assert usage.json()["family_bytes"] == 5
    assert usage.json()["user_budget_bytes"] > 5

    env.app.state.settings.attachment_user_budget_bytes = 7
    exceeded = await env.member.post(
        f"{API}/attachments",
        data={"kind": "file"},
        files={"file": ("more.txt", b"123", "text/plain")},
        headers={**auth, "Idempotency-Key": str(uuid.uuid4())},
    )
    assert exceeded.status_code == 413


async def test_audio_retention_removes_processed_and_review_audio_but_preserves_failed_audio(
    env: Env, tmp_path: Path
) -> None:
    env.app.state.settings.attachment_dir = tmp_path
    member = await enrolled_device(env)
    auth = bearer(member["access_token"])
    captures: dict[str, dict[str, str]] = {}
    audio = b"\x00\x00\x00\x10ftypM4A \x00\x00\x00\x00"
    for label in ("processed", "needs_review", "failed"):
        uploaded = await env.member.post(
            f"{API}/attachments",
            data={"kind": "audio"},
            files={"file": ("voice.m4a", audio, "audio/mp4")},
            headers={**auth, "Idempotency-Key": str(uuid.uuid4())},
        )
        assert uploaded.status_code == 201, uploaded.text
        captured = await env.member.post(
            f"{API}/captures",
            json={
                "source": "chat_voice",
                "attachment_ids": [uploaded.json()["id"]],
                "client_created_at": "2026-12-08T12:00:00Z",
            },
            headers={**auth, "Idempotency-Key": str(uuid.uuid4())},
        )
        assert captured.status_code == 202, captured.text
        captures[label] = {
            "capture": captured.json()["id"],
            "attachment": uploaded.json()["id"],
        }
        await env.sql(
            "UPDATE captures SET status = :status, updated_at = now() - interval '31 days' "
            "WHERE id = :id",
            status=label,
            id=captures[label]["capture"],
        )

    expired_paths = [
        attachment_path(tmp_path, uuid.UUID(captures[label]["attachment"]))
        for label in ("processed", "needs_review")
    ]
    failed_path = attachment_path(tmp_path, uuid.UUID(captures["failed"]["attachment"]))
    assert all(path.is_file() for path in [*expired_paths, failed_path])
    assert await prune_expired_data(env.app.state.db, env.app.state.settings) == 2
    assert all(not path.exists() for path in expired_paths)
    assert failed_path.is_file()


async def test_expired_export_is_removed_and_no_longer_downloadable(
    env: Env, tmp_path: Path
) -> None:
    env.app.state.settings.attachment_dir = tmp_path
    member = await enrolled_device(env)
    auth = bearer(member["access_token"])
    created = await env.member.post(
        f"{API}/privacy/requests",
        json={"operation": "export", "scope": "user"},
        headers={**auth, "Idempotency-Key": str(uuid.uuid4())},
    )
    request_id = created.json()["id"]
    for _ in range(20):
        state = await env.sql(
            "SELECT status FROM privacy_requests WHERE id = :id",
            id=request_id,
        )
        if state == [("completed",)]:
            break
        assert await process_once(env.app.state.db, env.app.state.settings)
    archive_path = tmp_path / "privacy-exports" / f"{request_id}.zip"
    assert archive_path.is_file()
    await env.sql(
        "UPDATE privacy_requests SET completed_at = now() - interval '8 days' WHERE id = :id",
        id=request_id,
    )

    await prune_expired_data(env.app.state.db, env.app.state.settings)

    assert not archive_path.exists()
    status = await env.sql(
        "SELECT status FROM privacy_requests WHERE id = :id",
        id=request_id,
    )
    assert status == [("expired",)]
    download = await env.member.get(
        f"{API}/privacy/requests/{request_id}/download",
        headers=auth,
    )
    assert download.status_code == 409


async def test_audit_records_exclude_actor_names_and_free_form_metadata(env: Env) -> None:
    member = await enrolled_device(env)
    async with env.app.state.db.sessionmaker.begin() as db:
        audit.record(
            db,
            family_id=uuid.UUID(member["me"]["family"]["id"]),
            actor=audit.Actor("member", uuid.UUID(member["me"]["user"]["id"]), "Private Person"),
            action="privacy.test",
            metadata={"scope": "user", "display_name": "Private Person"},
        )
    rows = await env.sql(
        "SELECT actor_label, metadata FROM audit_events WHERE action = 'privacy.test'"
    )
    assert rows == [("member", {"scope": "user"})]


async def test_audit_retention_is_configurable_and_independent(env: Env) -> None:
    async with env.app.state.db.sessionmaker.begin() as db:
        audit.record(
            db,
            family_id=None,
            actor=audit.SYSTEM,
            action="audit.retention.old",
        )
        audit.record(
            db,
            family_id=None,
            actor=audit.SYSTEM,
            action="audit.retention.recent",
        )
    await env.sql(
        "UPDATE audit_events SET occurred_at = now() - interval '31 days' "
        "WHERE action = 'audit.retention.old'"
    )
    env.app.state.settings.audit_retention_days = 30

    await prune_expired_data(env.app.state.db, env.app.state.settings)

    rows = await env.sql(
        "SELECT action FROM audit_events WHERE action LIKE 'audit.retention.%' ORDER BY action"
    )
    assert rows == [("audit.retention.recent",)]
