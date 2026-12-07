"""PostgreSQL queue and outbox operations; callers own all transactions."""

from datetime import datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.clock import utcnow
from app.domains.jobs.models import Job, OutboxEvent


async def enqueue(
    db: AsyncSession,
    job_type: str,
    payload: dict[str, Any],
    dedupe_key: str,
    *,
    max_attempts: int = 3,
    available_at: datetime | None = None,
) -> Job:
    """Insert a job, or return the original job for this dedupe key."""
    ready_at = available_at or utcnow()
    if ready_at.tzinfo is None or ready_at.utcoffset() is None:
        raise ValueError("available_at must be timezone-aware")
    inserted = (
        await db.scalars(
            insert(Job)
            .values(
                job_type=job_type,
                payload=payload,
                dedupe_key=dedupe_key,
                max_attempts=max_attempts,
                available_at=ready_at,
            )
            .on_conflict_do_nothing(index_elements=[Job.dedupe_key])
            .returning(Job)
        )
    ).one_or_none()
    if inserted is not None:
        return inserted
    # A new statement sees the winner of a concurrent insert at READ COMMITTED.
    return (
        await db.scalars(
            select(Job)
            .where(Job.dedupe_key == dedupe_key)
            .execution_options(populate_existing=True)
        )
    ).one()


async def claim(
    db: AsyncSession, job_type: str, now: datetime, *, lease_seconds: int
) -> Job | None:
    """Take one ready job; commit the lease before starting external work."""
    if lease_seconds <= 0:
        raise ValueError("lease_seconds must be positive")
    job = await db.scalar(
        select(Job)
        .where(
            Job.job_type == job_type,
            Job.status == "pending",
            Job.available_at <= now,
            Job.attempts < Job.max_attempts,
        )
        .order_by(Job.priority.desc(), Job.available_at, Job.created_at, Job.id)
        .limit(1)
        .with_for_update(skip_locked=True)
        .execution_options(populate_existing=True)
    )
    if job is None:
        return None
    job.status = "processing"
    job.attempts += 1
    job.lease_until = now + timedelta(seconds=lease_seconds)
    job.lease_token = uuid4()
    await db.flush()
    return job


def _settle(job: Job, now: datetime, error: str | None, *, retryable: bool) -> None:
    job.lease_until = None
    job.lease_token = None
    job.last_error = error
    if error is not None and retryable and job.attempts < job.max_attempts:
        job.status = "pending"
        job.available_at = now + timedelta(seconds=min(300, 2 ** min(job.attempts - 1, 9)))
    else:
        job.status = "completed" if error is None else "failed"
        job.completed_at = now


async def finish(
    db: AsyncSession,
    job_id: UUID,
    lease_token: UUID,
    now: datetime,
    *,
    error: str | None = None,
    retryable: bool = True,
) -> Job | None:
    """Settle a current lease. Error must be a safe diagnostic code, not raw detail."""
    job = await db.scalar(
        select(Job)
        .where(
            Job.id == job_id,
            Job.status == "processing",
            Job.lease_token == lease_token,
            Job.lease_until > now,
        )
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if job is None:
        return None
    _settle(job, now, error, retryable=retryable)
    await db.flush()
    return job


async def defer(
    db: AsyncSession,
    job_id: UUID,
    token: UUID,
    now: datetime,
    *,
    available_at: datetime | None = None,
) -> Job | None:
    """Release a still-owned lease without spending an attempt when processing cannot start."""
    ready_at = available_at or now + timedelta(seconds=1)
    if ready_at.tzinfo is None or ready_at.utcoffset() is None or ready_at <= now:
        raise ValueError("deferred availability must be a future timezone-aware instant")
    return await db.scalar(
        update(Job)
        .where(Job.id == job_id, Job.lease_token == token, Job.lease_until > now)
        .values(
            status="pending",
            lease_token=None,
            lease_until=None,
            available_at=ready_at,
            attempts=Job.attempts - 1,
        )
        .returning(Job)
    )


async def recover(db: AsyncSession, now: datetime, *, limit: int = 100) -> list[Job]:
    """Settle at most limit expired leases without waiting on other workers."""
    jobs = list(
        await db.scalars(
            select(Job)
            .where(Job.status == "processing", Job.lease_until <= now)
            .order_by(Job.lease_until, Job.id)
            .limit(limit)
            .with_for_update(skip_locked=True)
            .execution_options(populate_existing=True)
        )
    )
    for job in jobs:
        _settle(job, now, "lease_expired", retryable=True)
    await db.flush()
    return jobs


async def emit(db: AsyncSession, event_type: str, payload: dict[str, Any], dedupe_key: str) -> None:
    """Insert one durable outbox event per dedupe key in the caller's transaction."""
    await db.execute(
        insert(OutboxEvent)
        .values(event_type=event_type, payload=payload, dedupe_key=dedupe_key)
        .on_conflict_do_nothing(index_elements=[OutboxEvent.dedupe_key])
    )
