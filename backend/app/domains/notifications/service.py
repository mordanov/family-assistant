import hashlib
import json
from datetime import UTC, date, datetime, time, timedelta
from typing import Literal
from uuid import UUID
from zoneinfo import ZoneInfo

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.schemas.common import Page
from app.api.v1.schemas.notifications import (
    NotificationPreferencePatch,
    NotificationPreferenceView,
    PushDeviceRegistration,
    PushDeviceRegistrationView,
    ReminderAction,
    ReminderCreate,
    ReminderView,
)
from app.core.clock import utcnow
from app.core.errors import ApiError, ErrorCode
from app.domains.capture.models import CaptureRow
from app.domains.identity.content_access import ContentAccess
from app.domains.identity.models import Device, Family, User
from app.domains.notifications.models import (
    NotificationPreferenceRow,
    PushRegistrationRow,
    ReminderActionReceiptRow,
    ReminderRow,
)
from app.domains.temporal import localize

RecurrenceFrequency = Literal["daily", "weekly"]


async def notification_preferences(
    db: AsyncSession, access: ContentAccess
) -> NotificationPreferenceView:
    row = await db.get(NotificationPreferenceRow, access.member_id)
    if row is not None and row.family_id == access.family_id:
        return NotificationPreferenceView(
            push_enabled=row.push_enabled,
            timezone=row.timezone,
            quiet_start=row.quiet_start,
            quiet_end=row.quiet_end,
        )
    family = await db.get(Family, access.family_id)
    if family is None:
        raise ApiError(404, ErrorCode.NOT_FOUND, "Not found")
    return NotificationPreferenceView(
        push_enabled=False,
        timezone=family.timezone,
        quiet_start=None,
        quiet_end=None,
    )


async def update_notification_preferences(
    db: AsyncSession, access: ContentAccess, request: NotificationPreferencePatch
) -> NotificationPreferenceView:
    row = await db.get(NotificationPreferenceRow, access.member_id, with_for_update=True)
    if row is not None and row.family_id != access.family_id:
        raise ApiError(404, ErrorCode.NOT_FOUND, "Not found")
    if row is None:
        row = NotificationPreferenceRow(
            member_id=access.member_id,
            family_id=access.family_id,
            push_enabled=request.push_enabled,
            timezone=request.timezone,
            quiet_start=request.quiet_start,
            quiet_end=request.quiet_end,
        )
        db.add(row)
    else:
        row.push_enabled = request.push_enabled
        row.timezone = request.timezone
        row.quiet_start = request.quiet_start
        row.quiet_end = request.quiet_end
    await db.flush()
    return NotificationPreferenceView(
        push_enabled=row.push_enabled,
        timezone=row.timezone,
        quiet_start=row.quiet_start,
        quiet_end=row.quiet_end,
    )


async def register_push_device(
    db: AsyncSession,
    access: ContentAccess,
    device_id: UUID,
    request: PushDeviceRegistration,
) -> PushDeviceRegistrationView:
    device = await db.scalar(
        select(Device).where(
            Device.id == device_id,
            Device.status == "active",
            Device.user_id == access.member_id,
        )
    )
    if device is None:
        raise ApiError(404, ErrorCode.NOT_FOUND, "Not found")
    row = await db.scalar(
        select(PushRegistrationRow)
        .where(PushRegistrationRow.device_id == device_id)
        .with_for_update()
    )
    if request.token is not None:
        previous = await db.scalar(
            select(PushRegistrationRow)
            .where(
                PushRegistrationRow.token == request.token,
                PushRegistrationRow.device_id != device_id,
            )
            .with_for_update()
        )
        if previous is not None:
            previous.status = "disabled"
            previous.token = None
    if row is None:
        row = PushRegistrationRow(
            family_id=access.family_id,
            member_id=access.member_id,
            device_id=device_id,
            token=request.token,
            permission=request.permission,
            status="enabled",
        )
        db.add(row)
    else:
        row.family_id = access.family_id
        row.member_id = access.member_id
        row.token = request.token
        row.permission = request.permission
        row.status = "enabled"
    await db.flush()
    return PushDeviceRegistrationView(permission=row.permission, status=row.status)


def _view(row: ReminderRow) -> ReminderView:
    return ReminderView(
        id=row.id,
        title=row.title,
        due_at=row.due_at,
        timezone=row.timezone,
        recipient_type=row.recipient_type,
        recipient_member_id=row.recipient_member_id,
        status=row.status,
    )


async def create_reminder(
    db: AsyncSession, access: ContentAccess, request: ReminderCreate
) -> ReminderRow:
    member = await db.scalar(
        select(User).where(
            User.id == access.member_id,
            User.family_id == access.family_id,
            User.role == "member",
            User.status == "active",
        )
    )
    if member is None:
        raise ApiError(404, ErrorCode.NOT_FOUND, "Not found")
    if request.recipient_type == "member" and request.recipient_member_id != access.member_id:
        raise ApiError(
            403, ErrorCode.FORBIDDEN, "Only the authenticated member can be a private recipient"
        )
    title = request.title.strip()
    if not title:
        raise ApiError(422, ErrorCode.VALIDATION_ERROR, "Reminder title cannot be blank")
    due_at = request.due_at.astimezone(UTC)
    if due_at <= utcnow():
        raise ApiError(422, ErrorCode.VALIDATION_ERROR, "Reminder time must be in the future")
    if request.source_capture_id is not None:
        capture = await db.scalar(
            select(CaptureRow).where(
                CaptureRow.id == request.source_capture_id,
                access.visible(CaptureRow.family_id, CaptureRow.visibility, CaptureRow.owner_id),
            )
        )
        if capture is None:
            raise ApiError(404, ErrorCode.NOT_FOUND, "Not found")

    recurrence = request.recurrence
    local_due = due_at.astimezone(ZoneInfo(request.timezone))
    row = ReminderRow(
        family_id=access.family_id,
        owner_id=access.member_id,
        title=title,
        due_at=due_at,
        timezone=request.timezone,
        recipient_type=request.recipient_type,
        recipient_member_id=request.recipient_member_id,
        recurrence_frequency=recurrence.frequency if recurrence else None,
        recurrence_weekdays=sorted(recurrence.weekdays) if recurrence else [],
        recurrence_time=local_due.time().replace(tzinfo=None) if recurrence else None,
        recurrence_start_date=local_due.date() if recurrence else None,
        source_capture_id=request.source_capture_id,
        status="scheduled",
    )
    db.add(row)
    await db.flush()
    return row


async def list_reminders(
    db: AsyncSession,
    access: ContentAccess,
    cursor: UUID | None,
    limit: int,
) -> Page[ReminderView]:
    query = select(ReminderRow).where(
        access._in_family(ReminderRow.family_id),
        or_(
            ReminderRow.recipient_type == "family",
            ReminderRow.recipient_member_id == access.member_id,
        ),
    )
    if cursor is not None:
        query = query.where(ReminderRow.id < cursor)
    rows = list(await db.scalars(query.order_by(ReminderRow.id.desc()).limit(limit + 1)))
    page = rows[:limit]
    return Page(
        items=[_view(row) for row in page],
        next_cursor=str(page[-1].id) if len(rows) > limit and page else None,
    )


async def apply_reminder_action(
    db: AsyncSession,
    access: ContentAccess,
    reminder_id: UUID,
    request: ReminderAction,
    idempotency_key: UUID,
) -> ReminderView:
    actor = await db.scalar(
        select(User)
        .where(
            User.id == access.member_id,
            User.family_id == access.family_id,
            User.role == "member",
            User.status == "active",
        )
        .with_for_update()
    )
    if actor is None:
        raise ApiError(404, ErrorCode.NOT_FOUND, "Not found")
    reminder = await db.scalar(
        select(ReminderRow)
        .where(
            ReminderRow.id == reminder_id,
            access._in_family(ReminderRow.family_id),
            or_(
                ReminderRow.recipient_type == "family",
                ReminderRow.recipient_member_id == access.member_id,
            ),
        )
        .with_for_update()
    )
    if reminder is None:
        raise ApiError(404, ErrorCode.NOT_FOUND, "Not found")

    receipt = await db.get(ReminderActionReceiptRow, (access.member_id, idempotency_key))
    request_hash = hashlib.sha256(request.model_dump_json().encode()).hexdigest()
    if receipt is not None:
        if receipt.request_hash != request_hash or receipt.reminder_id != reminder_id:
            raise ApiError(409, ErrorCode.IDEMPOTENCY_KEY_REUSED, "Idempotency key was reused")
        return ReminderView.model_validate(receipt.result)
    if reminder.status != "scheduled":
        raise ApiError(409, ErrorCode.CONFLICT, "Reminder is no longer scheduled")
    if request.action == "snooze":
        assert request.snooze_until is not None
        due_at = request.snooze_until.astimezone(UTC)
        if due_at <= utcnow():
            raise ApiError(422, ErrorCode.VALIDATION_ERROR, "Snooze time must be in the future")
        reminder.due_at = due_at
    else:
        reminder.status = "completed" if request.action == "complete" else "dismissed"
    result = _view(reminder)
    db.add(
        ReminderActionReceiptRow(
            member_id=access.member_id,
            idempotency_key=idempotency_key,
            reminder_id=reminder_id,
            request_hash=request_hash,
            result=json.loads(result.model_dump_json()),
        )
    )
    await db.flush()
    return result


def _occurrence_at(day: date, at: time, timezone: str) -> datetime:
    localized = localize(day, at, timezone)
    if localized.instant is not None:
        return localized.instant
    if localized.alternatives:
        return min(localized.alternatives)

    wall = datetime.combine(day, at)
    for minute in range(1, 24 * 60 + 1):
        candidate = (wall + timedelta(minutes=minute)).replace(second=0, microsecond=0)
        next_local = localize(candidate.date(), candidate.time(), timezone)
        if next_local.instant is not None:
            return next_local.instant
        if next_local.alternatives:
            return min(next_local.alternatives)
    raise ValueError("timezone gap exceeded the supported recurrence window")


def next_recurrence_occurrence(
    *,
    current_due_at: datetime,
    timezone: str,
    frequency: RecurrenceFrequency,
    weekdays: tuple[int, ...],
    local_time: time,
) -> datetime:
    """Resolve the next bounded daily/weekly wall-time occurrence in UTC."""
    if current_due_at.tzinfo is None or current_due_at.utcoffset() is None:
        raise ValueError("current_due_at must be timezone-aware")
    if local_time.tzinfo is not None:
        raise ValueError("recurrence time must be a local wall time")
    zone = ZoneInfo(timezone)
    if frequency == "daily" and weekdays:
        raise ValueError("daily recurrence does not accept weekdays")
    if frequency == "weekly" and (
        not weekdays
        or len(set(weekdays)) != len(weekdays)
        or any(day not in range(1, 8) for day in weekdays)
    ):
        raise ValueError("weekly recurrence requires unique weekdays from 1 to 7")

    current_utc = current_due_at.astimezone(UTC)
    local_day = current_utc.astimezone(zone).date()
    for offset in range(1, 8):
        day = local_day + timedelta(days=offset)
        if frequency == "daily" or day.isoweekday() in weekdays:
            occurrence = _occurrence_at(day, local_time, timezone)
            if occurrence > current_utc:
                return occurrence
    raise ValueError("recurrence has no occurrence in the next seven days")
