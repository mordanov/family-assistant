import asyncio
import logging
from dataclasses import dataclass
from datetime import UTC, datetime, time, timedelta
from typing import Protocol
from urllib.parse import quote
from uuid import UUID
from zoneinfo import ZoneInfo

import httpx
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.clock import utcnow
from app.core.ids import uuid7
from app.domains.identity.models import Device, User
from app.domains.jobs import queue
from app.domains.jobs.models import Job
from app.domains.notifications.models import (
    NotificationDeliveryRow,
    NotificationPreferenceRow,
    PushRegistrationRow,
    ReminderRow,
)
from app.domains.notifications.service import next_recurrence_occurrence
from app.domains.temporal import localize
from app.infrastructure.db import Database

logger = logging.getLogger("miveralta.notifications")
JOB_TYPE = "reminder.deliver"


@dataclass(frozen=True, slots=True)
class PushResult:
    provider_message_id: str | None


class PushError(Exception):
    def __init__(self, code: str) -> None:
        self.code = code
        super().__init__(code)


class PushRetryableError(PushError):
    pass


class PushPermanentError(PushError):
    pass


class PushInvalidToken(PushPermanentError):
    def __init__(self) -> None:
        super().__init__("invalid_token")


class PushNotConfigured(PushPermanentError):
    def __init__(self) -> None:
        super().__init__("fcm_not_configured")


class PushSender(Protocol):
    async def send(self, token: str, notification_id: UUID, title: str) -> PushResult: ...


class FcmPushSender:
    def __init__(
        self,
        client: httpx.AsyncClient,
        project_id: str | None,
        access_token: str | None,
    ) -> None:
        self._client = client
        self._project_id = project_id
        self._access_token = access_token

    async def send(self, token: str, notification_id: UUID, title: str) -> PushResult:
        if not self._project_id or not self._access_token:
            raise PushNotConfigured()
        url = (
            "https://fcm.googleapis.com/v1/projects/"
            f"{quote(self._project_id, safe='')}/messages:send"
        )
        body = {
            "message": {
                "token": token,
                "data": {
                    "notification_id": str(notification_id),
                    "deep_link": f"miveralta://notification/{notification_id}",
                },
                "android": {
                    "priority": "HIGH",
                    "collapse_key": str(notification_id),
                },
            }
        }
        try:
            response = await self._client.post(
                url,
                headers={"Authorization": f"Bearer {self._access_token}"},
                json=body,
            )
        except httpx.TimeoutException as exc:
            raise PushRetryableError("provider_timeout") from exc
        except httpx.RequestError as exc:
            raise PushRetryableError("provider_unavailable") from exc
        if response.is_success:
            try:
                message_id = response.json().get("name")
            except (ValueError, AttributeError):
                message_id = None
            return PushResult(
                provider_message_id=message_id if isinstance(message_id, str) else None
            )
        try:
            error = response.json().get("error", {})
            details = error.get("details", [])
            error_codes = {
                detail.get("errorCode") for detail in details if isinstance(detail, dict)
            }
        except (ValueError, AttributeError):
            error_codes = set()
        if "UNREGISTERED" in error_codes:
            raise PushInvalidToken()
        if response.status_code == 429 or response.status_code >= 500:
            raise PushRetryableError("provider_unavailable")
        if response.status_code in (401, 403):
            raise PushPermanentError("fcm_configuration")
        raise PushPermanentError("provider_rejected")


def defer_for_quiet_hours(
    due_at: datetime,
    timezone: str,
    quiet_start: time | None,
    quiet_end: time | None,
) -> datetime:
    """Return a queue availability time; never modify the reminder's due instant."""
    if quiet_start is None or quiet_end is None:
        return due_at.astimezone(UTC)
    if quiet_start == quiet_end:
        raise ValueError("quiet hours must have different start and end times")
    zone = ZoneInfo(timezone)
    local = due_at.astimezone(zone)
    local_clock = local.timetz().replace(tzinfo=None)
    if quiet_start < quiet_end:
        quiet_now = quiet_start <= local_clock < quiet_end
        end_day = local.date()
    else:
        quiet_now = local_clock >= quiet_start or local_clock < quiet_end
        end_day = local.date() + timedelta(days=1) if local_clock >= quiet_start else local.date()
    if not quiet_now:
        return due_at.astimezone(UTC)
    resolved = localize(end_day, quiet_end, timezone)
    if resolved.instant is not None:
        return resolved.instant
    if resolved.alternatives:
        return max(resolved.alternatives)
    wall = datetime.combine(end_day, quiet_end)
    for minute in range(1, 24 * 60 + 1):
        candidate = (wall + timedelta(minutes=minute)).replace(second=0, microsecond=0)
        resolved = localize(candidate.date(), candidate.time(), timezone)
        if resolved.instant is not None:
            return resolved.instant
        if resolved.alternatives:
            return max(resolved.alternatives)
    raise ValueError("timezone gap exceeded the supported quiet-hour window")


async def schedule_due_reminders(db: AsyncSession, *, now: datetime | None = None) -> int:
    now = now or utcnow()
    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError("scheduler time must be timezone-aware")
    reminders = list(
        await db.scalars(
            select(ReminderRow)
            .where(
                ReminderRow.status == "scheduled",
                ReminderRow.due_at <= now,
                (ReminderRow.last_enqueued_occurrence_at.is_(None))
                | (ReminderRow.last_enqueued_occurrence_at != ReminderRow.due_at),
            )
            .order_by(ReminderRow.due_at, ReminderRow.id)
            .limit(100)
            .with_for_update(skip_locked=True)
        )
    )
    jobs = 0
    for reminder in reminders:
        occurrence_at = reminder.due_at
        if reminder.recipient_type == "member":
            members = list(
                await db.scalars(
                    select(User).where(
                        User.id == reminder.recipient_member_id,
                        User.family_id == reminder.family_id,
                        User.role == "member",
                        User.status == "active",
                    )
                )
            )
        else:
            members = list(
                await db.scalars(
                    select(User).where(
                        User.family_id == reminder.family_id,
                        User.role == "member",
                        User.status == "active",
                    )
                )
            )
        for member in members:
            preference = await db.get(NotificationPreferenceRow, member.id)
            registrations = list(
                await db.scalars(
                    select(PushRegistrationRow)
                    .join(Device, Device.id == PushRegistrationRow.device_id)
                    .where(
                        PushRegistrationRow.member_id == member.id,
                        PushRegistrationRow.status == "enabled",
                        Device.status == "active",
                    )
                )
            )
            failure_code: str | None = None
            delivery_status = "pending"
            available_at = occurrence_at
            if preference is None or not preference.push_enabled:
                delivery_status, failure_code = "suppressed", "push_disabled"
            elif not registrations:
                delivery_status, failure_code = "failed", "no_eligible_device"
            elif not any(
                reg.permission == "granted" and reg.token is not None for reg in registrations
            ):
                delivery_status = "suppressed"
                if any(reg.permission == "granted" for reg in registrations):
                    delivery_status, failure_code = "failed", "no_eligible_device"
                else:
                    failure_code = (
                        "permission_denied"
                        if any(reg.permission == "denied" for reg in registrations)
                        else "permission_unknown"
                    )
            else:
                available_at = defer_for_quiet_hours(
                    occurrence_at,
                    preference.timezone,
                    preference.quiet_start,
                    preference.quiet_end,
                )
            delivery = NotificationDeliveryRow(
                reminder_id=reminder.id,
                recipient_member_id=member.id,
                channel="push",
                occurrence_at=occurrence_at,
                notification_id=uuid7(),
                status=delivery_status,
                failure_code=failure_code,
            )
            db.add(delivery)
            await db.flush()
            if delivery_status == "pending":
                await queue.enqueue(
                    db,
                    JOB_TYPE,
                    {"delivery_id": str(delivery.id)},
                    f"reminder-delivery:{delivery.id}",
                    available_at=available_at,
                )
                jobs += 1
        reminder.last_enqueued_occurrence_at = occurrence_at
        if reminder.recurrence_frequency is not None:
            reminder.due_at = next_recurrence_occurrence(
                current_due_at=occurrence_at,
                timezone=reminder.timezone,
                frequency=reminder.recurrence_frequency,  # type: ignore[arg-type]
                weekdays=tuple(reminder.recurrence_weekdays),
                local_time=reminder.recurrence_time,  # type: ignore[arg-type]
            )
    await db.flush()
    return jobs


async def _finish_delivery(
    db: AsyncSession,
    job: Job,
    lease_token: UUID,
    delivery: NotificationDeliveryRow,
    now: datetime,
    *,
    failure_code: str | None = None,
    retryable: bool = False,
) -> Job | None:
    finished = await queue.finish(
        db,
        job.id,
        lease_token,
        max(now, utcnow()),
        error=failure_code,
        retryable=retryable,
    )
    if failure_code is not None and finished is not None:
        delivery.status = "retrying" if finished.status == "pending" else "failed"
        delivery.failure_code = failure_code
    return finished


async def process_delivery_once(
    database: Database,
    sender: PushSender | None,
    *,
    now: datetime | None = None,
    timeout_seconds: float = 20,
    lease_seconds: int = 45,
) -> bool:
    now = now or utcnow()
    if not 0 < timeout_seconds < lease_seconds:
        raise ValueError("push timeout must be positive and shorter than the lease")
    async with database.sessionmaker() as db:
        job = await queue.claim(db, JOB_TYPE, now, lease_seconds=lease_seconds)
        await db.commit()
    if job is None:
        return False
    lease_token = job.lease_token
    if lease_token is None:
        return True
    try:
        delivery_id = UUID(job.payload["delivery_id"])
    except (KeyError, ValueError, TypeError):
        async with database.sessionmaker() as db:
            await queue.finish(
                db,
                job.id,
                lease_token,
                max(now, utcnow()),
                error="delivery_invalid",
                retryable=False,
            )
            await db.commit()
        return True

    async with database.sessionmaker() as db:
        delivery = await db.scalar(
            select(NotificationDeliveryRow)
            .where(NotificationDeliveryRow.id == delivery_id)
            .with_for_update()
        )
        if delivery is None:
            await queue.finish(
                db,
                job.id,
                lease_token,
                max(now, utcnow()),
                error="delivery_missing",
                retryable=False,
            )
            await db.commit()
            return True
        if delivery.status in ("sent", "suppressed", "failed"):
            await queue.finish(db, job.id, lease_token, max(now, utcnow()))
            await db.commit()
            return True
        preference = await db.get(NotificationPreferenceRow, delivery.recipient_member_id)
        registrations = list(
            await db.scalars(
                select(PushRegistrationRow)
                .join(Device, Device.id == PushRegistrationRow.device_id)
                .join(User, User.id == PushRegistrationRow.member_id)
                .where(
                    PushRegistrationRow.member_id == delivery.recipient_member_id,
                    PushRegistrationRow.status == "enabled",
                    PushRegistrationRow.permission == "granted",
                    PushRegistrationRow.token.is_not(None),
                    Device.status == "active",
                    User.status == "active",
                )
            )
        )
        notification_id = delivery.notification_id
        if preference is None or not preference.push_enabled:
            settled_job = await queue.finish(db, job.id, lease_token, max(now, utcnow()))
            if settled_job is not None:
                delivery.status, delivery.failure_code = "suppressed", "push_disabled"
            await db.commit()
            return True
        if not registrations:
            settled_job = await queue.finish(
                db,
                job.id,
                lease_token,
                max(now, utcnow()),
                error="no_eligible_device",
                retryable=False,
            )
            if settled_job is not None:
                delivery.status, delivery.failure_code = "failed", "no_eligible_device"
            await db.commit()
            return True
        quiet_end = defer_for_quiet_hours(
            max(now, utcnow()),
            preference.timezone,
            preference.quiet_start,
            preference.quiet_end,
        )
        if quiet_end > max(now, utcnow()):
            deferred = await queue.defer(
                db,
                job.id,
                lease_token,
                max(now, utcnow()),
                available_at=quiet_end,
            )
            if deferred is not None:
                delivery.status, delivery.failure_code = "pending", None
            await db.commit()
            return True
        tokens = [(reg.id, reg.token) for reg in registrations if reg.token is not None]
        await db.commit()

    if sender is None:
        outcomes: list[tuple[UUID, PushError | PushResult]] = [
            (registration_id, PushNotConfigured()) for registration_id, _ in tokens
        ]
    else:

        async def send_one(
            registration_id: UUID, token: str
        ) -> tuple[UUID, PushError | PushResult]:
            try:
                async with asyncio.timeout(timeout_seconds):
                    result = await sender.send(token, notification_id, "Reminder")
                return registration_id, result
            except TimeoutError:
                return registration_id, PushRetryableError("provider_timeout")
            except PushError as exc:
                return registration_id, exc
            except Exception:
                return registration_id, PushRetryableError("provider_unavailable")

        outcomes = list(
            await asyncio.gather(
                *(send_one(registration_id, token) for registration_id, token in tokens)
            )
        )

    accepted = [result for _, result in outcomes if isinstance(result, PushResult)]
    invalid_ids = [
        registration_id
        for registration_id, result in outcomes
        if isinstance(result, PushInvalidToken)
    ]
    retryable = [result for _, result in outcomes if isinstance(result, PushRetryableError)]
    permanent = [result for _, result in outcomes if isinstance(result, PushPermanentError)]

    async with database.sessionmaker() as db:
        delivery = await db.scalar(
            select(NotificationDeliveryRow)
            .where(NotificationDeliveryRow.id == delivery_id)
            .with_for_update()
        )
        if delivery is not None:
            finished: Job | None = None
            if accepted:
                finished = await queue.finish(db, job.id, lease_token, max(now, utcnow()))
                if finished is not None:
                    delivery.status = "sent"
                    delivery.failure_code = None
                    delivery.provider_message_id = accepted[0].provider_message_id
                    delivery.sent_at = max(now, utcnow())
            elif retryable:
                finished = await _finish_delivery(
                    db,
                    job,
                    lease_token,
                    delivery,
                    now,
                    failure_code=retryable[0].code,
                    retryable=True,
                )
            else:
                code = permanent[0].code if permanent else "provider_unavailable"
                finished = await _finish_delivery(
                    db, job, lease_token, delivery, now, failure_code=code, retryable=False
                )
            if finished is not None and invalid_ids:
                await db.execute(
                    update(PushRegistrationRow)
                    .where(PushRegistrationRow.id.in_(invalid_ids))
                    .values(status="disabled", token=None)
                )
        await db.commit()
    logger.info(
        "reminder delivery attempt finished",
        extra={
            "fields": {
                "job_id": str(job.id),
                "delivery_id": str(delivery_id),
                "status": delivery.status if delivery is not None else "missing",
            }
        },
    )
    return True
