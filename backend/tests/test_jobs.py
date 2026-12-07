from asyncio import gather, wait_for
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import pytest
from sqlalchemy import select

from app.domains.jobs.models import Job, OutboxEvent
from app.domains.jobs.queue import claim, defer, emit, enqueue, finish, recover
from app.infrastructure.db import Database
from tests.conftest import TEST_DATABASE_URL


@pytest.fixture
async def database() -> AsyncIterator[Database]:
    db = Database(TEST_DATABASE_URL)
    try:
        yield db
    finally:
        await db.dispose()


async def test_claim_prioritizes_ready_jobs_and_skips_locked_row(database: Database) -> None:
    now = datetime.now(UTC)
    async with database.sessionmaker.begin() as db:
        low = await enqueue(db, "claim", {}, "claim:low")
        older = await enqueue(db, "claim", {}, "claim:older")
        newer = await enqueue(db, "claim", {}, "claim:newer")
        future = await enqueue(db, "claim", {}, "claim:future")
        low.available_at = now - timedelta(minutes=2)
        older.priority = newer.priority = 5
        older.available_at = now - timedelta(minutes=1)
        newer.available_at = now
        future.priority = 10
        future.available_at = now + timedelta(seconds=1)

    async with database.sessionmaker.begin() as first, database.sessionmaker.begin() as second:
        one = await claim(first, "claim", now, lease_seconds=10)
        assert one is not None and one.id == older.id
        assert one.attempts == 1
        assert one.lease_until == now + timedelta(seconds=10)
        two = await wait_for(claim(second, "claim", now, lease_seconds=10), timeout=3)
        assert two is not None and two.id == newer.id
        assert two.lease_token is not None and two.lease_token != one.lease_token

    async with database.sessionmaker.begin() as db:
        last = await claim(db, "claim", now, lease_seconds=10)
        assert last is not None and last.id == low.id
        assert await claim(db, "claim", now, lease_seconds=10) is None
        assert (
            await claim(db, "different-type", now + timedelta(seconds=1), lease_seconds=10) is None
        )
        ready = await claim(db, "claim", now + timedelta(seconds=1), lease_seconds=10)
        assert ready is not None and ready.id == future.id
        await db.rollback()

    async with database.sessionmaker.begin() as db:
        for job in (one, two):
            assert job.lease_token is not None
            assert await finish(db, job.id, job.lease_token, now) is not None


async def test_recover_skips_locked_expirations_and_fences_old_lease(database: Database) -> None:
    async with database.sessionmaker.begin() as db:
        first_job = await enqueue(db, "recover", {}, "recover:first")
        last_attempt = await enqueue(db, "recover", {}, "recover:last", max_attempts=1)
        now = max(first_job.available_at, last_attempt.available_at)
        first_job.priority = 5
        first = await claim(db, "recover", now, lease_seconds=1)
        second = await claim(db, "recover", now, lease_seconds=2)
        assert first is not None and first.id == first_job.id
        assert second is not None and second.id == last_attempt.id
        old_token = first.lease_token
        assert old_token is not None

    expired = now + timedelta(seconds=2)
    async with database.sessionmaker.begin() as db:
        assert await finish(db, first.id, old_token, now + timedelta(seconds=1)) is None

    async with database.sessionmaker.begin() as a, database.sessionmaker.begin() as b:
        recovered = await recover(a, expired, limit=1)
        assert len(recovered) == 1
        requeued = recovered[0]
        assert requeued.id == first.id and requeued.status == "pending"
        assert requeued.lease_token is None and requeued.lease_until is None
        assert requeued.available_at > expired
        dead = await wait_for(recover(b, expired, limit=1), timeout=3)
        assert len(dead) == 1
        assert dead[0].id == second.id and dead[0].status == "failed"

    async with database.sessionmaker.begin() as db:
        assert await claim(db, "recover", expired, lease_seconds=10) is None
        reclaimed = await claim(db, "recover", requeued.available_at, lease_seconds=10)
        assert reclaimed is not None and reclaimed.id == first.id
        assert reclaimed.attempts == 2
        new_token = reclaimed.lease_token
        assert new_token is not None and new_token != old_token
        assert await finish(db, first.id, old_token, requeued.available_at) is None
        completed = await finish(db, first.id, new_token, requeued.available_at)
        assert completed is not None and completed.status == "completed"
        assert completed.completed_at == requeued.available_at
        assert completed.lease_token is None and completed.lease_until is None


async def test_finish_retries_with_backoff_and_stops_on_terminal_errors(database: Database) -> None:
    async with database.sessionmaker.begin() as db:
        job = await enqueue(db, "retry", {}, "retry:transient")
        now = job.available_at
        delays = []
        for _ in range(2):
            active = await claim(db, "retry", now, lease_seconds=10)
            assert active is not None and active.lease_token is not None
            result = await finish(db, active.id, active.lease_token, now, error="timeout")
            assert result is not None and result.status == "pending"
            assert result.last_error == "timeout"
            assert result.completed_at is None
            delays.append(result.available_at - now)
            assert await claim(db, "retry", now, lease_seconds=10) is None
            now = result.available_at
        assert delays[1] == 2 * delays[0] > timedelta(0)
        active = await claim(db, "retry", now, lease_seconds=10)
        assert active is not None and active.lease_token is not None
        failed = await finish(db, active.id, active.lease_token, now, error="timeout")
        assert failed is not None and failed.status == "failed" and failed.attempts == 3
        assert await claim(db, "retry", now + timedelta(days=1), lease_seconds=10) is None

        permanent = await enqueue(db, "retry", {}, "retry:permanent")
        active = await claim(db, "retry", now, lease_seconds=10)
        assert active is not None and active.id == permanent.id and active.lease_token is not None
        failed = await finish(
            db, active.id, active.lease_token, now, error="invalid", retryable=False
        )
        assert failed is not None and failed.status == "failed" and failed.attempts == 1


async def test_enqueue_and_outbox_are_idempotent_and_transactional(database: Database) -> None:
    key = str(uuid4())
    async with database.sessionmaker() as writer:
        first = await enqueue(writer, "sample", {"value": 1}, key)
        await emit(writer, "sample.created", {"value": 1}, key)
        async with database.sessionmaker() as reader:
            assert await reader.get(Job, first.id) is None
            assert (
                await reader.scalar(select(OutboxEvent).where(OutboxEvent.dedupe_key == key))
                is None
            )
        await writer.rollback()

    async with database.sessionmaker.begin() as db:
        assert await db.scalar(select(Job).where(Job.dedupe_key == key)) is None
        assert await db.scalar(select(OutboxEvent).where(OutboxEvent.dedupe_key == key)) is None
        saved = await enqueue(db, "sample", {"value": 2}, key)
        await emit(db, "sample.created", {"value": 2}, key)

    async with database.sessionmaker.begin() as db:
        duplicate = await enqueue(db, "sample", {"value": 3}, key)
        assert duplicate.id == saved.id and duplicate.payload == {"value": 2}
        await emit(db, "sample.created", {"value": 3}, key)
        event = (await db.scalars(select(OutboxEvent).where(OutboxEvent.dedupe_key == key))).one()
        assert event.event_type == "sample.created" and event.payload == {"value": 2}
        assert event.published_at is None and event.created_at is not None


async def test_enqueue_uses_a_future_available_at_without_early_claim(database: Database) -> None:
    now = datetime.now(UTC)
    available_at = now + timedelta(minutes=5)
    async with database.sessionmaker.begin() as db:
        job = await enqueue(db, "scheduled", {}, str(uuid4()), available_at=available_at)
        assert job.available_at == available_at
        assert await claim(db, "scheduled", now, lease_seconds=30) is None
        claimed = await claim(db, "scheduled", available_at, lease_seconds=30)
        assert claimed is not None and claimed.id == job.id


async def test_defer_releases_a_lease_until_a_specific_time(database: Database) -> None:
    now = datetime.now(UTC)
    available_at = now + timedelta(hours=8)
    async with database.sessionmaker.begin() as db:
        job = await enqueue(db, "defer-until", {}, str(uuid4()), available_at=now)
        claimed = await claim(db, "defer-until", now, lease_seconds=30)
        assert claimed is not None and claimed.lease_token is not None
        deferred = await defer(db, job.id, claimed.lease_token, now, available_at=available_at)
        assert deferred is not None
        assert deferred.status == "pending"
        assert deferred.attempts == 0
        assert deferred.available_at == available_at


async def test_concurrent_enqueue_and_emit_keep_one_winner(database: Database) -> None:
    key = str(uuid4())

    async def write(value: int) -> UUID:
        async with database.sessionmaker.begin() as db:
            job = await enqueue(db, "race", {"value": value}, key)
            await emit(db, "race.created", {"value": value}, key)
            return job.id

    first_id, second_id = await wait_for(gather(write(1), write(2)), timeout=3)
    assert first_id == second_id
    async with database.sessionmaker() as db:
        job = await db.get(Job, first_id)
        event = (await db.scalars(select(OutboxEvent).where(OutboxEvent.dedupe_key == key))).one()
        assert job is not None and job.payload["value"] in (1, 2)
        assert event.payload == job.payload
