from hashlib import sha256
from hmac import compare_digest
from uuid import UUID

from sqlalchemy import func, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.clock import utcnow
from app.core.config import Settings
from app.core.crypto import keyed_hash
from app.core.errors import ApiError, ErrorCode
from app.core.ids import uuid7
from app.domains.capture.attachment_models import AttachmentRow
from app.domains.google.models import GoogleCalendarEventRefRow
from app.domains.identity import audit, sessions
from app.domains.identity.models import (
    ROLE_ADMIN,
    ROLE_MEMBER,
    AdminSession,
    Device,
    User,
)
from app.domains.jobs import queue
from app.domains.movies.models import MovieActionRow
from app.domains.privacy.contracts import (
    PrivacyRequestCreate,
    PrivacyRequestView,
    PrivacyUsage,
)
from app.domains.privacy.models import PrivacyRequestRow
from app.domains.recipes.models import RecipeDraftRow

JOB_TYPE = "privacy.process"


def _view(row: PrivacyRequestRow) -> PrivacyRequestView:
    return PrivacyRequestView(
        id=row.id,
        operation=row.operation,
        scope=row.scope,
        status=row.status,
        action_digest=row.action_digest,
        failure_code=row.failure_code,
        partner_data_remaining=row.metadata_.get("partner_data_remaining", []),
        created_at=row.created_at,
        completed_at=row.completed_at,
    )


def _not_found() -> ApiError:
    return ApiError(404, ErrorCode.NOT_FOUND, "Not found")


async def _partner_data_remaining(
    db: AsyncSession, family_id: UUID, owner_id: UUID | None = None
) -> list[str]:
    result: list[str] = []
    recipe_query = select(RecipeDraftRow.id).where(
        RecipeDraftRow.family_id == family_id,
        RecipeDraftRow.partner_recipe_id.is_not(None),
    )
    movie_query = select(MovieActionRow.id).where(
        MovieActionRow.family_id == family_id,
        MovieActionRow.status == "succeeded",
        MovieActionRow.result_media_id.is_not(None),
    )
    calendar_query = select(GoogleCalendarEventRefRow.id).where(
        GoogleCalendarEventRefRow.family_id == family_id,
        GoogleCalendarEventRefRow.status == "active",
    )
    if owner_id is not None:
        recipe_query = recipe_query.where(RecipeDraftRow.owner_id == owner_id)
        movie_query = movie_query.where(MovieActionRow.owner_id == owner_id)
        calendar_query = calendar_query.where(GoogleCalendarEventRefRow.owner_id == owner_id)
    if await db.scalar(recipe_query.limit(1)) is not None:
        result.append("kitchen")
    if await db.scalar(movie_query.limit(1)) is not None:
        result.append("movies")
    if await db.scalar(calendar_query.limit(1)) is not None:
        result.append("google_calendar")
    return result


async def usage(db: AsyncSession, settings: Settings, user: User) -> PrivacyUsage:
    user_bytes = await db.scalar(
        select(func.coalesce(func.sum(AttachmentRow.size_bytes), 0)).where(
            AttachmentRow.family_id == user.family_id,
            AttachmentRow.created_by == user.id,
        )
    )
    family_bytes = await db.scalar(
        select(func.coalesce(func.sum(AttachmentRow.size_bytes), 0)).where(
            AttachmentRow.family_id == user.family_id
        )
    )
    return PrivacyUsage(
        user_bytes=int(user_bytes or 0),
        user_budget_bytes=settings.attachment_user_budget_bytes,
        family_bytes=int(family_bytes or 0),
        family_budget_bytes=settings.attachment_family_budget_bytes,
    )


async def create(
    db: AsyncSession,
    settings: Settings,
    user: User,
    idempotency_key: UUID,
    body: PrivacyRequestCreate,
    *,
    allow_family_delete: bool = False,
) -> tuple[PrivacyRequestView, bool]:
    if body.scope == "family" and body.operation == "delete" and not allow_family_delete:
        raise ApiError(
            403, ErrorCode.FORBIDDEN, "Family deletion requires an administrator request"
        )
    request_hash = sha256(body.model_dump_json().encode()).hexdigest()
    existing = await db.scalar(
        select(PrivacyRequestRow).where(
            PrivacyRequestRow.owner_id == user.id,
            PrivacyRequestRow.idempotency_key == idempotency_key,
        )
    )
    if existing is not None:
        if existing.request_hash != request_hash:
            raise ApiError(409, ErrorCode.IDEMPOTENCY_KEY_REUSED, "Idempotency key already used")
        return _view(existing), True

    request_id = uuid7()
    action_digest = (
        keyed_hash(
            settings.signing_key,
            "privacy-confirmation",
            f"{request_id}:{user.id}:{user.family_id}:{body.operation}:{body.scope}",
        )
        if body.operation == "delete"
        else None
    )
    status = "awaiting_confirmation" if body.operation == "delete" else "pending"
    statement = (
        insert(PrivacyRequestRow)
        .values(
            id=request_id,
            family_id=user.family_id,
            owner_id=user.id,
            operation=body.operation,
            scope=body.scope,
            status=status,
            idempotency_key=idempotency_key,
            request_hash=request_hash,
            action_digest=action_digest,
        )
        .on_conflict_do_nothing(
            index_elements=[PrivacyRequestRow.owner_id, PrivacyRequestRow.idempotency_key]
        )
        .returning(PrivacyRequestRow)
    )
    row = await db.scalar(statement)
    if row is None:
        row = await db.scalar(
            select(PrivacyRequestRow).where(
                PrivacyRequestRow.owner_id == user.id,
                PrivacyRequestRow.idempotency_key == idempotency_key,
            )
        )
        if row is None:
            raise RuntimeError("privacy request idempotency conflict disappeared")
        if row.request_hash != request_hash:
            raise ApiError(409, ErrorCode.IDEMPOTENCY_KEY_REUSED, "Idempotency key already used")
        return _view(row), True

    if body.operation == "export":
        await queue.enqueue(
            db,
            JOB_TYPE,
            {"request_id": str(row.id)},
            f"{JOB_TYPE}:{row.id}",
        )
    audit.record(
        db,
        family_id=user.family_id,
        actor=audit.Actor("member", user.id, user.display_name),
        action=f"privacy.{body.operation}_requested",
        target_type="privacy_request",
        target_id=row.id,
        metadata={"scope": body.scope},
    )
    await db.commit()
    return _view(row), False


async def create_family_deletion(
    db: AsyncSession,
    settings: Settings,
    admin: User,
    idempotency_key: UUID,
    body: PrivacyRequestCreate,
) -> tuple[PrivacyRequestView, bool]:
    if admin.role != ROLE_ADMIN or body.operation != "delete" or body.scope != "family":
        raise ApiError(403, ErrorCode.FORBIDDEN, "Only administrators can delete a family")
    return await create(db, settings, admin, idempotency_key, body, allow_family_delete=True)


async def list_failed_requests(db: AsyncSession, admin: User) -> list[PrivacyRequestView]:
    if admin.role != ROLE_ADMIN:
        raise ApiError(403, ErrorCode.FORBIDDEN, "Only administrators can review failed requests")
    rows = list(
        await db.scalars(
            select(PrivacyRequestRow)
            .where(
                PrivacyRequestRow.family_id == admin.family_id,
                PrivacyRequestRow.status == "failed",
            )
            .order_by(PrivacyRequestRow.created_at.desc(), PrivacyRequestRow.id.desc())
            .limit(100)
        )
    )
    return [_view(row) for row in rows]


async def retry_failed_request(
    db: AsyncSession, admin: User, request_id: UUID
) -> PrivacyRequestView:
    if admin.role != ROLE_ADMIN:
        raise ApiError(403, ErrorCode.FORBIDDEN, "Only administrators can retry failed requests")
    row = await db.scalar(
        select(PrivacyRequestRow)
        .where(
            PrivacyRequestRow.id == request_id,
            PrivacyRequestRow.family_id == admin.family_id,
        )
        .with_for_update()
    )
    if row is None:
        raise _not_found()
    if row.status != "failed":
        raise ApiError(409, ErrorCode.CONFLICT, "Privacy request is not failed")

    row.status = "pending"
    row.failure_code = None
    row.completed_at = None
    await queue.enqueue(
        db,
        JOB_TYPE,
        {"request_id": str(row.id)},
        f"{JOB_TYPE}:{row.id}:retry:{uuid7()}",
    )
    audit.record(
        db,
        family_id=admin.family_id,
        actor=audit.Actor("admin", admin.id, admin.display_name),
        action="privacy.retry_requested",
        target_type="privacy_request",
        target_id=row.id,
        metadata={"operation": row.operation, "scope": row.scope},
    )
    await db.commit()
    return _view(row)


async def get_request(db: AsyncSession, user: User, request_id: UUID) -> PrivacyRequestRow:
    row = await db.scalar(
        select(PrivacyRequestRow).where(
            PrivacyRequestRow.id == request_id,
            PrivacyRequestRow.family_id == user.family_id,
            PrivacyRequestRow.owner_id == user.id,
        )
    )
    if row is None:
        raise _not_found()
    return row


async def view_request(db: AsyncSession, user: User, request_id: UUID) -> PrivacyRequestView:
    return _view(await get_request(db, user, request_id))


async def confirm_delete(
    db: AsyncSession,
    settings: Settings,
    user: User,
    request_id: UUID,
    confirmation: str,
) -> PrivacyRequestView:
    row = await db.scalar(
        select(PrivacyRequestRow)
        .where(
            PrivacyRequestRow.id == request_id,
            PrivacyRequestRow.family_id == user.family_id,
            PrivacyRequestRow.owner_id == user.id,
            PrivacyRequestRow.operation == "delete",
            PrivacyRequestRow.scope == "user",
        )
        .with_for_update()
    )
    if row is None:
        raise _not_found()
    if row.status != "awaiting_confirmation" or row.action_digest is None:
        raise ApiError(
            409, ErrorCode.CONFLICT, "Privacy request is no longer awaiting confirmation"
        )
    if not compare_digest(row.action_digest, confirmation):
        raise ApiError(409, ErrorCode.CONFLICT, "Confirmation does not match this request")

    row.metadata_ = {
        **row.metadata_,
        "partner_data_remaining": await _partner_data_remaining(db, user.family_id, user.id),
    }
    row.status = "pending"
    user.status = "disabled"
    user.display_name = "Former member"
    user.username = None
    user.password_hash = None
    user.updated_at = utcnow()
    devices = list(
        await db.scalars(
            select(Device)
            .where(Device.user_id == user.id, Device.status == "active")
            .with_for_update()
        )
    )
    for device in devices:
        await sessions.revoke_device(db, device, "privacy_deletion")
    await queue.enqueue(db, JOB_TYPE, {"request_id": str(row.id)}, f"{JOB_TYPE}:{row.id}")
    audit.record(
        db,
        family_id=user.family_id,
        actor=audit.Actor("member", user.id, "Former member"),
        action="privacy.delete_confirmed",
        target_type="privacy_request",
        target_id=row.id,
        metadata={"scope": "user", "devices_revoked": len(devices)},
    )
    await db.commit()
    return _view(row)


async def confirm_family_delete(
    db: AsyncSession,
    admin: User,
    request_id: UUID,
    confirmation: str,
) -> PrivacyRequestView:
    row = await db.scalar(
        select(PrivacyRequestRow)
        .where(
            PrivacyRequestRow.id == request_id,
            PrivacyRequestRow.family_id == admin.family_id,
            PrivacyRequestRow.owner_id == admin.id,
            PrivacyRequestRow.operation == "delete",
            PrivacyRequestRow.scope == "family",
        )
        .with_for_update()
    )
    if row is None:
        raise _not_found()
    if admin.role != ROLE_ADMIN:
        raise ApiError(403, ErrorCode.FORBIDDEN, "Only administrators can delete a family")
    if row.status != "awaiting_confirmation" or row.action_digest is None:
        raise ApiError(
            409, ErrorCode.CONFLICT, "Privacy request is no longer awaiting confirmation"
        )
    if not compare_digest(row.action_digest, confirmation):
        raise ApiError(409, ErrorCode.CONFLICT, "Confirmation does not match this request")

    row.metadata_ = {
        **row.metadata_,
        "partner_data_remaining": await _partner_data_remaining(db, admin.family_id),
    }
    users = list(
        await db.scalars(select(User).where(User.family_id == admin.family_id).with_for_update())
    )
    devices = list(
        await db.scalars(
            select(Device)
            .where(Device.user_id.in_([user.id for user in users]), Device.status == "active")
            .with_for_update()
        )
    )
    for device in devices:
        await sessions.revoke_device(db, device, "privacy_deletion")
    for user in users:
        user.status = "disabled"
        user.display_name = "Former member"
        user.role = ROLE_MEMBER
        user.username = None
        user.password_hash = None
        user.updated_at = utcnow()
    await db.execute(
        update(AdminSession)
        .where(AdminSession.user_id.in_([user.id for user in users]))
        .values(revoked_at=utcnow())
    )
    row.status = "pending"
    await queue.enqueue(db, JOB_TYPE, {"request_id": str(row.id)}, f"{JOB_TYPE}:{row.id}")
    audit.record(
        db,
        family_id=admin.family_id,
        actor=audit.Actor("admin", admin.id, "Former member"),
        action="privacy.family_delete_confirmed",
        target_type="privacy_request",
        target_id=row.id,
        metadata={"scope": "family", "devices_revoked": len(devices)},
    )
    await db.commit()
    return _view(row)
