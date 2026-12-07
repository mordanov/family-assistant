from datetime import datetime, time
from typing import Literal
from uuid import UUID
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import Field, field_validator, model_validator

from app.api.v1.schemas.common import ApiModel


class ReminderRecurrence(ApiModel):
    frequency: Literal["daily", "weekly"]
    weekdays: list[int] = Field(default_factory=list, max_length=7)

    @model_validator(mode="after")
    def _validate_weekdays(self) -> "ReminderRecurrence":
        if self.frequency == "daily" and self.weekdays:
            raise ValueError("daily recurrence does not accept weekdays")
        if self.frequency == "weekly" and (
            not self.weekdays
            or len(set(self.weekdays)) != len(self.weekdays)
            or any(day not in range(1, 8) for day in self.weekdays)
        ):
            raise ValueError("weekly recurrence requires unique weekdays from 1 to 7")
        return self


class ReminderCreate(ApiModel):
    title: str = Field(min_length=1, max_length=200)
    due_at: datetime
    timezone: str = Field(min_length=1, max_length=64)
    recipient_type: Literal["family", "member"] = "family"
    recipient_member_id: UUID | None = None
    recurrence: ReminderRecurrence | None = None
    source_capture_id: UUID | None = None

    @field_validator("timezone")
    @classmethod
    def _valid_timezone(cls, value: str) -> str:
        try:
            ZoneInfo(value)
        except (ValueError, ZoneInfoNotFoundError) as exc:
            raise ValueError("timezone must be a valid IANA timezone") from exc
        return value

    @field_validator("due_at")
    @classmethod
    def _aware_due_at(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("due_at must be timezone-aware")
        return value

    @model_validator(mode="after")
    def _validate_recipient(self) -> "ReminderCreate":
        if self.recipient_type == "member" and self.recipient_member_id is None:
            raise ValueError("member recipient requires recipient_member_id")
        if self.recipient_type == "family" and self.recipient_member_id is not None:
            raise ValueError("family recipient must not include recipient_member_id")
        return self


class ReminderView(ApiModel):
    id: UUID
    title: str
    due_at: datetime
    timezone: str
    recipient_type: Literal["family", "member"]
    recipient_member_id: UUID | None
    status: Literal["scheduled", "completed", "dismissed", "cancelled"]


class ReminderAction(ApiModel):
    action: Literal["snooze", "dismiss", "complete"]
    snooze_until: datetime | None = None

    @field_validator("snooze_until")
    @classmethod
    def _aware_snooze_until(cls, value: datetime | None) -> datetime | None:
        if value is not None and (value.tzinfo is None or value.utcoffset() is None):
            raise ValueError("snooze_until must be timezone-aware")
        return value

    @model_validator(mode="after")
    def _snooze_requires_time(self) -> "ReminderAction":
        if (self.action == "snooze") != (self.snooze_until is not None):
            raise ValueError("snooze_until is required only for snooze")
        return self


class NotificationPreferencePatch(ApiModel):
    push_enabled: bool
    timezone: str = Field(min_length=1, max_length=64)
    quiet_start: time | None = None
    quiet_end: time | None = None

    @field_validator("timezone")
    @classmethod
    def _valid_timezone(cls, value: str) -> str:
        try:
            ZoneInfo(value)
        except (ValueError, ZoneInfoNotFoundError) as exc:
            raise ValueError("timezone must be a valid IANA timezone") from exc
        return value

    @model_validator(mode="after")
    def _quiet_hours_are_paired(self) -> "NotificationPreferencePatch":
        if (self.quiet_start is None) != (self.quiet_end is None):
            raise ValueError("quiet_start and quiet_end must be set together")
        if self.quiet_start == self.quiet_end and self.quiet_start is not None:
            raise ValueError("quiet_start and quiet_end must differ")
        return self


class NotificationPreferenceView(NotificationPreferencePatch):
    quiet_start: time | None
    quiet_end: time | None


class PushDeviceRegistration(ApiModel):
    token: str | None = Field(default=None, min_length=1, max_length=4096)
    permission: Literal["granted", "denied", "unknown"]

    @model_validator(mode="after")
    def _granted_permission_requires_token(self) -> "PushDeviceRegistration":
        if self.permission == "granted" and self.token is None:
            raise ValueError("a granted permission requires an FCM token")
        return self


class PushDeviceRegistrationView(ApiModel):
    permission: Literal["granted", "denied", "unknown"]
    status: Literal["enabled", "disabled"]


class NotificationHistoryItem(ApiModel):
    id: UUID
    notification_id: UUID
    reminder_id: UUID
    title: str
    occurrence_at: datetime
    status: Literal["pending", "sent", "suppressed", "retrying", "failed"]
    failure_code: str | None
    sent_at: datetime | None
