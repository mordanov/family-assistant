from dataclasses import dataclass
from datetime import datetime
from hashlib import sha256
from hmac import compare_digest
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from app.api.v1.schemas.assistant import (
    ActionDetail,
    ActionRecord,
    ActionStatus,
    ConfirmResolve,
    DoneResult,
    ProposedAction,
    RejectResolve,
    Resolution,
)
from app.api.v1.schemas.common import RecordRef
from app.core.errors import ApiError, ErrorCode
from app.core.ids import uuid7
from app.domains.capture.models import (
    CaptureAttachment,
    CaptureRow,
    ConversationMessage,
    ConversationRow,
    PendingInteraction,
)
from app.domains.identity import audit
from app.domains.identity.content_access import ContentAccess


@dataclass(frozen=True, slots=True)
class ShareRequest:
    referenced_seq: int
    locale: Literal["en", "ru"]


class ShareNote(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)

    intent: Literal["capture.share"] = "capture.share"
    policy: Literal["confirm-family-note-v1"] = "confirm-family-note-v1"
    target: UUID
    family: UUID
    owner: UUID
    before: Literal["private"] = "private"
    after: Literal["family"] = "family"
    revision: datetime
    note: str = Field(min_length=1)
    locale: Literal["en", "ru"]

    @property
    def summary(self) -> str:
        return (
            "Открыть эту текстовую заметку всем нынешним и будущим членам вашей семьи."
            if self.locale == "ru"
            else "Share this text note with all current and future members of your family."
        )


class StaleAction(ApiError):
    def __init__(self) -> None:
        super().__init__(409, ErrorCode.INTERACTION_STALE, "Action no longer matches confirmation")


def snapshot(row: PendingInteraction) -> ShareNote:
    return ShareNote.model_validate(row.action_snapshot)


def preview(row: PendingInteraction) -> ProposedAction:
    action = snapshot(row)
    digest = sha256(
        f"{row.id}:{row.conversation_id}:{row.expires_at.isoformat()}:{action.model_dump_json()}".encode()
    ).hexdigest()
    return ProposedAction(
        intent=action.intent,
        summary=action.summary,
        action_digest=digest,
        details=[
            ActionDetail(label="Заметка" if action.locale == "ru" else "Note", value=action.note),
            ActionDetail(
                label="Кому доступна" if action.locale == "ru" else "Audience",
                value="Ваша семья (была доступна только вам)"
                if action.locale == "ru"
                else "Your family (was only you)",
            ),
        ],
    )


def record_view(row: PendingInteraction, now: datetime) -> ActionRecord:
    action = snapshot(row)
    status: ActionStatus
    result = None
    if row.status == "resolved" and row.resolution and row.resolution["type"] == "confirmed":
        status = "succeeded"
        result = DoneResult(
            type="done",
            intent=action.intent,
            summary="Заметка открыта вашей семье."
            if action.locale == "ru"
            else "Text note shared with your family.",
            record=RecordRef(
                type="capture",
                id=action.target,
                title="Общая заметка" if action.locale == "ru" else "Shared text note",
            ),
            undo_available=False,
        )
    elif row.status == "resolved":
        status = "rejected"
    elif row.status == "cancelled" or row.expires_at <= now:
        status = "cancelled"
    else:
        status = "awaiting_confirmation"
    updated = (
        datetime.fromisoformat(row.resolution["resolved_at"])
        if row.resolution
        else row.cancelled_at or (row.expires_at if row.expires_at <= now else row.created_at)
    )
    return ActionRecord(
        id=row.id,
        intent=action.intent,
        summary=action.summary,
        status=status,
        interaction_id=row.id,
        result=result,
        created_at=row.created_at,
        updated_at=updated,
    )


async def list_actions(
    db: AsyncSession,
    access: ContentAccess,
    status: ActionStatus | None,
    cursor: UUID | None,
    limit: int,
    now: datetime,
) -> list[ActionRecord]:
    query = (
        select(PendingInteraction)
        .join(ConversationRow, ConversationRow.id == PendingInteraction.conversation_id)
        .where(
            ConversationRow.family_id == access.family_id,
            ConversationRow.owner_id == access.member_id,
            PendingInteraction.type == "confirmation",
        )
    )
    if status == "awaiting_confirmation":
        query = query.where(
            PendingInteraction.status == "pending", PendingInteraction.expires_at > now
        )
    elif status == "cancelled":
        query = query.where(
            (PendingInteraction.status == "cancelled")
            | ((PendingInteraction.status == "pending") & (PendingInteraction.expires_at <= now))
        )
    elif status in {"succeeded", "rejected"}:
        query = query.where(
            PendingInteraction.status == "resolved",
            PendingInteraction.resolution["type"].astext
            == ("confirmed" if status == "succeeded" else "rejected"),
        )
    elif status is not None:
        return []
    if cursor is not None:
        query = query.where(PendingInteraction.id < cursor)
    return [
        record_view(row, now)
        for row in await db.scalars(query.order_by(PendingInteraction.id.desc()).limit(limit + 1))
    ]


def _eligible(row: CaptureRow) -> bool:
    return (
        row.source == "chat_text"
        and bool(row.text)
        and row.url is None
        and row.transcript is None
        and row.visibility == "private"
        and row.status in {"processed", "needs_review"}
    )


async def stage(
    db: AsyncSession,
    access: ContentAccess,
    message: ConversationMessage,
    request: ShareRequest,
    now: datetime,
    expires_at: datetime,
) -> None:
    correction = aliased(ConversationMessage)
    note = await db.scalar(
        select(CaptureRow)
        .join(ConversationMessage, ConversationMessage.capture_id == CaptureRow.id)
        .where(
            ConversationMessage.conversation_id == message.conversation_id,
            ConversationMessage.seq == request.referenced_seq,
            ConversationMessage.role == "user",
            ConversationMessage.seq < message.seq,
            CaptureRow.conversation_id == message.conversation_id,
            CaptureRow.family_id == access.family_id,
            CaptureRow.owner_id == access.member_id,
            ~select(correction.id)
            .where(
                correction.conversation_id == message.conversation_id,
                correction.supersedes_seq == request.referenced_seq,
            )
            .exists(),
            ~select(CaptureAttachment.attachment_id)
            .where(CaptureAttachment.capture_id == CaptureRow.id)
            .exists(),
        )
    )
    if note is None or note.text is None or not _eligible(note):
        return
    action = ShareNote(
        target=note.id,
        family=access.family_id,
        owner=access.member_id,
        revision=note.updated_at,
        note=note.text,
        locale=request.locale,
    )
    row = PendingInteraction(
        id=uuid7(),
        conversation_id=message.conversation_id,
        message_id=message.id,
        type="confirmation",
        status="pending",
        prompt=action.summary,
        options=[],
        action_snapshot=action.model_dump(mode="json"),
        created_at=now,
        expires_at=expires_at,
    )
    db.add(row)
    _audit(db, access, row.id, "confirmation_required")


async def lock_target(
    db: AsyncSession, access: ContentAccess, row: PendingInteraction
) -> CaptureRow | None:
    action = snapshot(row)
    if action.family != access.family_id or action.owner != access.member_id:
        return None
    return await db.scalar(
        select(CaptureRow)
        .where(
            CaptureRow.id == action.target,
            CaptureRow.conversation_id == row.conversation_id,
            CaptureRow.family_id == access.family_id,
            CaptureRow.owner_id == access.member_id,
        )
        .with_for_update(of=CaptureRow)
    )


def decide(
    db: AsyncSession,
    access: ContentAccess,
    row: PendingInteraction,
    note: CaptureRow | None,
    request: ConfirmResolve | RejectResolve,
    key: UUID,
    now: datetime,
    *,
    superseded: bool = False,
) -> Resolution:
    action = snapshot(row)
    if isinstance(request, RejectResolve):
        _audit(db, access, row.id, "rejected", key)
        return Resolution(type="rejected", resolved_at=now)
    if not request.action_digest.isascii() or not compare_digest(
        request.action_digest, preview(row).action_digest
    ):
        raise ApiError(409, ErrorCode.INTERACTION_STALE, "Action no longer matches confirmation")
    if (
        superseded
        or note is None
        or note.id != action.target
        or note.updated_at != action.revision
        or note.text != action.note
        or not _eligible(note)
    ):
        row.status = "cancelled"
        row.cancelled_at = now
        audit_cancellation(db, access, row.id, key)
        raise StaleAction()
    note.visibility = action.after
    note.updated_at = now
    _audit(db, access, row.id, "confirmed", key)
    _audit(db, access, row.id, "succeeded", key)
    return Resolution(type="confirmed", resolved_at=now)


def audit_cancellation(
    db: AsyncSession,
    access: ContentAccess,
    action_id: UUID,
    key: UUID | None = None,
) -> None:
    _audit(db, access, action_id, "cancelled", key)


def _audit(
    db: AsyncSession,
    access: ContentAccess,
    action_id: UUID,
    decision: str,
    key: UUID | None = None,
) -> None:
    audit.record(
        db,
        family_id=access.family_id,
        actor=audit.Actor("member", access.member_id, "member"),
        action=f"assistant_action.{decision}",
        target_type="assistant_action",
        target_id=action_id,
        metadata={"intent": "capture.share", **({"idempotency_key": str(key)} if key else {})},
    )
