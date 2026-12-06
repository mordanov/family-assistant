import asyncio
import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import load_only

from app.api.v1.schemas.assistant import CaptureOriginal
from app.core.clock import utcnow
from app.domains.capture import service
from app.domains.capture.models import CaptureRow, Interpretation, ProcessingRun
from app.domains.identity.content_access import ContentAccess
from app.domains.jobs import queue
from app.domains.jobs.models import Job
from app.infrastructure.db import Database

logger = logging.getLogger("miveralta.capture.processing")


@dataclass(frozen=True, slots=True)
class CaptureWork:
    capture_id: UUID
    version: str
    original: CaptureOriginal


@dataclass(frozen=True, slots=True)
class ProcessingResult:
    status: Literal["processed", "needs_review"]
    interpretation: dict[str, Any]


Processor = Callable[[CaptureWork], Awaitable[ProcessingResult]]


async def intake(_: CaptureWork) -> ProcessingResult:
    return ProcessingResult("needs_review", {"disposition": "awaiting_interpretation"})


def _job_scope(job: Job) -> tuple[UUID, ContentAccess]:
    return (
        UUID(job.payload["run_id"]),
        ContentAccess(UUID(job.payload["family_id"]), UUID(job.payload["member_id"])),
    )


async def _begin(db: AsyncSession, job: Job, token: UUID) -> CaptureWork | None:
    lease = await db.scalar(
        select(Job.id)
        .where(Job.id == job.id, Job.lease_token == token, Job.lease_until > utcnow())
        .with_for_update(of=Job)
    )
    if lease is None:
        return None
    run_id, access = _job_scope(job)
    result = await db.execute(
        select(ProcessingRun, CaptureRow)
        .join(CaptureRow, CaptureRow.id == ProcessingRun.capture_id)
        .where(
            ProcessingRun.id == run_id,
            access.owned(CaptureRow.family_id, CaptureRow.visibility, CaptureRow.owner_id),
        )
        .with_for_update(of=(CaptureRow, ProcessingRun))
    )
    pair = result.one_or_none()
    if pair is None:
        return None
    run, capture = pair
    run.status = capture.status = "processing"
    capture.updated_at = utcnow()
    snapshot = await service.view(db, access, capture)
    return CaptureWork(capture.id, run.version, snapshot.original)


async def _project(
    db: AsyncSession,
    job: Job,
    now: datetime,
    result: ProcessingResult | None = None,
) -> None:
    if job.job_type != service.JOB_TYPE:
        return
    run_id, access = _job_scope(job)
    rows = await db.execute(
        select(ProcessingRun, CaptureRow)
        .join(CaptureRow, CaptureRow.id == ProcessingRun.capture_id)
        .options(load_only(CaptureRow.id, CaptureRow.family_id, CaptureRow.owner_id))
        .where(
            ProcessingRun.id == run_id,
            CaptureRow.family_id == access.family_id,
            CaptureRow.owner_id == access.member_id,
        )
        .with_for_update(of=(CaptureRow, ProcessingRun))
    )
    pair = rows.one_or_none()
    if pair is None:
        return
    run, capture = pair
    if job.status == "pending":
        run.status = capture.status = "received"
    elif job.status == "failed":
        run.status = capture.status = "failed"
        capture.failure_code = job.last_error or "processing_failed"
        capture.failure_retryable = capture.failure_code != "capture_unavailable"
    elif job.status == "completed" and result is not None:
        run.status = capture.status = result.status
        db.add(Interpretation(run_id=run.id, result=result.interpretation))
    else:
        return
    capture.updated_at = now
    if job.status != "pending":
        run.completed_at = now
        await queue.emit(
            db,
            "capture.processing_finished",
            {"capture_id": str(capture.id), "run_id": str(run.id), "status": run.status},
            f"capture.processing_finished:{run.id}",
        )


async def process_once(
    database: Database,
    processor: Processor = intake,
    *,
    timeout_seconds: float = 20,
    lease_seconds: int = 45,
) -> bool:
    if not 0 < timeout_seconds < lease_seconds:
        raise ValueError("processing timeout must be positive and shorter than the lease")
    async with database.sessionmaker() as db:
        job = await queue.claim(db, service.JOB_TYPE, utcnow(), lease_seconds=lease_seconds)
        await db.commit()
    if job is None:
        return False
    token = job.lease_token
    expires_at = job.lease_until
    assert token is not None and expires_at is not None
    async with database.sessionmaker() as db:
        work = await _begin(db, job, token)
        await db.commit()

    if (expires_at - utcnow()).total_seconds() <= timeout_seconds:
        return True

    result = None
    error = None
    if work is None:
        error = "capture_unavailable"
    else:
        try:
            async with asyncio.timeout(timeout_seconds):
                result = await processor(work)
        except TimeoutError:
            error = "processing_timeout"
        except Exception:
            # Provider exceptions may contain input or credentials.
            error = "processing_error"

    async with database.sessionmaker() as db:
        if result is not None and work is not None:
            _, access = _job_scope(job)
            allowed = await db.scalar(
                select(CaptureRow.id).where(
                    CaptureRow.id == work.capture_id,
                    access.owned(CaptureRow.family_id, CaptureRow.visibility, CaptureRow.owner_id),
                )
            )
            if allowed is None:
                result, error = None, "capture_unavailable"
        now = utcnow()
        finished = await queue.finish(
            db, job.id, token, now, error=error, retryable=error != "capture_unavailable"
        )
        if finished is not None:
            await _project(db, finished, now, result)
            next_status = finished.status
        else:
            next_status = "lease_lost"
        await db.commit()
    logger.info(
        "capture job attempt finished",
        extra={"fields": {"job_id": str(job.id), "status": next_status, "code": error}},
    )
    return True


async def schedule_once(database: Database, *, now: datetime | None = None) -> int:
    now = now or utcnow()
    async with database.sessionmaker() as db:
        jobs = await queue.recover(db, now)
        for job in jobs:
            await _project(db, job, now)
        await db.commit()
    if jobs:
        logger.info("expired jobs recovered", extra={"fields": {"count": len(jobs)}})
    return len(jobs)
