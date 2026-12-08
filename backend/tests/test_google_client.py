import json
from datetime import datetime
from urllib.parse import parse_qs, urlparse

import httpx
import pytest

from app.core.config import Settings
from app.domains.google.client import (
    GOOGLE_OAUTH_EXCHANGE_URL,
    GOOGLE_USERINFO_URL,
    GoogleClient,
    GoogleProviderError,
)


async def test_google_client_exchanges_tokens_and_discovers_all_calendar_pages() -> None:
    requests: list[httpx.Request] = []
    pages = 0

    def handle(request: httpx.Request) -> httpx.Response:
        nonlocal pages
        requests.append(request)
        if request.url == httpx.URL(GOOGLE_OAUTH_EXCHANGE_URL):
            return httpx.Response(
                200,
                json={
                    "access_token": "fixture-access-token",
                    "refresh_token": "fixture-refresh-token",
                    "scope": (
                        "openid email https://www.googleapis.com/auth/calendar.readonly "
                        "https://www.googleapis.com/auth/calendar.events"
                    ),
                    "expires_in": 3600,
                    "token_type": "Bearer",
                },
            )
        if request.url == httpx.URL(GOOGLE_USERINFO_URL):
            return httpx.Response(
                200,
                json={
                    "sub": "google-user-id",
                    "email": "member@example.test",
                    "email_verified": True,
                },
            )
        if request.url.path == "/calendar/v3/users/me/calendarList":
            pages += 1
            return httpx.Response(
                200,
                json={
                    "items": [
                        {
                            "id": f"calendar-{pages}",
                            "summary": f"Calendar {pages}",
                            "timeZone": "Europe/Madrid",
                            "accessRole": "reader",
                        }
                    ],
                    **({"nextPageToken": "next"} if pages == 1 else {}),
                },
            )
        raise AssertionError(f"Unexpected Google provider request: {request.method} {request.url}")

    async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as http:
        google = GoogleClient(http, "fixture-client", "fixture-secret")
        authorization = urlparse(
            google.authorization_url("https://assistant.test/callback", "opaque-state")
        )
        query = parse_qs(authorization.query)
        assert query["state"] == ["opaque-state"]
        assert query["access_type"] == ["offline"]
        assert "https://www.googleapis.com/auth/calendar.events" in query["scope"][0]

        grant = await google.exchange_code("provider-code", "https://assistant.test/callback")
        identity = await google.identify(grant.access_token)
        calendars = await google.list_calendars(grant.access_token)

    assert grant.refresh_token == "fixture-refresh-token"
    assert identity.email == "member@example.test"
    assert [calendar.provider_calendar_id for calendar in calendars] == [
        "calendar-1",
        "calendar-2",
    ]
    assert pages == 2
    assert all(
        request.method == "GET" or request.url == httpx.URL(GOOGLE_OAUTH_EXCHANGE_URL)
        for request in requests
    )
    assert not any(
        request.method != "GET" and request.url != httpx.URL(GOOGLE_OAUTH_EXCHANGE_URL)
        for request in requests
    )


async def test_google_refresh_reports_revoked_provider_credentials() -> None:
    def handle(_: httpx.Request) -> httpx.Response:
        return httpx.Response(400, json={"error": "invalid_grant"})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as http:
        google = GoogleClient(http, "fixture-client", "fixture-secret")
        with pytest.raises(GoogleProviderError) as error:
            await google.refresh("revoked-refresh-token")

    assert error.value.unauthorized
    assert error.value.code == "google_invalid_grant"


async def test_google_calendar_event_writes_use_stable_ids_and_etag_preconditions() -> None:
    requests: list[httpx.Request] = []
    event = {
        "id": "event-1",
        "etag": '"etag-1"',
        "status": "confirmed",
        "summary": "Lesson",
        "start": {"dateTime": "2027-01-02T10:00:00+01:00", "timeZone": "Europe/Madrid"},
        "end": {"dateTime": "2027-01-02T11:00:00+01:00", "timeZone": "Europe/Madrid"},
    }

    def handle(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        if request.method == "GET" and request.url.path.endswith("/events"):
            return httpx.Response(200, json={"items": [event]})
        if request.method == "DELETE":
            return httpx.Response(204)
        if request.method == "PATCH":
            return httpx.Response(200, json={**event, **json.loads(request.content)})
        return httpx.Response(200, json={**event, "id": request.url.path.rsplit("/", 1)[-1]})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as http:
        google = GoogleClient(http, "fixture-client", "fixture-secret")
        events = await google.list_events(
            "access-token",
            "primary",
            datetime.fromisoformat("2027-01-01T00:00:00+01:00"),
            datetime.fromisoformat("2027-01-03T00:00:00+01:00"),
            "lesson",
        )
        patched = await google.patch_event(
            "access-token",
            "primary",
            "event-1",
            '"etag-1"',
            {"summary": "Moved lesson"},
        )
        await google.delete_event("access-token", "primary", "event-1", '"etag-2"')

    assert events[0].event_id == "event-1"
    assert events[0].start_at == datetime.fromisoformat("2027-01-02T10:00:00+01:00")
    assert patched.summary == "Moved lesson"
    patch_request = next(request for request in requests if request.method == "PATCH")
    delete_request = next(request for request in requests if request.method == "DELETE")
    assert patch_request.headers["if-match"] == '"etag-1"'
    assert delete_request.headers["if-match"] == '"etag-2"'
    assert patch_request.url.params["sendUpdates"] == "none"


def test_google_oauth_requires_a_secret_encryption_key_in_local_mode() -> None:
    with pytest.raises(ValueError, match="requires MIVERALTA_SECRET_KEY"):
        Settings(
            _env_file=None,
            google_oauth_client_id="fixture-client",
            google_oauth_client_secret="fixture-secret",
            google_oauth_redirect_uri="https://assistant.test/callback",
            secret_key=None,
        )
