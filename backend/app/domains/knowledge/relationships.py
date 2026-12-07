from datetime import datetime
from uuid import UUID

from sqlalchemy import and_, or_, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased
from sqlalchemy.sql import Select

from app.api.v1.schemas.assistant import RelationshipSuggestion
from app.api.v1.schemas.common import RecordRef
from app.core.clock import utcnow
from app.core.errors import ApiError, ErrorCode
from app.domains.capture.assistant_types import Extraction
from app.domains.capture.models import CaptureRow, ConversationMessage
from app.domains.identity.content_access import ContentAccess
from app.domains.knowledge.models import CaptureRelationship, CaptureTopic

AUTO_ACCEPT_CONFIDENCE = 0.95


async def expire_superseded(
    db: AsyncSession, capture: CaptureRow, target_seq: int, now: datetime
) -> None:
    target_capture_id = await db.scalar(
        select(ConversationMessage.capture_id).where(
            ConversationMessage.conversation_id == capture.conversation_id,
            ConversationMessage.seq == target_seq,
            ConversationMessage.role == "user",
        )
    )
    if target_capture_id is None:
        return
    await db.execute(
        update(CaptureRelationship)
        .where(
            or_(
                CaptureRelationship.source_capture_id == target_capture_id,
                CaptureRelationship.target_capture_id == target_capture_id,
            ),
            CaptureRelationship.status.in_(("pending", "accepted", "rejected")),
        )
        .values(status="expired", resolved_at=now)
    )


async def persist_extraction(
    db: AsyncSession, capture: CaptureRow, interpretation: dict[str, object]
) -> None:
    output = interpretation.get("output")
    if not isinstance(output, dict):
        return
    extraction = Extraction.model_validate(output)
    model = interpretation.get("model")
    prompt_version = interpretation.get("prompt_version")
    if not isinstance(model, str) or not isinstance(prompt_version, str):
        return
    source_seq = await db.scalar(
        select(ConversationMessage.seq).where(
            ConversationMessage.capture_id == capture.id,
            ConversationMessage.role == "user",
        )
    )
    if source_seq is None:
        return
    for label in extraction.topics:
        await db.execute(
            insert(CaptureTopic)
            .values(
                capture_id=capture.id,
                label=label,
                model=model,
                prompt_version=prompt_version,
            )
            .on_conflict_do_nothing()
        )
    for candidate in extraction.references:
        target = await db.scalar(
            select(CaptureRow)
            .join(ConversationMessage, ConversationMessage.capture_id == CaptureRow.id)
            .where(
                ConversationMessage.conversation_id == capture.conversation_id,
                ConversationMessage.seq == candidate.target_seq,
                ConversationMessage.role == "user",
                ConversationMessage.seq < source_seq,
                ContentAccess(capture.family_id, capture.owner_id).visible(
                    CaptureRow.family_id, CaptureRow.visibility, CaptureRow.owner_id
                ),
            )
        )
        if target is None:
            continue
        superseded = await db.scalar(
            select(ConversationMessage.id)
            .where(
                ConversationMessage.conversation_id == capture.conversation_id,
                ConversationMessage.supersedes_seq == candidate.target_seq,
            )
            .limit(1)
        )
        if superseded is not None:
            continue
        await db.execute(
            insert(CaptureRelationship)
            .values(
                family_id=capture.family_id,
                source_capture_id=capture.id,
                target_capture_id=target.id,
                source_seq=source_seq,
                target_seq=candidate.target_seq,
                relation_type=candidate.relation_type,
                rationale=candidate.rationale,
                confidence=candidate.confidence,
                provenance="ai_inferred",
                model=model,
                prompt_version=prompt_version,
                status=(
                    "accepted" if candidate.confidence >= AUTO_ACCEPT_CONFIDENCE else "pending"
                ),
                created_at=utcnow(),
                resolved_at=(utcnow() if candidate.confidence >= AUTO_ACCEPT_CONFIDENCE else None),
            )
            .on_conflict_do_nothing(constraint="uq_capture_relationships_identity")
        )
    await db.flush()


def _record_ref(capture: CaptureRow) -> RecordRef:
    content = capture.text or capture.transcript or capture.url or "Capture"
    title = " ".join(content.split())[:120]
    return RecordRef(type="capture", id=capture.id, title=title)


def _view(
    row: CaptureRelationship, source: CaptureRow, target: CaptureRow
) -> RelationshipSuggestion:
    return RelationshipSuggestion(
        id=row.id,
        source=_record_ref(source),
        target=_record_ref(target),
        relation_type=row.relation_type,
        rationale=row.rationale,
        confidence=row.confidence,
        provenance=row.provenance,
        model=row.model,
        prompt_version=row.prompt_version,
        status=row.status,
        source_seq=row.source_seq,
        target_seq=row.target_seq,
        created_at=row.created_at,
        resolved_at=row.resolved_at,
    )


def _scoped_rows(
    access: ContentAccess,
) -> tuple[Select[CaptureRelationship, CaptureRow, CaptureRow], type[CaptureRow], type[CaptureRow]]:
    source = aliased(CaptureRow)
    target = aliased(CaptureRow)
    statement = (
        select(CaptureRelationship, source, target)
        .join(source, source.id == CaptureRelationship.source_capture_id)
        .join(target, target.id == CaptureRelationship.target_capture_id)
        .where(
            CaptureRelationship.family_id == access.family_id,
            access.visible(source.family_id, source.visibility, source.owner_id),
            access.visible(target.family_id, target.visibility, target.owner_id),
            source.conversation_id == target.conversation_id,
            CaptureRelationship.target_seq < CaptureRelationship.source_seq,
            select(ConversationMessage.id)
            .where(
                ConversationMessage.conversation_id == source.conversation_id,
                ConversationMessage.capture_id == source.id,
                ConversationMessage.seq == CaptureRelationship.source_seq,
                ConversationMessage.role == "user",
            )
            .exists(),
            select(ConversationMessage.id)
            .where(
                ConversationMessage.conversation_id == target.conversation_id,
                ConversationMessage.capture_id == target.id,
                ConversationMessage.seq == CaptureRelationship.target_seq,
                ConversationMessage.role == "user",
            )
            .exists(),
        )
    )
    return statement, source, target


async def list_suggestions(
    db: AsyncSession,
    access: ContentAccess,
    *,
    status: str | None = "pending",
    limit: int = 50,
    cursor: UUID | None = None,
) -> list[RelationshipSuggestion]:
    statement, source, _ = _scoped_rows(access)
    stale = (
        select(ConversationMessage.id)
        .where(
            ConversationMessage.conversation_id == source.conversation_id,
            or_(
                ConversationMessage.supersedes_seq == CaptureRelationship.source_seq,
                ConversationMessage.supersedes_seq == CaptureRelationship.target_seq,
            ),
        )
        .exists()
    )
    if status not in {None, "expired"}:
        statement = statement.where(~stale)
    if status is not None:
        statement = statement.where(CaptureRelationship.status == status)
    if cursor is not None:
        cursor_created_at = (
            select(CaptureRelationship.created_at)
            .where(CaptureRelationship.id == cursor)
            .scalar_subquery()
        )
        statement = statement.where(
            or_(
                CaptureRelationship.created_at < cursor_created_at,
                and_(
                    CaptureRelationship.created_at == cursor_created_at,
                    CaptureRelationship.id > cursor,
                ),
            )
        )
    rows = await db.execute(
        statement.order_by(CaptureRelationship.created_at.desc(), CaptureRelationship.id).limit(
            limit
        )
    )
    suggestions = []
    for row in rows:
        relationship, source_capture, target_capture = row
        suggestions.append(_view(relationship, source_capture, target_capture))
    return suggestions


async def _load(
    db: AsyncSession, access: ContentAccess, relationship_id: UUID
) -> tuple[CaptureRelationship, CaptureRow, CaptureRow]:
    statement, source, target = _scoped_rows(access)
    result = await db.execute(
        statement.where(CaptureRelationship.id == relationship_id).with_for_update(
            of=CaptureRelationship
        )
    )
    row = result.one_or_none()
    if row is None:
        raise ApiError(404, ErrorCode.NOT_FOUND, "Not found")
    relationship, source_capture, target_capture = row
    source_sequence_match = await db.scalar(
        select(
            select(ConversationMessage.id)
            .where(
                ConversationMessage.conversation_id == source_capture.conversation_id,
                ConversationMessage.capture_id == source_capture.id,
                ConversationMessage.seq == relationship.source_seq,
                ConversationMessage.role == "user",
            )
            .exists()
        )
    )
    target_sequence_match = await db.scalar(
        select(
            select(ConversationMessage.id)
            .where(
                ConversationMessage.conversation_id == source_capture.conversation_id,
                ConversationMessage.capture_id == target_capture.id,
                ConversationMessage.seq == relationship.target_seq,
                ConversationMessage.role == "user",
            )
            .exists()
        )
    )
    if (
        source_capture.conversation_id != target_capture.conversation_id
        or relationship.target_seq >= relationship.source_seq
        or not source_sequence_match
        or not target_sequence_match
    ):
        raise ApiError(404, ErrorCode.NOT_FOUND, "Not found")
    stale = await db.scalar(
        select(ConversationMessage.id)
        .where(
            ConversationMessage.conversation_id == source_capture.conversation_id,
            or_(
                ConversationMessage.supersedes_seq == relationship.source_seq,
                ConversationMessage.supersedes_seq == relationship.target_seq,
            ),
        )
        .limit(1)
    )
    if stale is not None:
        raise ApiError(409, ErrorCode.INTERACTION_STALE, "Relationship target is no longer current")
    return relationship, source_capture, target_capture


async def resolve(
    db: AsyncSession,
    access: ContentAccess,
    relationship_id: UUID,
    decision: str,
) -> RelationshipSuggestion:
    relationship, source, target = await _load(db, access, relationship_id)
    if relationship.status != "pending":
        raise ApiError(409, ErrorCode.CONFLICT, "Relationship is no longer pending")
    relationship.status = "accepted" if decision == "accept" else "rejected"
    relationship.resolved_at = utcnow()
    await db.flush()
    return _view(relationship, source, target)


async def undo(
    db: AsyncSession, access: ContentAccess, relationship_id: UUID
) -> RelationshipSuggestion:
    relationship, source, target = await _load(db, access, relationship_id)
    if relationship.status not in {"accepted", "rejected"}:
        raise ApiError(409, ErrorCode.CONFLICT, "Relationship cannot be undone")
    relationship.status = "pending"
    relationship.resolved_at = None
    await db.flush()
    return _view(relationship, source, target)
