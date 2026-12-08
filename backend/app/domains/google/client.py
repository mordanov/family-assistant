from datetime import date, datetime, time
from typing import Any
from urllib.parse import quote, urlencode
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import httpx

from app.domains.google.contracts import (
    GoogleCalendarInfo,
    GoogleEventInfo,
    GoogleIdentity,
    GoogleTokenGrant,
)

GOOGLE_AUTHORIZE_URL = "https://accounts.google.com/o/oauth2/v2/auth"
GOOGLE_OAUTH_EXCHANGE_URL = "https://oauth2.googleapis.com/token"
GOOGLE_USERINFO_URL = "https://openidconnect.googleapis.com/v1/userinfo"
GOOGLE_CALENDAR_LIST_URL = "https://www.googleapis.com/calendar/v3/users/me/calendarList"
GOOGLE_CALENDAR_EVENTS_URL = "https://www.googleapis.com/calendar/v3/calendars"
GOOGLE_REVOKE_URL = "https://oauth2.googleapis.com/revoke"
GOOGLE_SCOPES = (
    "openid",
    "email",
    "https://www.googleapis.com/auth/calendar.readonly",
    "https://www.googleapis.com/auth/calendar.events",
)


def _event_time(value: dict[str, Any], zone: ZoneInfo) -> tuple[datetime, bool]:
    date_time = value.get("dateTime")
    if isinstance(date_time, str):
        parsed = datetime.fromisoformat(date_time.replace("Z", "+00:00"))
        if parsed.utcoffset() is None:
            raise ValueError("event time must include an offset")
        return parsed, False
    date_value = value.get("date")
    if isinstance(date_value, str):
        return datetime.combine(date.fromisoformat(date_value), time.min, zone), True
    raise ValueError("event time is missing")


class GoogleProviderError(Exception):
    def __init__(self, code: str, *, unauthorized: bool = False) -> None:
        self.code = code
        self.unauthorized = unauthorized
        super().__init__(code)


class GoogleClient:
    def __init__(self, client: httpx.AsyncClient, client_id: str, client_secret: str) -> None:
        self.client = client
        self.client_id = client_id
        self.client_secret = client_secret

    def authorization_url(self, redirect_uri: str, state: str) -> str:
        return f"{GOOGLE_AUTHORIZE_URL}?{
            urlencode(
                {
                    'client_id': self.client_id,
                    'redirect_uri': redirect_uri,
                    'response_type': 'code',
                    'scope': ' '.join(GOOGLE_SCOPES),
                    'state': state,
                    'access_type': 'offline',
                    'prompt': 'consent',
                    'include_granted_scopes': 'true',
                }
            )
        }"

    async def exchange_code(self, code: str, redirect_uri: str) -> GoogleTokenGrant:
        response = await self._request(
            "POST",
            GOOGLE_OAUTH_EXCHANGE_URL,
            data={
                "code": code,
                "client_id": self.client_id,
                "client_secret": self.client_secret,
                "redirect_uri": redirect_uri,
                "grant_type": "authorization_code",
            },
        )
        return self._token_grant(response)

    async def refresh(self, refresh_token: str) -> GoogleTokenGrant:
        response = await self._request(
            "POST",
            GOOGLE_OAUTH_EXCHANGE_URL,
            data={
                "refresh_token": refresh_token,
                "client_id": self.client_id,
                "client_secret": self.client_secret,
                "grant_type": "refresh_token",
            },
        )
        return self._token_grant(response)

    async def identify(self, access_token: str) -> GoogleIdentity:
        response = await self._request(
            "GET", GOOGLE_USERINFO_URL, headers={"Authorization": f"Bearer {access_token}"}
        )
        try:
            data = response.json()
            subject = data["sub"]
            email = data["email"]
            if not isinstance(subject, str) or not subject:
                raise ValueError("invalid sub")
            if not isinstance(email, str) or not email or data.get("email_verified") is False:
                raise ValueError("invalid email")
            return GoogleIdentity(subject=subject, email=email)
        except (KeyError, TypeError, ValueError):
            raise GoogleProviderError("google_invalid_identity") from None

    async def list_calendars(self, access_token: str) -> list[GoogleCalendarInfo]:
        calendars: list[GoogleCalendarInfo] = []
        page_token: str | None = None
        for _ in range(100):
            params: dict[str, Any] = {"maxResults": 250, "showDeleted": "false"}
            if page_token:
                params["pageToken"] = page_token
            response = await self._request(
                "GET",
                GOOGLE_CALENDAR_LIST_URL,
                headers={"Authorization": f"Bearer {access_token}"},
                params=params,
            )
            try:
                data = response.json()
                items = data["items"]
                if not isinstance(items, list):
                    raise ValueError("items must be a list")
                for item in items:
                    if not isinstance(item, dict):
                        raise ValueError("calendar must be an object")
                    calendar_id = item["id"]
                    summary = item.get("summaryOverride") or item["summary"]
                    access_role = item["accessRole"]
                    timezone = item.get("timeZone")
                    if (
                        not isinstance(calendar_id, str)
                        or not calendar_id
                        or not isinstance(summary, str)
                        or not isinstance(access_role, str)
                        or (timezone is not None and not isinstance(timezone, str))
                    ):
                        raise ValueError("invalid calendar")
                    calendars.append(
                        GoogleCalendarInfo(
                            provider_calendar_id=calendar_id,
                            summary=summary,
                            timezone=timezone,
                            access_role=access_role,
                        )
                    )
                page_token = data.get("nextPageToken")
                if page_token is None:
                    return calendars
                if not isinstance(page_token, str) or not page_token:
                    raise ValueError("invalid page token")
            except (KeyError, TypeError, ValueError):
                raise GoogleProviderError("google_invalid_calendar_list") from None
        raise GoogleProviderError("google_calendar_list_too_large")

    async def list_events(
        self,
        access_token: str,
        calendar_id: str,
        time_min: datetime,
        time_max: datetime,
        query: str | None = None,
    ) -> list[GoogleEventInfo]:
        if time_min.utcoffset() is None or time_max.utcoffset() is None or time_min >= time_max:
            raise GoogleProviderError("google_invalid_event_range")
        url = f"{GOOGLE_CALENDAR_EVENTS_URL}/{quote(calendar_id, safe='')}/events"
        params: dict[str, Any] = {
            "timeMin": time_min.isoformat(),
            "timeMax": time_max.isoformat(),
            "singleEvents": "true",
            "orderBy": "startTime",
            "maxResults": 250,
        }
        if query:
            params["q"] = query
        events: list[GoogleEventInfo] = []
        page_token: str | None = None
        for _ in range(10):
            if page_token:
                params["pageToken"] = page_token
            response = await self._request(
                "GET",
                url,
                headers={"Authorization": f"Bearer {access_token}"},
                params=params,
            )
            try:
                data = response.json()
                items = data["items"]
                if not isinstance(items, list):
                    raise ValueError("items must be a list")
                events.extend(self._event_info(item) for item in items)
                page_token = data.get("nextPageToken")
                if page_token is None:
                    return events
                if not isinstance(page_token, str) or not page_token:
                    raise ValueError("invalid page token")
            except (KeyError, TypeError, ValueError):
                raise GoogleProviderError("google_invalid_event_list") from None
        raise GoogleProviderError("google_event_list_too_large")

    async def get_event(
        self, access_token: str, calendar_id: str, event_id: str
    ) -> GoogleEventInfo | None:
        url = (
            f"{GOOGLE_CALENDAR_EVENTS_URL}/{quote(calendar_id, safe='')}/events/"
            f"{quote(event_id, safe='')}"
        )
        try:
            response = await self._request(
                "GET", url, headers={"Authorization": f"Bearer {access_token}"}
            )
        except GoogleProviderError as exc:
            if exc.code == "google_not_found":
                return None
            raise
        try:
            return self._event_info(response.json())
        except (TypeError, ValueError):
            raise GoogleProviderError("google_invalid_event") from None

    async def create_event(
        self, access_token: str, calendar_id: str, event_id: str, payload: dict[str, Any]
    ) -> GoogleEventInfo:
        url = f"{GOOGLE_CALENDAR_EVENTS_URL}/{quote(calendar_id, safe='')}/events"
        response = await self._request(
            "POST",
            url,
            headers={"Authorization": f"Bearer {access_token}"},
            params={"sendUpdates": "none"},
            json={"id": event_id, **payload},
        )
        try:
            return self._event_info(response.json())
        except (TypeError, ValueError):
            raise GoogleProviderError("google_invalid_event") from None

    async def patch_event(
        self,
        access_token: str,
        calendar_id: str,
        event_id: str,
        etag: str,
        payload: dict[str, Any],
    ) -> GoogleEventInfo:
        url = (
            f"{GOOGLE_CALENDAR_EVENTS_URL}/{quote(calendar_id, safe='')}/events/"
            f"{quote(event_id, safe='')}"
        )
        response = await self._request(
            "PATCH",
            url,
            headers={
                "Authorization": f"Bearer {access_token}",
                "If-Match": etag,
            },
            params={"sendUpdates": "none"},
            json=payload,
        )
        try:
            return self._event_info(response.json())
        except (TypeError, ValueError):
            raise GoogleProviderError("google_invalid_event") from None

    async def delete_event(
        self, access_token: str, calendar_id: str, event_id: str, etag: str
    ) -> None:
        url = (
            f"{GOOGLE_CALENDAR_EVENTS_URL}/{quote(calendar_id, safe='')}/events/"
            f"{quote(event_id, safe='')}"
        )
        await self._request(
            "DELETE",
            url,
            headers={"Authorization": f"Bearer {access_token}", "If-Match": etag},
            params={"sendUpdates": "none"},
        )

    async def revoke(self, refresh_token: str) -> None:
        await self._request("POST", GOOGLE_REVOKE_URL, data={"token": refresh_token})

    @staticmethod
    def _event_info(value: Any) -> GoogleEventInfo:
        try:
            if not isinstance(value, dict):
                raise ValueError("event must be an object")
            event_id = value["id"]
            etag = value["etag"]
            status = value.get("status", "confirmed")
            summary = value.get("summary") or "Untitled event"
            start = value.get("start")
            end = value.get("end")
            if (
                not isinstance(event_id, str)
                or not event_id
                or not isinstance(etag, str)
                or not isinstance(status, str)
                or not isinstance(summary, str)
            ):
                raise ValueError("invalid event fields")
            if status == "cancelled" and (start is None or end is None):
                start = start if isinstance(start, dict) else {}
                end = end if isinstance(end, dict) else {}
            elif not isinstance(start, dict) or not isinstance(end, dict):
                raise ValueError("invalid event times")
            start_timezone = (
                start.get("timeZone") or end.get("timeZone") or value.get("timeZone") or "UTC"
            )
            if not isinstance(start_timezone, str):
                raise ValueError("invalid event timezone")
            zone = ZoneInfo(start_timezone)
            if status == "cancelled" and not start and not end:
                start_at = end_at = None
                start_all_day = end_all_day = False
            else:
                if not isinstance(start, dict) or not isinstance(end, dict):
                    raise ValueError("invalid event times")
                start_at, start_all_day = _event_time(start, zone)
                end_at, end_all_day = _event_time(end, zone)
            recurring_event_id = value.get("recurringEventId")
            if recurring_event_id is not None and not isinstance(recurring_event_id, str):
                raise ValueError("invalid recurring event ID")
            extended = value.get("extendedProperties", {})
            private = extended.get("private", {}) if isinstance(extended, dict) else {}
            action_marker = private.get("miveralta_action") if isinstance(private, dict) else None
            if action_marker is not None and not isinstance(action_marker, str):
                raise ValueError("invalid action marker")
            return GoogleEventInfo(
                event_id=event_id,
                summary=summary,
                start_at=start_at,
                end_at=end_at,
                timezone=start_timezone,
                etag=etag,
                recurring_event_id=recurring_event_id,
                status=status,
                action_marker=action_marker,
                all_day=start_all_day or end_all_day,
            )
        except (KeyError, TypeError, ValueError, ZoneInfoNotFoundError):
            raise ValueError("invalid Google event") from None

    async def _request(self, method: str, url: str, **kwargs: Any) -> httpx.Response:
        try:
            response = await self.client.request(method, url, **kwargs)
        except httpx.TimeoutException:
            raise GoogleProviderError("google_timeout") from None
        except httpx.RequestError:
            raise GoogleProviderError("google_unavailable") from None
        if response.status_code == 401:
            raise GoogleProviderError("google_unauthorized", unauthorized=True)
        if response.status_code == 404:
            raise GoogleProviderError("google_not_found")
        if response.status_code in {409, 412}:
            raise GoogleProviderError("google_conflict")
        if response.status_code == 400:
            try:
                body = response.json()
                error = body.get("error") if isinstance(body, dict) else None
            except (TypeError, ValueError):
                error = None
            raise GoogleProviderError(
                "google_invalid_grant" if error == "invalid_grant" else "google_rejected",
                unauthorized=error == "invalid_grant",
            )
        if response.status_code == 429 or response.status_code >= 500:
            raise GoogleProviderError("google_unavailable")
        if not response.is_success:
            raise GoogleProviderError("google_rejected")
        return response

    @staticmethod
    def _token_grant(response: httpx.Response) -> GoogleTokenGrant:
        try:
            data = response.json()
            access_token = data["access_token"]
            refresh_token = data.get("refresh_token")
            scope_value = data.get("scope", "")
            if not isinstance(scope_value, str):
                raise ValueError("invalid scope")
            scopes = scope_value.split()
            expires_in = data["expires_in"]
            if (
                not isinstance(access_token, str)
                or not access_token
                or (refresh_token is not None and not isinstance(refresh_token, str))
                or not isinstance(expires_in, int)
                or expires_in < 0
                or not all(isinstance(scope, str) for scope in scopes)
            ):
                raise ValueError("invalid token grant")
            return GoogleTokenGrant(
                access_token=access_token,
                refresh_token=refresh_token,
                scopes=tuple(scopes),
                expires_in=expires_in,
            )
        except (KeyError, TypeError, ValueError):
            raise GoogleProviderError("google_invalid_token_response") from None
