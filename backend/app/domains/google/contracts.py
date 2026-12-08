from dataclasses import dataclass
from datetime import datetime
from typing import Literal
from uuid import UUID
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import Field, model_validator

from app.api.v1.schemas.common import ApiModel


class GoogleConnectionView(ApiModel):
    id: UUID
    email: str
    status: Literal["connected", "needs_reauth", "disconnected", "error", "revocation_pending"]
    connected_at: datetime


class GoogleCalendarView(ApiModel):
    id: UUID
    summary: str
    timezone: str | None
    access_role: str
    sharing_enabled: bool
    actions_enabled: bool
    can_enable_actions: bool


class GoogleConnectionDetail(GoogleConnectionView):
    calendars: list[GoogleCalendarView]


class GoogleIntegrationStatus(ApiModel):
    provider: Literal["google"] = "google"
    status: Literal["not_configured", "disconnected", "connected", "needs_reauth", "error"]
    connections: list[GoogleConnectionView]


class GoogleStartResponse(ApiModel):
    authorization_url: str
    expires_at: datetime


class GoogleCallbackRedemption(ApiModel):
    code: str = Field(min_length=8, max_length=256)


class GoogleCalendarPermissions(ApiModel):
    sharing_enabled: bool
    actions_enabled: bool


class GoogleCalendarEventView(ApiModel):
    event_id: str = Field(min_length=1, max_length=1024)
    summary: str
    start_at: datetime
    end_at: datetime
    timezone: str
    etag: str
    recurring_event_id: str | None = None
    all_day: bool = False


class GoogleCalendarActionCreate(ApiModel):
    calendar_id: UUID
    operation: Literal["create", "reschedule", "cancel"]
    event_id: str | None = Field(default=None, min_length=1, max_length=1024)
    expected_etag: str | None = Field(default=None, min_length=1, max_length=1024)
    scope: Literal["occurrence", "series"] = "occurrence"
    summary: str | None = Field(default=None, min_length=1, max_length=500)
    start_at: datetime | None = None
    end_at: datetime | None = None
    timezone: str | None = Field(default=None, min_length=1, max_length=64)

    @model_validator(mode="after")
    def _validate_action(self) -> "GoogleCalendarActionCreate":
        if self.operation == "create":
            if self.event_id is not None or self.expected_etag is not None:
                raise ValueError("create does not accept an existing event")
            if self.scope != "occurrence" or self.summary is None:
                raise ValueError("create requires a summary and occurrence scope")
            self._validate_times()
        elif self.operation == "reschedule":
            if self.event_id is None or self.expected_etag is None:
                raise ValueError("reschedule requires an event and etag")
            self._validate_times()
        else:
            if self.event_id is None or self.expected_etag is None:
                raise ValueError("cancel requires an event and etag")
            if self.start_at is not None or self.end_at is not None or self.timezone is not None:
                raise ValueError("cancel does not accept replacement times")
        return self

    def _validate_times(self) -> None:
        if (
            self.start_at is None
            or self.end_at is None
            or self.start_at.utcoffset() is None
            or self.end_at.utcoffset() is None
            or self.start_at >= self.end_at
            or self.timezone is None
        ):
            raise ValueError("calendar action requires ordered timezone-aware times")
        try:
            zone = ZoneInfo(self.timezone)
        except (ValueError, ZoneInfoNotFoundError):
            raise ValueError("calendar action requires a valid timezone") from None
        if (
            self.start_at.astimezone(zone).utcoffset() != self.start_at.utcoffset()
            or self.end_at.astimezone(zone).utcoffset() != self.end_at.utcoffset()
        ):
            raise ValueError("calendar action offsets must match its timezone")


class GoogleCalendarActionResolve(ApiModel):
    action_digest: str = Field(min_length=64, max_length=64)


class GoogleCalendarActionView(ApiModel):
    id: UUID
    operation: Literal["create", "reschedule", "cancel"]
    status: Literal[
        "pending", "succeeded", "cancelled", "expired", "failed", "stale", "outcome_unknown"
    ]
    action_digest: str
    expires_at: datetime
    calendar: GoogleCalendarView
    scope: Literal["occurrence", "series"]
    before_event: GoogleCalendarEventView | None = None
    proposed_summary: str | None = None
    proposed_start_at: datetime | None = None
    proposed_end_at: datetime | None = None
    proposed_timezone: str | None = None
    conflicts: list[GoogleCalendarEventView] = Field(default_factory=list)
    result_event: GoogleCalendarEventView | None = None
    failure_code: str | None = None


@dataclass(frozen=True, slots=True)
class GoogleTokenGrant:
    access_token: str
    refresh_token: str | None
    scopes: tuple[str, ...]
    expires_in: int


@dataclass(frozen=True, slots=True)
class GoogleIdentity:
    subject: str
    email: str


@dataclass(frozen=True, slots=True)
class GoogleCalendarInfo:
    provider_calendar_id: str
    summary: str
    timezone: str | None
    access_role: str


@dataclass(frozen=True, slots=True)
class GoogleEventInfo:
    event_id: str
    summary: str
    start_at: datetime | None
    end_at: datetime | None
    timezone: str
    etag: str
    recurring_event_id: str | None = None
    status: str = "confirmed"
    action_marker: str | None = None
    all_day: bool = False
