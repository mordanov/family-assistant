from hashlib import sha256
from uuid import UUID

from sqlalchemy import and_, literal, or_, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.schemas.assistant import (
    Attachment,
    Capture,
    CaptureCreate,
    CaptureOriginal,
    CaptureStatus,
    Conversation,
    Failure,
)
from app.api.v1.schemas.common import Visibility
from app.core.clock import utcnow
from app.core.errors import ApiError, ErrorCode
from app.core.ids import uuid7
from app.domains.capture.attachment_models import AttachmentRow
from app.domains.capture.attachments import attachment_view
from app.domains.capture.models import CaptureAttachment, CaptureRow, ConversationRow, ProcessingRun
from app.domains.identity.content_access import ContentAccess, record_or_404
from app.domains.identity.models import ROLE_MEMBER, User
from app.domains.jobs import queue

JOB_TYPE = "capture.process"
PROCESSING_VERSION = "intake-v1"


async def get(
    db: AsyncSession, access: ContentAccess, capture_id: UUID, *, owner_only: bool = False
) -> CaptureRow:
    policy = access.owned if owner_only else access.visible
    query = select(CaptureRow).where(
        CaptureRow.id == capture_id,
        policy(CaptureRow.family_id, CaptureRow.visibility, CaptureRow.owner_id),
    )
    if owner_only:
        query = query.with_for_update(of=CaptureRow)
    return record_or_404(await db.scalar(query))


async def page(
    db: AsyncSession,
    access: ContentAccess,
    after: UUID | None,
    limit: int,
    status: CaptureStatus | None,
) -> list[CaptureRow]:
    query = select(CaptureRow).where(
        access.visible(CaptureRow.family_id, CaptureRow.visibility, CaptureRow.owner_id)
    )
    if after is not None:
        query = query.where(CaptureRow.id < after)
    if status is not None:
        query = query.where(CaptureRow.status == status)
    return list(await db.scalars(query.order_by(CaptureRow.id.desc()).limit(limit + 1)))


async def current_conversation(db: AsyncSession, access: ContentAccess) -> ConversationRow:
    query = select(ConversationRow).where(
        ConversationRow.family_id == access.family_id, ConversationRow.owner_id == access.member_id
    )
    if (existing := await db.scalar(query)) is not None:
        return existing
    await db.execute(
        insert(ConversationRow)
        .values(family_id=access.family_id, owner_id=access.member_id)
        .on_conflict_do_nothing(index_elements=["family_id", "owner_id"])
    )
    return (await db.scalars(query)).one()


def conversation_view(row: ConversationRow) -> Conversation:
    return Conversation(id=row.id, started_at=row.started_at, last_message_at=None, last_seq=0)


async def views(db: AsyncSession, access: ContentAccess, rows: list[CaptureRow]) -> list[Capture]:
    if not rows:
        return []
    links = await db.execute(
        select(CaptureAttachment.capture_id, AttachmentRow)
        .join(AttachmentRow, AttachmentRow.id == CaptureAttachment.attachment_id)
        .join(CaptureRow, CaptureRow.id == CaptureAttachment.capture_id)
        .where(
            CaptureRow.id.in_([row.id for row in rows]),
            AttachmentRow.family_id == CaptureRow.family_id,
            AttachmentRow.created_by == CaptureRow.owner_id,
            access.visible(CaptureRow.family_id, CaptureRow.visibility, CaptureRow.owner_id),
        )
        .order_by(CaptureAttachment.position)
    )
    attachments: dict[UUID, list[Attachment]] = {}
    for capture_id, row in links:
        attachments.setdefault(capture_id, []).append(attachment_view(row))
    return [
        Capture.model_validate(
            {
                "id": row.id,
                "conversation_id": row.conversation_id
                if row.owner_id == access.member_id
                else None,
                "source": row.source,
                "original": CaptureOriginal.model_validate(
                    {"text": row.text, "url": row.url, "attachments": attachments.get(row.id, [])}
                ),
                "transcript": row.transcript,
                "status": row.status,
                "visibility": row.visibility,
                "failure": Failure(
                    code=row.failure_code,
                    message="Capture processing could not finish.",
                    retryable=row.failure_retryable,
                )
                if row.failure_code is not None
                else None,
                "client_created_at": row.client_created_at,
                "created_at": row.created_at,
                "updated_at": row.updated_at,
            }
        )
        for row in rows
    ]


async def view(db: AsyncSession, access: ContentAccess, row: CaptureRow) -> Capture:
    return (await views(db, access, [row]))[0]


async def create(
    db: AsyncSession, access: ContentAccess, key: UUID, body: CaptureCreate
) -> tuple[Capture, bool]:
    record_or_404(
        await db.scalar(
            select(User.id)
            .where(
                User.id == access.member_id,
                User.family_id == access.family_id,
                User.role == ROLE_MEMBER,
                User.status == "active",
            )
            .with_for_update(key_share=True)
        )
    )
    digest = sha256(body.model_dump_json().encode()).hexdigest()
    existing = await db.scalar(
        select(CaptureRow).where(
            CaptureRow.idempotency_key == key,
            CaptureRow.created_by == access.member_id,
            access.owned(CaptureRow.family_id, CaptureRow.visibility, CaptureRow.owner_id),
        )
    )
    if existing is not None:
        if existing.request_hash != digest:
            raise ApiError(409, ErrorCode.IDEMPOTENCY_KEY_REUSED, "Idempotency key already used")
        return await view(db, access, existing), True
    if body.conversation_id is None:
        conversation_id = (await current_conversation(db, access)).id
    else:
        conversation_id = record_or_404(
            await db.scalar(
                select(ConversationRow.id).where(
                    ConversationRow.id == body.conversation_id,
                    ConversationRow.family_id == access.family_id,
                    ConversationRow.owner_id == access.member_id,
                )
            )
        )
    if len(set(body.attachment_ids)) != len(body.attachment_ids):
        raise ApiError(400, ErrorCode.BAD_REQUEST, "An attachment can only be included once")
    if body.attachment_ids:
        available = await db.scalars(
            select(AttachmentRow.id)
            .where(
                AttachmentRow.id.in_(body.attachment_ids),
                AttachmentRow.family_id == access.family_id,
                AttachmentRow.created_by == access.member_id,
                ~select(CaptureAttachment.attachment_id)
                .where(CaptureAttachment.attachment_id == AttachmentRow.id)
                .exists(),
            )
            .order_by(AttachmentRow.id)
            .with_for_update(of=AttachmentRow)
        )
        if set(available) != set(body.attachment_ids):
            raise ApiError(404, ErrorCode.NOT_FOUND, "Not found")
    row = CaptureRow(
        family_id=access.family_id,
        created_by=access.member_id,
        owner_id=access.member_id,
        conversation_id=conversation_id,
        source=body.source,
        text=body.text,
        url=body.url,
        visibility=body.visibility or "private",
        status="received",
        idempotency_key=key,
        request_hash=digest,
        client_created_at=body.client_created_at,
    )
    db.add(row)
    await db.flush()
    db.add_all(
        CaptureAttachment(attachment_id=attachment_id, capture_id=row.id, position=position)
        for position, attachment_id in enumerate(body.attachment_ids)
    )
    await enqueue_run(db, row, 1, uuid7(), PROCESSING_VERSION)
    return await view(db, access, row), False


async def set_visibility(
    db: AsyncSession, access: ContentAccess, capture_id: UUID, visibility: Visibility
) -> Capture:
    row = await get(db, access, capture_id, owner_only=True)
    if row.visibility != visibility:
        row.visibility = visibility
        row.updated_at = utcnow()
    return await view(db, access, row)


async def enqueue_run(
    db: AsyncSession, row: CaptureRow, number: int, key: UUID, version: str
) -> None:
    run = ProcessingRun(
        capture_id=row.id, number=number, version=version, idempotency_key=key, status="received"
    )
    db.add(run)
    await db.flush()
    await queue.enqueue(
        db,
        JOB_TYPE,
        {"run_id": str(run.id), "family_id": str(row.family_id), "member_id": str(row.owner_id)},
        f"{JOB_TYPE}:{run.id}",
    )
    row.status, row.failure_code, row.failure_retryable = "received", None, False
    row.updated_at = utcnow()


async def reprocess(
    db: AsyncSession,
    access: ContentAccess,
    capture_id: UUID,
    key: UUID,
    *,
    version: str | None = None,
) -> Capture:
    row = await get(db, access, capture_id, owner_only=True)
    existing = await db.scalar(
        select(ProcessingRun).where(
            ProcessingRun.capture_id == row.id, ProcessingRun.idempotency_key == key
        )
    )
    if existing is not None:
        if version is not None and existing.version != version:
            raise ApiError(409, ErrorCode.IDEMPOTENCY_KEY_REUSED, "Idempotency key already used")
        return await view(db, access, row)
    if row.status in ("received", "processing") or (
        version is None and (row.status != "failed" or not row.failure_retryable)
    ):
        raise ApiError(409, ErrorCode.CONFLICT, "Capture cannot be retried in its current state")
    latest = (
        await db.scalars(
            select(ProcessingRun)
            .where(ProcessingRun.capture_id == row.id)
            .order_by(ProcessingRun.number.desc())
            .limit(1)
        )
    ).one()
    await enqueue_run(db, row, latest.number + 1, key, version or latest.version)
    return await view(db, access, row)


async def attachment_for_read(
    db: AsyncSession, access: ContentAccess, attachment_id: UUID
) -> AttachmentRow:
    return record_or_404(
        await db.scalar(
            select(AttachmentRow)
            .outerjoin(CaptureAttachment, CaptureAttachment.attachment_id == AttachmentRow.id)
            .outerjoin(CaptureRow, CaptureRow.id == CaptureAttachment.capture_id)
            .where(
                AttachmentRow.id == attachment_id,
                AttachmentRow.family_id == access.family_id,
                or_(
                    and_(
                        CaptureRow.id.is_(None),
                        access.owned(
                            AttachmentRow.family_id,
                            literal("private"),
                            AttachmentRow.created_by,
                        ),
                    ),
                    and_(
                        AttachmentRow.family_id == CaptureRow.family_id,
                        AttachmentRow.created_by == CaptureRow.owner_id,
                        access.visible(
                            CaptureRow.family_id, CaptureRow.visibility, CaptureRow.owner_id
                        ),
                    ),
                ),
            )
        )
    )
