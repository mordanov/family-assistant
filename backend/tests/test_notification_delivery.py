import asyncio
import json
from datetime import UTC, datetime, time, timedelta
from typing import Any
from uuid import UUID, uuid4

import httpx
import pytest

from app.core.clock import utcnow
from app.domains.identity.models import Device, Family, User
from app.domains.jobs import queue
from app.domains.jobs.models import Job
from app.domains.notifications import delivery as delivery_worker
from app.domains.notifications.delivery import (
    FcmPushSender,
    PushInvalidToken,
    PushResult,
    PushRetryableError,
    defer_for_quiet_hours,
    process_delivery_once,
)
from app.domains.notifications.models import (
    NotificationDeliveryRow,
    NotificationPreferenceRow,
    PushRegistrationRow,
    ReminderRow,
)
from tests.test_identity import Env
from tests.test_identity import env as env


class FakeSender:
    def __init__(self, outcomes: list[PushResult | Exception]) -> None:
        self.outcomes = outcomes
        self.calls: list[tuple[str, UUID, str]] = []

    async def send(self, token: str, notification_id: UUID, title: str) -> PushResult:
        self.calls.append((token, notification_id, title))
        outcome = self.outcomes.pop(0)
        if isinstance(outcome, Exception):
            raise outcome
        return outcome


async def _queued_delivery(
    env: Env, *, available_at: datetime | None = None
) -> tuple[UUID, UUID, UUID]:
    async with env.app.state.db.sessionmaker.begin() as db:
        family = Family(name="Push worker", timezone="Europe/Madrid")
        db.add(family)
        await db.flush()
        member = User(family_id=family.id, display_name="Push owner", role="member")
        db.add(member)
        await db.flush()
        device = Device(
            user_id=member.id,
            name="Push phone",
            platform="android",
            app_version="1",
        )
        db.add(device)
        await db.flush()
        db.add(
            NotificationPreferenceRow(
                family_id=family.id,
                member_id=member.id,
                push_enabled=True,
                timezone="Europe/Madrid",
            )
        )
        registration = PushRegistrationRow(
            family_id=family.id,
            member_id=member.id,
            device_id=device.id,
            token="fixture-fcm-token",
            permission="granted",
        )
        db.add(registration)
        reminder = ReminderRow(
            family_id=family.id,
            owner_id=member.id,
            title="Never sent in push content",
            due_at=utcnow() + timedelta(days=1),
            timezone="Europe/Madrid",
            recipient_type="member",
            recipient_member_id=member.id,
            status="scheduled",
        )
        db.add(reminder)
        await db.flush()
        delivery = NotificationDeliveryRow(
            reminder_id=reminder.id,
            recipient_member_id=member.id,
            occurrence_at=reminder.due_at,
            status="pending",
        )
        db.add(delivery)
        await db.flush()
        job = await queue.enqueue(
            db,
            "reminder.deliver",
            {"delivery_id": str(delivery.id)},
            f"reminder-delivery:{delivery.id}",
            available_at=available_at,
        )
        return job.id, delivery.id, registration.id


async def test_delivery_retry_reuses_stable_notification_id(env: Env) -> None:
    job_id, delivery_id, _ = await _queued_delivery(env)
    sender = FakeSender(
        [
            PushRetryableError("provider_timeout"),
            PushResult(provider_message_id="projects/test/messages/42"),
        ]
    )
    now = utcnow()

    assert await process_delivery_once(env.app.state.db, sender, now=now)
    async with env.app.state.db.sessionmaker() as db:
        delivery = await db.get(NotificationDeliveryRow, delivery_id)
        job = await db.get(Job, job_id)
        assert delivery is not None and delivery.status == "retrying"
        assert delivery.failure_code == "provider_timeout"
        assert job is not None and job.status == "pending"
        retry_at = job.available_at

    assert await process_delivery_once(env.app.state.db, sender, now=retry_at)
    async with env.app.state.db.sessionmaker() as db:
        delivery = await db.get(NotificationDeliveryRow, delivery_id)
        job = await db.get(Job, job_id)
        assert delivery is not None and delivery.status == "sent"
        assert delivery.provider_message_id == "projects/test/messages/42"
        assert job is not None and job.status == "completed"
    assert sender.calls[0][1] == sender.calls[1][1]
    assert sender.calls[0][2] == sender.calls[1][2] == "Reminder"


async def test_delivery_fans_out_to_slow_devices_within_one_lease(env: Env) -> None:
    job_id, delivery_id, registration_id = await _queued_delivery(env)
    async with env.app.state.db.sessionmaker.begin() as db:
        registration = await db.get(PushRegistrationRow, registration_id)
        assert registration is not None
        member = await db.get(User, registration.member_id)
        assert member is not None
        family = await db.get(Family, registration.family_id)
        assert family is not None
        for token in ("second-fcm-token", "third-fcm-token"):
            device = Device(
                user_id=member.id,
                name=token,
                platform="android",
                app_version="1",
            )
            db.add(device)
            await db.flush()
            db.add(
                PushRegistrationRow(
                    family_id=family.id,
                    member_id=member.id,
                    device_id=device.id,
                    token=token,
                    permission="granted",
                )
            )

    class BarrierSender:
        def __init__(self) -> None:
            self.started = 0
            self.all_started = asyncio.Event()

        async def send(self, token: str, notification_id: UUID, title: str) -> PushResult:
            self.started += 1
            if self.started == 3:
                self.all_started.set()
            await self.all_started.wait()
            return PushResult(provider_message_id=token)

    sender = BarrierSender()
    assert await process_delivery_once(
        env.app.state.db, sender, now=utcnow(), timeout_seconds=2, lease_seconds=3
    )

    async with env.app.state.db.sessionmaker() as db:
        delivery = await db.get(NotificationDeliveryRow, delivery_id)
        job = await db.get(Job, job_id)
        assert delivery is not None and delivery.status == "sent"
        assert job is not None and job.status == "completed"
    assert sender.started == 3


async def test_lost_delivery_lease_does_not_persist_stale_send_result(env: Env) -> None:
    job_id, delivery_id, _ = await _queued_delivery(env)
    started = asyncio.Event()
    release = asyncio.Event()

    class WaitingSender:
        async def send(self, token: str, notification_id: UUID, title: str) -> PushResult:
            started.set()
            await release.wait()
            return PushResult(provider_message_id="stale-provider-result")

    processing = asyncio.create_task(
        process_delivery_once(
            env.app.state.db,
            WaitingSender(),
            now=utcnow(),
            timeout_seconds=2,
            lease_seconds=10,
        )
    )
    await started.wait()
    async with env.app.state.db.sessionmaker.begin() as db:
        job = await db.get(Job, job_id)
        assert job is not None
        job.lease_token = uuid4()
        job.lease_until = utcnow() + timedelta(seconds=10)
    release.set()
    assert await processing

    async with env.app.state.db.sessionmaker() as db:
        delivery = await db.get(NotificationDeliveryRow, delivery_id)
        job = await db.get(Job, job_id)
        assert delivery is not None and delivery.status == "pending"
        assert delivery.sent_at is None
        assert delivery.provider_message_id is None
        assert job is not None and job.status == "processing"


async def test_delivery_retry_exhaustion_persists_a_terminal_failure(env: Env) -> None:
    job_id, delivery_id, _ = await _queued_delivery(env)
    sender = FakeSender([PushRetryableError("provider_timeout") for _ in range(3)])
    attempt_at = utcnow()

    for attempt in range(3):
        assert await process_delivery_once(env.app.state.db, sender, now=attempt_at)
        async with env.app.state.db.sessionmaker() as db:
            delivery = await db.get(NotificationDeliveryRow, delivery_id)
            job = await db.get(Job, job_id)
            assert delivery is not None and job is not None
            if attempt < 2:
                assert delivery.status == "retrying"
                assert job.status == "pending"
                attempt_at = job.available_at
            else:
                assert delivery.status == "failed"
                assert delivery.failure_code == "provider_timeout"
                assert job.status == "failed"


async def test_invalid_fcm_token_is_disabled_without_retry(env: Env) -> None:
    job_id, delivery_id, registration_id = await _queued_delivery(env)
    sender = FakeSender([PushInvalidToken()])

    assert await process_delivery_once(env.app.state.db, sender, now=utcnow())
    async with env.app.state.db.sessionmaker() as db:
        delivery = await db.get(NotificationDeliveryRow, delivery_id)
        registration = await db.get(PushRegistrationRow, registration_id)
        job = await db.get(Job, job_id)
        assert delivery is not None and delivery.status == "failed"
        assert delivery.failure_code == "invalid_token"
        assert registration is not None and registration.status == "disabled"
        assert registration.token is None
        assert job is not None and job.status == "failed"


async def test_missing_fcm_configuration_is_an_explicit_failure(env: Env) -> None:
    job_id, delivery_id, _ = await _queued_delivery(env)

    assert await process_delivery_once(env.app.state.db, None, now=utcnow())
    async with env.app.state.db.sessionmaker() as db:
        delivery = await db.get(NotificationDeliveryRow, delivery_id)
        job = await db.get(Job, job_id)
        assert delivery is not None and delivery.status == "failed"
        assert delivery.failure_code == "fcm_not_configured"
        assert job is not None and job.status == "failed"


async def test_worker_defers_a_retry_that_falls_inside_quiet_hours(
    env: Env, monkeypatch: pytest.MonkeyPatch
) -> None:
    now = datetime(2026, 12, 8, 22, 30, tzinfo=UTC)
    monkeypatch.setattr(delivery_worker, "utcnow", lambda: now)
    job_id, delivery_id, _ = await _queued_delivery(env, available_at=now)
    async with env.app.state.db.sessionmaker.begin() as db:
        delivery = await db.get(NotificationDeliveryRow, delivery_id)
        assert delivery is not None
        preference = await db.get(NotificationPreferenceRow, delivery.recipient_member_id)
        assert preference is not None
        preference.quiet_start = time(22, 0)
        preference.quiet_end = time(7, 0)
    sender = FakeSender([PushResult(provider_message_id="not-sent-during-quiet-hours")])

    assert await process_delivery_once(env.app.state.db, sender, now=now)
    async with env.app.state.db.sessionmaker() as db:
        delivery = await db.get(NotificationDeliveryRow, delivery_id)
        job = await db.get(Job, job_id)
        assert delivery is not None and delivery.status == "pending"
        assert job is not None and job.status == "pending"
        assert job.attempts == 0
        assert job.available_at == datetime(2026, 12, 9, 6, 0, tzinfo=UTC)
    assert sender.calls == []


async def test_fcm_payload_contains_only_generic_reminder_text() -> None:
    requests: list[httpx.Request] = []

    def respond(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(200, json={"name": "projects/test/messages/7"})

    notification_id = UUID("018f3f53-c8f4-7a41-a24c-fde4c8dd10f7")
    async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
        sender = FcmPushSender(client, "test-project", "fake-access-token")
        result = await sender.send("fake-token", notification_id, "A private reminder title")

    assert result.provider_message_id == "projects/test/messages/7"
    assert requests[0].headers["Authorization"] == "Bearer fake-access-token"
    body = requests[0].content.decode()
    payload: dict[str, Any] = json.loads(body)
    assert "A private reminder title" not in body
    assert "notification" not in payload["message"]
    assert payload["message"]["data"]["notification_id"] == str(notification_id)
    assert payload["message"]["data"]["deep_link"] == f"miveralta://notification/{notification_id}"
    assert payload["message"]["android"]["priority"] == "HIGH"


def test_quiet_hours_defer_queue_availability_without_changing_due_instant() -> None:
    due_at = datetime(2026, 12, 8, 22, 30, tzinfo=UTC)
    available_at = defer_for_quiet_hours(due_at, "Europe/Madrid", time(22, 0), time(7, 0))

    assert due_at == datetime(2026, 12, 8, 22, 30, tzinfo=UTC)
    assert available_at == datetime(2026, 12, 9, 6, 0, tzinfo=UTC)


def test_quiet_hours_overlap_ends_at_the_latest_repeated_local_time() -> None:
    due_at = datetime(2026, 10, 25, 1, 15, tzinfo=UTC)

    available_at = defer_for_quiet_hours(due_at, "Europe/Madrid", time(22, 0), time(2, 30))

    assert available_at == datetime(2026, 10, 25, 1, 30, tzinfo=UTC)
