import asyncio
import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import datetime
from re import search
from typing import Any, Literal, Protocol
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import load_only

from app.api.v1.schemas.assistant import CaptureOriginal
from app.core.clock import utcnow
from app.domains.capture import actions, conversation, service
from app.domains.capture.assistant_types import (
    AssistantReply,
    ProposedIntent,
    ProviderFailure,
    RecentMessage,
)
from app.domains.capture.models import (
    CaptureRow,
    ConversationMessage,
    Interpretation,
    ProcessingRun,
)
from app.domains.identity.content_access import ContentAccess
from app.domains.identity.models import Family
from app.domains.jobs import queue
from app.domains.jobs.models import Job
from app.domains.knowledge.relationships import expire_superseded, persist_extraction
from app.domains.temporal import Resolution
from app.infrastructure.db import Database

logger = logging.getLogger("miveralta.capture.processing")


@dataclass(frozen=True, slots=True)
class CaptureWork:
    capture_id: UUID
    version: str
    original: CaptureOriginal
    recent: tuple[RecentMessage, ...] = ()
    reply_to: str | None = None
    timezone: str = "Europe/Madrid"
    received_at: datetime | None = None


@dataclass(frozen=True, slots=True)
class ProcessingResult:
    status: Literal["processed", "needs_review"]
    interpretation: dict[str, Any]
    transcript: str | None = None
    reply: AssistantReply | None = None
    share_request: actions.ShareRequest | None = None
    proposed_intents: tuple[ProposedIntent, ...] = ()
    temporal_resolutions: tuple[Resolution | None, ...] = ()
    private_task: tuple[str, Literal["en", "ru"]] | None = None


class ProcessorProtocol(Protocol):
    def __call__(self, work: CaptureWork) -> Awaitable[ProcessingResult]: ...


Processor = Callable[[CaptureWork], Awaitable[ProcessingResult]] | ProcessorProtocol


async def intake(_: CaptureWork) -> ProcessingResult:
    return ProcessingResult("needs_review", {"disposition": "awaiting_interpretation"})


def _fallback_text(capture: CaptureRow, disposition: str) -> str:
    russian = bool(search(r"[А-Яа-яЁё]", capture.text or capture.transcript or ""))
    if disposition == "awaiting_interpretation":
        return (
            "Сообщение сохранено. Автоматическая обработка отключена; действия не выполнены."
            if russian
            else "Message saved. Automatic processing is off; no action was taken."
        )
    if disposition == "attachment_without_supported_text":
        return (
            "Вложение сохранено, но я не смог прочитать его содержимое. Опишите его текстом."
            if russian
            else "Attachment saved, but I couldn't read its contents. Describe it in a message."
        )
    if disposition == "superseded":
        return (
            "Это сообщение заменено более новым; отдельно я его не обрабатывал."
            if russian
            else "A newer message replaced this one; it wasn't processed separately."
        )
    if disposition == "failed":
        if capture.failure_retryable:
            return (
                "Не удалось обработать сообщение. Оно сохранено; "
                "повторите попытку в истории записей."
                if russian
                else "I couldn't process this message. The original is saved; "
                "you can retry in Capture History."
            )
        return (
            "Не удалось обработать сообщение. Оно сохранено."
            if russian
            else "I couldn't process this message. The original is saved."
        )
    return (
        "Сообщение сохранено. Не удалось подготовить ответ о результате."
        if russian
        else "Message saved. I couldn't prepare a reply with the result."
    )


class _Deferred:
    pass


@dataclass(frozen=True, slots=True)
class _Superseded:
    capture_id: UUID


def _superseded_result() -> ProcessingResult:
    return ProcessingResult("needs_review", {"disposition": "superseded"})


def _job_scope(job: Job) -> tuple[UUID, ContentAccess]:
    return (
        UUID(job.payload["run_id"]),
        ContentAccess(UUID(job.payload["family_id"]), UUID(job.payload["member_id"])),
    )


async def _begin(
    db: AsyncSession,
    job: Job,
    token: UUID,
) -> CaptureWork | _Deferred | _Superseded | None:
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
    if await conversation.is_superseded(db, capture):
        return _Superseded(capture.id)
    seq = await db.scalar(
        select(ConversationMessage.seq).where(
            ConversationMessage.capture_id == capture.id,
            ConversationMessage.role == "user",
        )
    )
    if seq is not None:
        earlier = await db.scalar(
            select(ConversationMessage.id)
            .join(CaptureRow, CaptureRow.id == ConversationMessage.capture_id)
            .where(
                ConversationMessage.conversation_id == capture.conversation_id,
                ConversationMessage.role == "user",
                ConversationMessage.seq < seq,
                CaptureRow.status.in_(("received", "processing")),
            )
            .limit(1)
        )
        if earlier is not None:
            await queue.defer(db, job.id, token, utcnow())
            return _Deferred()
    run.status = capture.status = "processing"
    capture.updated_at = utcnow()
    snapshot = await service.view(db, access, capture)
    recent, reply_to = await conversation.context(db, access, capture, seq)
    timezone = await db.scalar(select(Family.timezone).where(Family.id == access.family_id))
    return CaptureWork(
        capture.id,
        run.version,
        snapshot.original,
        recent,
        reply_to,
        timezone or "Europe/Madrid",
        capture.created_at,
    )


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
        .options(
            load_only(
                CaptureRow.id,
                CaptureRow.family_id,
                CaptureRow.owner_id,
                CaptureRow.conversation_id,
                CaptureRow.text,
                CaptureRow.transcript,
            )
        )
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
        await conversation.append(db, capture, "assistant", _fallback_text(capture, "failed"))
    elif job.status == "completed" and result is not None:
        reply = result.reply
        if reply is not None:
            await conversation.lock_thread(db, capture.conversation_id)
            if await conversation.is_superseded(db, capture):
                result, reply = _superseded_result(), None
            else:
                await conversation.cancel_superseded_prompts(db, capture, reply.supersedes_seq)
                if reply.supersedes_seq is not None:
                    await expire_superseded(db, capture, reply.supersedes_seq, now)
        run.status = capture.status = result.status
        await persist_extraction(db, capture, result.interpretation)
        if result.transcript is not None:
            capture.transcript = result.transcript
        if reply is not None:
            message = await conversation.append(
                db, capture, "assistant", reply.text, supersedes_seq=reply.supersedes_seq
            )
            if reply.asks:
                await conversation.add_prompt(db, message, reply.text, list(reply.options))
            elif result.private_task is not None:
                title, locale = result.private_task
                action = actions.PrivateTaskConfirmation(
                    family=access.family_id,
                    owner=access.member_id,
                    source_capture_id=capture.id,
                    title=title,
                    locale=locale,
                )
                message.text = action.summary
                await actions.stage_assignment(
                    db, access, message, action, now, now + conversation.INTERACTION_TTL
                )
            elif result.proposed_intents:
                execution = await actions.execute_domain_intents(
                    db,
                    access,
                    message,
                    capture,
                    result.proposed_intents,
                    result.temporal_resolutions,
                    now,
                    now + conversation.INTERACTION_TTL,
                    run.id,
                )
                if execution is not None:
                    action_reply, _, action_outcomes = execution
                    if action_outcomes:
                        result.interpretation["domain_action_outcomes"] = action_outcomes
                    message.text = action_reply.text
                    if action_reply.asks:
                        await conversation.add_prompt(
                            db, message, action_reply.text, list(action_reply.options)
                        )
                elif result.share_request is not None:
                    await actions.stage(
                        db,
                        access,
                        message,
                        result.share_request,
                        now,
                        now + conversation.INTERACTION_TTL,
                    )
            elif result.share_request is not None:
                await actions.stage(
                    db,
                    access,
                    message,
                    result.share_request,
                    now,
                    now + conversation.INTERACTION_TTL,
                )
        else:
            disposition = result.interpretation.get("disposition", "")
            await conversation.append(
                db, capture, "assistant", _fallback_text(capture, disposition)
            )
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

    if isinstance(work, _Deferred):
        return True
    now = utcnow()
    if (expires_at - now).total_seconds() <= timeout_seconds:
        async with database.sessionmaker() as db:
            deferred = await queue.defer(db, job.id, token, now)
            if deferred is not None:
                await _project(db, deferred, now)
            await db.commit()
        return True

    result = None
    error = None
    retry_now = True
    if work is None:
        error = "capture_unavailable"
    elif isinstance(work, _Superseded):
        result = _superseded_result()
    else:
        try:
            async with asyncio.timeout(timeout_seconds):
                result = await processor(work)
        except TimeoutError:
            error = "processing_timeout"
        except ProviderFailure as exc:
            error, retry_now = exc.code, exc.retry_now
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
            db,
            job.id,
            token,
            now,
            error=error,
            retryable=retry_now and error != "capture_unavailable",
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
