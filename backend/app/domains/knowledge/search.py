import base64
import binascii
import json
import logging
import math
from dataclasses import dataclass
from datetime import datetime
from typing import Any, cast
from uuid import UUID

from sqlalchemy import and_, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased
from sqlalchemy.sql import ColumnElement

from app.api.v1.schemas.assistant import SearchHit, SearchRequest
from app.api.v1.schemas.common import Page, RecordRef
from app.core.errors import ApiError, ErrorCode
from app.domains.capture.models import CaptureRow, ConversationMessage
from app.domains.identity.content_access import ContentAccess
from app.domains.knowledge.embeddings import EmbeddingProvider
from app.domains.knowledge.models import (
    EMBEDDING_DIMENSIONS,
    CaptureEmbedding,
    CaptureRelationship,
    CaptureTopic,
)
from app.infrastructure.openai_capture import EmbeddingFailure

logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class _Cursor:
    score: float
    created_at: datetime
    capture_id: UUID


def _encode_cursor(cursor: _Cursor) -> str:
    payload = json.dumps(
        {
            "score": cursor.score,
            "created_at": cursor.created_at.isoformat(),
            "capture_id": str(cursor.capture_id),
        },
        separators=(",", ":"),
    ).encode()
    return base64.urlsafe_b64encode(payload).decode().rstrip("=")


def _decode_cursor(value: str) -> _Cursor:
    try:
        payload = base64.b64decode(value + "=" * (-len(value) % 4), altchars=b"-_", validate=True)
        data = json.loads(payload)
        if not isinstance(data, dict):
            raise ValueError("cursor must be an object")
        score = data["score"]
        created_at = datetime.fromisoformat(data["created_at"])
        if (
            isinstance(score, bool)
            or not isinstance(score, (float, int))
            or not math.isfinite(score)
            or not 0 <= score <= 1
            or created_at.tzinfo is None
        ):
            raise ValueError("invalid cursor values")
        return _Cursor(float(score), created_at, UUID(data["capture_id"]))
    except (
        binascii.Error,
        KeyError,
        TypeError,
        ValueError,
        json.JSONDecodeError,
    ) as exc:
        raise ApiError(400, ErrorCode.BAD_REQUEST, "Invalid cursor") from exc


def _title(capture: CaptureRow) -> str:
    content = capture.text or capture.transcript or capture.url or "Voice capture"
    return " ".join(content.split())[:120]


def _snippet(capture: CaptureRow) -> str:
    content = capture.text or capture.transcript or capture.url or ""
    normalized = " ".join(content.split())
    return normalized if len(normalized) <= 240 else f"{normalized[:237].rstrip()}..."


async def search_captures(
    db: AsyncSession,
    access: ContentAccess,
    request: SearchRequest,
    provider: EmbeddingProvider | None = None,
    model: str | None = None,
) -> Page[SearchHit]:
    topic_labels = (
        select(func.string_agg(CaptureTopic.label, " "))
        .where(CaptureTopic.capture_id == CaptureRow.id)
        .scalar_subquery()
    )
    content = func.concat_ws(
        " ", CaptureRow.text, CaptureRow.transcript, CaptureRow.url, topic_labels
    )
    document = func.to_tsvector("simple", content)
    terms = func.websearch_to_tsquery("simple", request.q)
    raw_score = func.ts_rank_cd(document, terms)
    lexical_score = raw_score / (1 + raw_score)
    score: ColumnElement[Any] = cast(ColumnElement[Any], lexical_score)
    statement = select(CaptureRow, score.label("score")).where(
        access.visible(CaptureRow.family_id, CaptureRow.visibility, CaptureRow.owner_id)
    )
    semantic_vector: list[float] | None = None
    if provider is not None:
        if model is None:
            raise ValueError("embedding model is required when semantic search is enabled")
        try:
            vector = list(await provider.embed(request.q))
            if len(vector) != EMBEDDING_DIMENSIONS or any(
                isinstance(value, bool)
                or not isinstance(value, (int, float))
                or not math.isfinite(value)
                for value in vector
            ):
                raise EmbeddingFailure("embedding_invalid", retryable=False)
        except EmbeddingFailure as exc:
            logger.warning("Semantic search unavailable; using lexical search: %s", exc.code)
        else:
            semantic_vector = vector
    if semantic_vector is not None:
        assert model is not None
        distance = CaptureEmbedding.embedding.cosine_distance(semantic_vector)
        semantic_score = func.coalesce(func.greatest(0.0, 1.0 - distance / 2.0), 0.0)
        score = cast(ColumnElement[Any], func.greatest(lexical_score, semantic_score))
        statement = (
            select(CaptureRow, score.label("score"))
            .outerjoin(
                CaptureEmbedding,
                and_(
                    CaptureEmbedding.capture_id == CaptureRow.id,
                    CaptureEmbedding.model == model,
                ),
            )
            .where(
                access.visible(CaptureRow.family_id, CaptureRow.visibility, CaptureRow.owner_id),
                or_(
                    document.op("@@")(terms),
                    CaptureEmbedding.capture_id.is_not(None),
                ),
            )
        )
    else:
        statement = statement.where(document.op("@@")(terms))
    if request.created_after is not None:
        statement = statement.where(CaptureRow.created_at >= request.created_after)
    if request.created_before is not None:
        statement = statement.where(CaptureRow.created_at <= request.created_before)
    if request.status is not None:
        statement = statement.where(CaptureRow.status == request.status)
    if request.cursor is not None:
        cursor = _decode_cursor(request.cursor)
        statement = statement.where(
            or_(
                score < cursor.score,
                and_(
                    score == cursor.score,
                    CaptureRow.created_at < cursor.created_at,
                ),
                and_(
                    score == cursor.score,
                    CaptureRow.created_at == cursor.created_at,
                    CaptureRow.id < cursor.capture_id,
                ),
            )
        )

    rows = (
        await db.execute(
            statement.order_by(
                score.desc(), CaptureRow.created_at.desc(), CaptureRow.id.desc()
            ).limit(request.limit + 1)
        )
    ).all()
    has_more = len(rows) > request.limit
    rows = rows[: request.limit]
    related: dict[UUID, list[RecordRef]] = {}
    if rows:
        capture_ids = {capture.id for capture, _ in rows}
        source = aliased(CaptureRow)
        target = aliased(CaptureRow)
        linked_rows = await db.execute(
            select(CaptureRelationship, source, target)
            .join(source, source.id == CaptureRelationship.source_capture_id)
            .join(target, target.id == CaptureRelationship.target_capture_id)
            .where(
                CaptureRelationship.status == "accepted",
                ~select(ConversationMessage.id)
                .where(
                    ConversationMessage.conversation_id == source.conversation_id,
                    or_(
                        ConversationMessage.supersedes_seq == CaptureRelationship.source_seq,
                        ConversationMessage.supersedes_seq == CaptureRelationship.target_seq,
                    ),
                )
                .exists(),
                or_(
                    source.id.in_(capture_ids),
                    target.id.in_(capture_ids),
                ),
                access.visible(source.family_id, source.visibility, source.owner_id),
                access.visible(target.family_id, target.visibility, target.owner_id),
            )
            .order_by(CaptureRelationship.created_at, CaptureRelationship.id)
        )
        for _, source_capture, target_capture in linked_rows:
            if source_capture.id in capture_ids:
                related.setdefault(source_capture.id, []).append(
                    RecordRef(
                        type="capture",
                        id=target_capture.id,
                        title=_title(target_capture),
                    )
                )
            if target_capture.id in capture_ids:
                related.setdefault(target_capture.id, []).append(
                    RecordRef(
                        type="capture",
                        id=source_capture.id,
                        title=_title(source_capture),
                    )
                )
    items = []
    for capture, raw_score in rows:
        title = _title(capture)
        items.append(
            SearchHit(
                capture_id=capture.id,
                title=title,
                snippet=_snippet(capture),
                score=float(raw_score),
                created_at=capture.created_at,
                record=RecordRef(type="capture", id=capture.id, title=title),
                related=related.get(capture.id, []),
            )
        )
    next_cursor = None
    if has_more and rows:
        capture, raw_score = rows[-1]
        next_cursor = _encode_cursor(_Cursor(float(raw_score), capture.created_at, capture.id))
    return Page(items=items, next_cursor=next_cursor)
