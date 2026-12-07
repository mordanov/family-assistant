from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Query, status
from sqlalchemy import or_, select

from app.api.v1.deps import (
    DbSession,
    Member,
    MemberContent,
    decode_cursor,
    encode_cursor,
)
from app.api.v1.schemas.common import ERROR_RESPONSES, Page
from app.api.v1.schemas.notifications import (
    NotificationHistoryItem,
    NotificationPreferencePatch,
    NotificationPreferenceView,
    PushDeviceRegistration,
    PushDeviceRegistrationView,
    ReminderAction,
    ReminderCreate,
    ReminderView,
)
from app.api.v1.security import Cursor, IdempotencyKey, Limit
from app.domains.notifications import service
from app.domains.notifications.models import NotificationDeliveryRow, ReminderRow

router = APIRouter(prefix="/api/v1", responses=ERROR_RESPONSES)


@router.get("/reminders", tags=["reminders"], response_model=Page[ReminderView])
async def list_reminders(
    access: MemberContent,
    db: DbSession,
    cursor: Cursor = None,
    limit: Limit = 50,
) -> Page[ReminderView]:
    return await service.list_reminders(db, access, decode_cursor(cursor), limit)


@router.post(
    "/reminders",
    tags=["reminders"],
    status_code=status.HTTP_201_CREATED,
    response_model=ReminderView,
)
async def create_reminder(
    body: ReminderCreate,
    access: MemberContent,
    db: DbSession,
) -> ReminderView:
    row = await service.create_reminder(db, access, body)
    await db.commit()
    return ReminderView(
        id=row.id,
        title=row.title,
        due_at=row.due_at,
        timezone=row.timezone,
        recipient_type=row.recipient_type,
        recipient_member_id=row.recipient_member_id,
        status=row.status,
    )


@router.post(
    "/reminders/{reminder_id}/actions",
    tags=["reminders"],
    response_model=ReminderView,
)
async def act_on_reminder(
    reminder_id: UUID,
    body: ReminderAction,
    access: MemberContent,
    idempotency_key: IdempotencyKey,
    db: DbSession,
) -> ReminderView:
    result = await service.apply_reminder_action(db, access, reminder_id, body, idempotency_key)
    await db.commit()
    return result


@router.get(
    "/notifications/preferences",
    tags=["notifications"],
    response_model=NotificationPreferenceView,
)
async def get_notification_preferences(
    access: MemberContent, db: DbSession
) -> NotificationPreferenceView:
    return await service.notification_preferences(db, access)


@router.patch(
    "/notifications/preferences",
    tags=["notifications"],
    response_model=NotificationPreferenceView,
)
async def patch_notification_preferences(
    body: NotificationPreferencePatch,
    access: MemberContent,
    db: DbSession,
) -> NotificationPreferenceView:
    result = await service.update_notification_preferences(db, access, body)
    await db.commit()
    return result


@router.put(
    "/notifications/device-token",
    tags=["notifications"],
    response_model=PushDeviceRegistrationView,
)
async def register_notification_device(
    body: PushDeviceRegistration,
    access: MemberContent,
    principal: Member,
    db: DbSession,
) -> PushDeviceRegistrationView:
    result = await service.register_push_device(db, access, principal.device.id, body)
    await db.commit()
    return result


@router.get(
    "/notifications",
    tags=["notifications"],
    response_model=Page[NotificationHistoryItem],
)
async def list_notifications(
    access: MemberContent,
    db: DbSession,
    cursor: Cursor = None,
    limit: Limit = 50,
    notification_id: Annotated[UUID | None, Query()] = None,
) -> Page[NotificationHistoryItem]:
    query = (
        select(NotificationDeliveryRow, ReminderRow)
        .join(ReminderRow, ReminderRow.id == NotificationDeliveryRow.reminder_id)
        .where(
            NotificationDeliveryRow.recipient_member_id == access.member_id,
            ReminderRow.family_id == access.family_id,
            or_(
                ReminderRow.recipient_type == "family",
                ReminderRow.recipient_member_id == access.member_id,
            ),
        )
    )
    if notification_id is not None:
        query = query.where(NotificationDeliveryRow.notification_id == notification_id)
    cursor_id = decode_cursor(cursor)
    if cursor_id is not None:
        query = query.where(NotificationDeliveryRow.id < cursor_id)
    rows = list(
        await db.execute(query.order_by(NotificationDeliveryRow.id.desc()).limit(limit + 1))
    )
    page = rows[:limit]
    return Page(
        items=[
            NotificationHistoryItem(
                id=delivery.id,
                notification_id=delivery.notification_id,
                reminder_id=reminder.id,
                title=reminder.title,
                occurrence_at=delivery.occurrence_at,
                status=delivery.status,
                failure_code=delivery.failure_code,
                sent_at=delivery.sent_at,
            )
            for delivery, reminder in page
        ],
        next_cursor=encode_cursor(page[-1][0].id) if len(rows) > limit and page else None,
    )
