import math
from collections.abc import Sequence
from datetime import datetime
from typing import Protocol
from uuid import UUID

from sqlalchemy import and_, delete, func, or_, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.clock import utcnow
from app.domains.capture.models import CaptureRow
from app.domains.identity.content_access import ContentAccess
from app.domains.jobs import queue
from app.domains.jobs.models import Job
from app.domains.knowledge.models import EMBEDDING_DIMENSIONS, CaptureEmbedding
from app.infrastructure.db import Database
from app.infrastructure.openai_capture import EmbeddingFailure

JOB_TYPE = "knowledge.embed"
LEASE_SECONDS = 60


class EmbeddingProvider(Protocol):
    async def embed(self, text: str) -> Sequence[float]: ...


async def enqueue_capture_index(
    db: AsyncSession,
    capture_id: UUID,
    family_id: UUID,
    owner_id: UUID,
    updated_at: datetime,
    model: str,
) -> None:
    await queue.enqueue(
        db,
        JOB_TYPE,
        {
            "capture_id": str(capture_id),
            "family_id": str(family_id),
            "owner_id": str(owner_id),
            "source_updated_at": updated_at.isoformat(),
            "model": model,
        },
        f"{JOB_TYPE}:{capture_id}:{model}:{updated_at.isoformat()}",
    )


async def invalidate_capture(db: AsyncSession, capture_id: UUID) -> None:
    await db.execute(delete(CaptureEmbedding).where(CaptureEmbedding.capture_id == capture_id))


async def schedule_index_once(db: AsyncSession, model: str, *, limit: int = 100) -> int:
    content_length = func.length(
        func.trim(func.concat_ws(" ", CaptureRow.text, CaptureRow.transcript, CaptureRow.url))
    )
    rows = await db.execute(
        select(CaptureRow.id, CaptureRow.family_id, CaptureRow.owner_id, CaptureRow.updated_at)
        .outerjoin(
            CaptureEmbedding,
            and_(
                CaptureEmbedding.capture_id == CaptureRow.id,
                CaptureEmbedding.model == model,
            ),
        )
        .where(
            CaptureRow.status.in_(("processed", "needs_review", "failed")),
            or_(
                CaptureEmbedding.capture_id.is_(None),
                CaptureEmbedding.indexed_at < CaptureRow.updated_at,
            ),
            content_length > 0,
        )
        .order_by(CaptureRow.updated_at, CaptureRow.id)
        .limit(limit)
    )
    captures = list(rows)
    for capture_id, family_id, owner_id, updated_at in captures:
        await enqueue_capture_index(
            db,
            capture_id,
            family_id,
            owner_id,
            updated_at,
            model,
        )
    return len(captures)


async def process_once(database: Database, provider: EmbeddingProvider, model: str) -> bool:
    async with database.sessionmaker.begin() as db:
        now = utcnow()
        job = await queue.claim(db, JOB_TYPE, now, lease_seconds=LEASE_SECONDS)
        if job is None:
            return False
        job_id = job.id
        lease_token = job.lease_token
        if lease_token is None:
            raise RuntimeError("claimed embedding job has no lease token")
        try:
            capture_id = UUID(job.payload["capture_id"])
            family_id = UUID(job.payload["family_id"])
            owner_id = UUID(job.payload["owner_id"])
            source_updated_at = datetime.fromisoformat(job.payload["source_updated_at"])
            job_model = job.payload["model"]
        except (KeyError, TypeError, ValueError):
            await queue.finish(
                db, job_id, lease_token, now, error="embedding_job_invalid", retryable=False
            )
            return True
        if job_model != model or source_updated_at.tzinfo is None:
            await queue.finish(
                db, job_id, lease_token, now, error="embedding_job_stale", retryable=False
            )
            return True
        access = ContentAccess(family_id, owner_id)
        capture = await db.scalar(
            select(CaptureRow).where(
                CaptureRow.id == capture_id,
                CaptureRow.updated_at == source_updated_at,
                access.visible(CaptureRow.family_id, CaptureRow.visibility, CaptureRow.owner_id),
            )
        )
        if capture is None:
            await queue.finish(db, job_id, lease_token, now)
            return True
        text = " ".join(
            part for part in (capture.text, capture.transcript, capture.url) if part
        ).strip()
        if not text:
            await queue.finish(db, job_id, lease_token, now)
            return True

    try:
        vector = list(await provider.embed(text))
        if len(vector) != EMBEDDING_DIMENSIONS or any(
            isinstance(value, bool)
            or not isinstance(value, (int, float))
            or not math.isfinite(value)
            for value in vector
        ):
            raise EmbeddingFailure("embedding_invalid", retryable=False)
    except EmbeddingFailure as exc:
        async with database.sessionmaker.begin() as db:
            await queue.finish(
                db,
                job_id,
                lease_token,
                utcnow(),
                error=exc.code,
                retryable=exc.retryable,
            )
        return True

    async with database.sessionmaker.begin() as db:
        now = utcnow()
        active = await db.scalar(
            select(Job)
            .where(
                Job.id == job_id,
                Job.status == "processing",
                Job.lease_token == lease_token,
                Job.lease_until > now,
            )
            .with_for_update()
        )
        if active is None:
            return True
        current = await db.scalar(
            select(CaptureRow).where(
                CaptureRow.id == capture_id,
                CaptureRow.updated_at == source_updated_at,
                access.visible(CaptureRow.family_id, CaptureRow.visibility, CaptureRow.owner_id),
            )
        )
        if current is not None:
            await db.execute(
                insert(CaptureEmbedding)
                .values(
                    capture_id=capture_id,
                    model=model,
                    dimensions=EMBEDDING_DIMENSIONS,
                    embedding=vector,
                    indexed_at=now,
                )
                .on_conflict_do_update(
                    index_elements=[CaptureEmbedding.capture_id, CaptureEmbedding.model],
                    set_={
                        "dimensions": EMBEDDING_DIMENSIONS,
                        "embedding": vector,
                        "indexed_at": now,
                    },
                )
            )
        await queue.finish(db, job_id, lease_token, now)
    return True
