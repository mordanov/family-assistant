from collections.abc import Awaitable, Callable
from datetime import datetime, timedelta
from hashlib import sha256
from uuid import UUID

from sqlalchemy import ColumnElement, String, cast, func, literal, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from app.api.v1.schemas.assistant import (
    AnswerResolve,
    ChooseResolve,
    ConfirmResolve,
    Conversation,
    Interaction,
    InteractionOption,
    InteractionStatus,
    Message,
    RejectResolve,
    Resolution,
    ResolveRequest,
)
from app.core.clock import utcnow
from app.core.errors import ApiError, ErrorCode
from app.domains.capture import actions
from app.domains.capture.assistant_types import RecentMessage
from app.domains.capture.models import (
    CaptureRow,
    ConversationMessage,
    ConversationRow,
    PendingInteraction,
)
from app.domains.identity.content_access import ContentAccess, record_or_404
from app.domains.identity.models import ROLE_MEMBER, User
from app.domains.recipes.client import KitchenClient

INTERACTION_TTL = timedelta(hours=24)
CONTEXT_MESSAGES = 8
CONTEXT_CHARS = 800


def _scope(access: ContentAccess) -> ColumnElement[bool]:
    return access.owned(ConversationRow.family_id, literal("private"), ConversationRow.owner_id)


async def owned(db: AsyncSession, access: ContentAccess, thread_id: UUID) -> ConversationRow:
    return record_or_404(
        await db.scalar(
            select(ConversationRow).where(ConversationRow.id == thread_id, _scope(access))
        )
    )


async def view(db: AsyncSession, row: ConversationRow) -> Conversation:
    last = await db.scalar(
        select(ConversationMessage)
        .where(ConversationMessage.conversation_id == row.id)
        .order_by(ConversationMessage.seq.desc())
        .limit(1)
    )
    return Conversation(
        id=row.id,
        started_at=row.started_at,
        last_message_at=last.created_at if last else None,
        last_seq=last.seq if last else 0,
    )


async def lock_thread(db: AsyncSession, thread_id: UUID) -> None:
    await db.execute(
        select(ConversationRow.id)
        .where(ConversationRow.id == thread_id)
        .with_for_update(of=ConversationRow, key_share=True)
    )


async def is_superseded(db: AsyncSession, capture: CaptureRow) -> bool:
    original_seq = (
        select(ConversationMessage.seq)
        .where(ConversationMessage.capture_id == capture.id, ConversationMessage.role == "user")
        .scalar_subquery()
    )
    return bool(
        await db.scalar(
            select(
                select(ConversationMessage.id)
                .where(
                    ConversationMessage.conversation_id == capture.conversation_id,
                    ConversationMessage.supersedes_seq == original_seq,
                )
                .exists()
            )
        )
    )


async def append(
    db: AsyncSession,
    capture: CaptureRow,
    role: str,
    text: str | None,
    *,
    supersedes_seq: int | None = None,
) -> ConversationMessage:
    await lock_thread(db, capture.conversation_id)
    last_seq = await db.scalar(
        select(func.max(ConversationMessage.seq)).where(
            ConversationMessage.conversation_id == capture.conversation_id
        )
    )
    message = ConversationMessage(
        conversation_id=capture.conversation_id,
        capture_id=capture.id,
        seq=(last_seq or 0) + 1,
        role=role,
        text=text,
        supersedes_seq=supersedes_seq,
    )
    db.add(message)
    await db.flush()
    return message


async def add_prompt(
    db: AsyncSession, message: ConversationMessage, prompt: str, options: list[str]
) -> None:
    now = utcnow()
    db.add(
        PendingInteraction(
            conversation_id=message.conversation_id,
            message_id=message.id,
            type="choice" if options else "clarification",
            status="pending",
            prompt=prompt,
            options=[
                InteractionOption(id=str(index + 1), label=label).model_dump(mode="json")
                for index, label in enumerate(options)
            ],
            created_at=now,
            expires_at=now + INTERACTION_TTL,
        )
    )


async def cancel_superseded_prompts(
    db: AsyncSession,
    capture: CaptureRow,
    supersedes_seq: int | None,
) -> None:
    message_ids = select(ConversationMessage.id).where(
        ConversationMessage.conversation_id == capture.conversation_id,
        ConversationMessage.capture_id == capture.id,
    )
    affected: ColumnElement[bool] = PendingInteraction.message_id.in_(message_ids)
    if supersedes_seq is not None:
        target_capture = (
            select(ConversationMessage.capture_id)
            .where(
                ConversationMessage.conversation_id == capture.conversation_id,
                ConversationMessage.seq == supersedes_seq,
                ConversationMessage.role == "user",
            )
            .scalar_subquery()
        )
        target_messages = select(ConversationMessage.id).where(
            ConversationMessage.conversation_id == capture.conversation_id,
            ConversationMessage.capture_id == target_capture,
        )
        affected = or_(
            affected,
            PendingInteraction.message_id.in_(target_messages),
            PendingInteraction.action_snapshot["target"].astext == cast(target_capture, String),
        )
    now = utcnow()
    cancelled = await db.execute(
        update(PendingInteraction)
        .where(
            PendingInteraction.conversation_id == capture.conversation_id,
            affected,
            PendingInteraction.status == "pending",
            PendingInteraction.expires_at > now,
        )
        .values(status="cancelled", cancelled_at=now)
        .returning(PendingInteraction.id, PendingInteraction.type)
    )
    access = ContentAccess(capture.family_id, capture.owner_id)
    for action_id, kind in cancelled:
        if kind == "confirmation":
            actions.audit_cancellation(db, access, action_id)


async def context(
    db: AsyncSession, access: ContentAccess, capture: CaptureRow, before: int | None
) -> tuple[tuple[RecentMessage, ...], str | None]:
    origin = aliased(ConversationMessage)
    correction = aliased(ConversationMessage)
    correction_origin = aliased(ConversationMessage)
    superseded = (
        select(correction.id)
        .join(correction_origin, correction_origin.capture_id == correction.capture_id)
        .where(
            correction.conversation_id == capture.conversation_id,
            correction.supersedes_seq == origin.seq,
            correction_origin.role == "user",
            correction_origin.seq < before if before is not None else literal(True),
        )
        .correlate(origin)
        .exists()
    )
    query = (
        select(ConversationMessage, CaptureRow.transcript)
        .join(ConversationRow, ConversationRow.id == ConversationMessage.conversation_id)
        .join(CaptureRow, CaptureRow.id == ConversationMessage.capture_id)
        .join(origin, origin.capture_id == CaptureRow.id)
        .where(
            ConversationMessage.conversation_id == capture.conversation_id,
            ConversationMessage.capture_id != capture.id,
            origin.role == "user",
            origin.seq < before if before is not None else literal(True),
            _scope(access),
            ~superseded,
            or_(ConversationMessage.text.is_not(None), CaptureRow.transcript.is_not(None)),
        )
        .order_by(ConversationMessage.seq.desc())
        .limit(CONTEXT_MESSAGES)
    )
    rows = list(await db.execute(query))
    prompt = await db.scalar(
        select(PendingInteraction.prompt)
        .join(ConversationRow, ConversationRow.id == PendingInteraction.conversation_id)
        .where(PendingInteraction.response_capture_id == capture.id, _scope(access))
    )
    return tuple(
        RecentMessage(row.seq, row.role, (row.text or transcript or "")[:CONTEXT_CHARS])
        for row, transcript in reversed(rows)
    ), prompt


def interaction_view(row: PendingInteraction, now: datetime) -> Interaction:
    status = "expired" if row.status == "pending" and row.expires_at <= now else row.status
    return Interaction.model_validate(
        {
            "id": row.id,
            "conversation_id": row.conversation_id,
            "type": row.type,
            "status": status,
            "prompt": row.prompt,
            "options": row.options,
            "proposed_action": actions.preview(row) if row.type == "confirmation" else None,
            "resolution": row.resolution,
            "created_at": row.created_at,
            "expires_at": row.expires_at,
        }
    )


async def messages(
    db: AsyncSession,
    access: ContentAccess,
    thread_id: UUID,
    cursor: UUID | None,
    after_seq: int | None,
    limit: int,
) -> list[Message]:
    await owned(db, access, thread_id)
    if cursor is not None and after_seq is not None:
        raise ApiError(400, ErrorCode.BAD_REQUEST, "Use cursor or after_seq, not both")
    query = (
        select(ConversationMessage, PendingInteraction, CaptureRow.transcript)
        .join(ConversationRow, ConversationRow.id == ConversationMessage.conversation_id)
        .join(CaptureRow, CaptureRow.id == ConversationMessage.capture_id)
        .outerjoin(PendingInteraction, PendingInteraction.message_id == ConversationMessage.id)
        .where(ConversationMessage.conversation_id == thread_id, _scope(access))
    )
    if after_seq is not None:
        query = query.where(ConversationMessage.seq > after_seq).order_by(ConversationMessage.seq)
    else:
        if cursor is not None:
            boundary = record_or_404(
                await db.scalar(
                    select(ConversationMessage.seq).where(
                        ConversationMessage.conversation_id == thread_id,
                        ConversationMessage.id == cursor,
                    )
                )
            )
            query = query.where(ConversationMessage.seq < boundary)
        query = query.order_by(ConversationMessage.seq.desc())
    now = utcnow()
    return [
        Message.model_validate(
            {
                "id": row.id,
                "conversation_id": thread_id,
                "seq": row.seq,
                "role": row.role,
                "created_at": row.created_at,
                "text": (row.text or transcript) if row.role == "user" else row.text,
                "capture_id": row.capture_id,
                "interaction": interaction_view(pending, now) if pending else None,
            }
        )
        for row, pending, transcript in await db.execute(query.limit(limit + 1))
    ]


async def interactions(
    db: AsyncSession,
    access: ContentAccess,
    status: InteractionStatus | None,
    cursor: UUID | None,
    limit: int,
) -> list[Interaction]:
    now = utcnow()
    query = (
        select(PendingInteraction)
        .join(ConversationRow, ConversationRow.id == PendingInteraction.conversation_id)
        .where(_scope(access))
    )
    if status == "expired":
        query = query.where(
            PendingInteraction.status == "pending", PendingInteraction.expires_at <= now
        )
    elif status == "pending":
        query = query.where(
            PendingInteraction.status == status, PendingInteraction.expires_at > now
        )
    elif status is not None:
        query = query.where(PendingInteraction.status == status)
    if cursor is not None:
        query = query.where(PendingInteraction.id < cursor)
    return [
        interaction_view(row, now)
        for row in await db.scalars(query.order_by(PendingInteraction.id.desc()).limit(limit + 1))
    ]


async def get_interaction(
    db: AsyncSession, access: ContentAccess, interaction_id: UUID, *, lock: bool = False
) -> PendingInteraction:
    query = (
        select(PendingInteraction)
        .join(ConversationRow, ConversationRow.id == PendingInteraction.conversation_id)
        .where(PendingInteraction.id == interaction_id, _scope(access))
    )
    if lock:
        query = query.with_for_update(of=PendingInteraction).execution_options(
            populate_existing=True
        )
    return record_or_404(await db.scalar(query))


async def resolve(
    db: AsyncSession,
    access: ContentAccess,
    interaction_id: UUID,
    key: UUID,
    body: ResolveRequest,
    submit: Callable[[UUID, str, datetime], Awaitable[UUID]],
    kitchen_client: KitchenClient | None = None,
) -> Interaction:
    interaction = await get_interaction(db, access, interaction_id)
    thread = interaction.conversation_id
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
    # The worker locks the capture before its thread; confirmation uses the same order.
    note = (
        await actions.lock_target(db, access, interaction)
        if interaction.type == "confirmation" and isinstance(body, ConfirmResolve)
        else None
    )
    await lock_thread(db, thread)
    row = await get_interaction(db, access, interaction_id, lock=True)
    now = utcnow()
    fingerprint = sha256(body.model_dump_json().encode()).hexdigest()
    if row.resolution_key == key:
        if row.resolution_hash != fingerprint:
            raise ApiError(409, ErrorCode.IDEMPOTENCY_KEY_REUSED, "Idempotency key already used")
        return interaction_view(row, now)
    if row.status == "cancelled":
        raise ApiError(409, ErrorCode.INTERACTION_STALE, "Interaction is no longer current")
    if row.status != "pending":
        raise ApiError(409, ErrorCode.INTERACTION_ALREADY_RESOLVED, "Interaction already resolved")
    if row.expires_at <= now:
        raise ApiError(409, ErrorCode.INTERACTION_EXPIRED, "Interaction expired")
    if isinstance(body, (ConfirmResolve, RejectResolve)) and row.type == "confirmation":
        resolution = await actions.decide(
            db,
            access,
            row,
            note,
            body,
            key,
            now,
            superseded=note is not None and await is_superseded(db, note),
            kitchen_client=kitchen_client,
        )
        answer = None
    elif isinstance(body, AnswerResolve) and row.type == "clarification":
        resolution = Resolution(type="answered", resolved_at=now)
        answer = body.text
    elif isinstance(body, ChooseResolve) and row.type == "choice":
        option = next((item for item in row.options if item["id"] == body.option_id), None)
        if option is None:
            raise ApiError(400, ErrorCode.BAD_REQUEST, "Unknown option")
        resolution = Resolution(type="chosen", option_id=body.option_id, resolved_at=now)
        answer = str(option["label"])
    else:
        raise ApiError(409, ErrorCode.INTERACTION_STALE, "Resolution does not match interaction")
    if answer is not None:
        row.response_capture_id = await submit(row.conversation_id, answer, now)
    row.status = "resolved"
    row.resolution_key = key
    row.resolution_hash = fingerprint
    row.resolution = resolution.model_dump(mode="json")
    return interaction_view(row, now)
