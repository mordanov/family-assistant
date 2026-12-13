import asyncio
from datetime import timedelta
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.clock import utcnow
from app.core.errors import ApiError, ErrorCode
from app.domains.jobs import queue
from app.domains.jobs.models import Job
from tests.test_identity import API, Env, bearer, enrolled_device
from tests.test_identity import env as env  # noqa: F401

PAYLOAD = {
    "source": "chat_text",
    "text": "Private original note",
    "client_created_at": "2026-12-06T17:00:00Z",
}


@pytest.fixture(autouse=True)
async def clean_queue(env: Env) -> None:
    await env.sql("TRUNCATE jobs, outbox_events")


async def test_concurrent_capture_replay_creates_one_capture_and_one_job(env: Env) -> None:
    member = await enrolled_device(env)
    key = str(uuid4())
    headers = {**bearer(member["access_token"]), "Idempotency-Key": key}
    responses = await asyncio.gather(
        *(env.member.post(f"{API}/captures", json=PAYLOAD, headers=headers) for _ in range(2))
    )
    assert {response.status_code for response in responses} == {200, 202}
    created = responses[0].json()
    assert all(response.json()["id"] == created["id"] for response in responses)
    assert created["status"] == "received"
    assert created["original"]["text"] == PAYLOAD["text"]
    assert created["visibility"] == "private"
    rows = await env.sql(
        """
        SELECT count(*) FROM captures c
        JOIN capture_processing_runs r ON r.capture_id = c.id
        JOIN jobs j ON j.payload->>'run_id' = CAST(r.id AS text)
        WHERE c.idempotency_key = :key
        """,
        key=UUID(key),
    )
    assert rows[0][0] == 1
    conflict = await env.member.post(
        f"{API}/captures", json={**PAYLOAD, "text": "changed"}, headers=headers
    )
    assert conflict.status_code == 409
    assert conflict.json()["error"]["code"] == "idempotency_key_reused"


async def test_capture_visibility_filters_direct_and_list_reads(env: Env) -> None:
    owner = bearer((await enrolled_device(env, "Owner"))["access_token"])
    peer = bearer((await enrolled_device(env, "Peer"))["access_token"])
    created = await env.member.post(
        f"{API}/captures", json=PAYLOAD, headers={**owner, "Idempotency-Key": str(uuid4())}
    )
    assert created.status_code == 202
    path = f"{API}/captures/{created.json()['id']}"
    assert (await env.member.get(path, headers=peer)).status_code == 404
    assert (await env.member.get(f"{API}/captures", headers=peer)).json()["items"] == []
    shared = await env.member.patch(path, json={"visibility": "family"}, headers=owner)
    assert shared.status_code == 200
    result = await env.member.get(path, headers=peer)
    assert result.status_code == 200
    assert result.json()["original"]["text"] == PAYLOAD["text"]
    assert result.json()["conversation_id"] is None
    assert (
        await env.member.patch(path, json={"visibility": "private"}, headers=peer)
    ).status_code == 404
    assert (
        await env.member.patch(path, json={"visibility": "private"}, headers=owner)
    ).status_code == 200
    assert (await env.member.get(path, headers=peer)).status_code == 404


async def test_capture_keeps_original_url_without_normalizing_it(env: Env) -> None:
    owner = bearer((await enrolled_device(env))["access_token"])
    url = "https://EXAMPLE.ORG"
    capture = await env.member.post(
        f"{API}/captures",
        json={**PAYLOAD, "source": "share_url", "url": url},
        headers={**owner, "Idempotency-Key": str(uuid4())},
    )
    assert capture.status_code == 202
    assert capture.json()["original"]["url"] == url


async def test_intake_without_ai_replies_to_each_message_once(env: Env) -> None:
    from app.domains.capture.processing import process_once

    headers = bearer((await enrolled_device(env))["access_token"])
    captures = [
        (
            await env.member.post(
                f"{API}/captures",
                json={**PAYLOAD, "text": text},
                headers={**headers, "Idempotency-Key": str(uuid4())},
            )
        ).json()
        for text in ("Add a task", "Добавь задачу")
    ]
    assert await process_once(env.app.state.db)
    assert await process_once(env.app.state.db)
    assert not await process_once(env.app.state.db)
    turns = await env.member.get(
        f"{API}/conversations/{captures[0]['conversation_id']}/messages", headers=headers
    )
    replies = {
        row["capture_id"]: row["text"]
        for row in turns.json()["items"]
        if row["role"] == "assistant"
    }
    assert replies == {
        captures[0]["id"]: "Message saved. Automatic processing is off; no action was taken.",
        captures[1]["id"]: (
            "Сообщение сохранено. Автоматическая обработка отключена; действия не выполнены."
        ),
    }
    assert len(turns.json()["items"]) == 4


async def test_enqueue_failure_rolls_back_capture_and_job(
    env: Env, monkeypatch: pytest.MonkeyPatch
) -> None:
    member = await enrolled_device(env)
    headers = {**bearer(member["access_token"]), "Idempotency-Key": str(uuid4())}
    enqueue = queue.enqueue

    async def fail_after_insert(
        db: AsyncSession, job_type: str, payload: dict[str, Any], dedupe_key: str
    ) -> Job:
        await enqueue(db, job_type, payload, dedupe_key)
        raise ApiError(503, ErrorCode.UNAVAILABLE, "Try again")

    with monkeypatch.context() as patch:
        patch.setattr(queue, "enqueue", fail_after_insert)
        failed = await env.member.post(f"{API}/captures", json=PAYLOAD, headers=headers)
    assert failed.status_code == 503
    assert (await env.member.get(f"{API}/captures", headers=headers)).json()["items"] == []
    assert (await env.sql("SELECT count(*) FROM jobs"))[0][0] == 0
    assert (
        await env.member.post(f"{API}/captures", json=PAYLOAD, headers=headers)
    ).status_code == 202


async def test_attachment_visibility_follows_linked_capture(env: Env, tmp_path: Path) -> None:
    env.app.state.settings = env.app.state.settings.model_copy(update={"attachment_dir": tmp_path})
    owner = bearer((await enrolled_device(env, "Owner"))["access_token"])
    peer = bearer((await enrolled_device(env, "Peer"))["access_token"])
    content = b"Original attachment"
    uploaded = await env.member.post(
        f"{API}/attachments",
        data={"kind": "file"},
        files={"file": ("note.txt", content, "text/plain")},
        headers={**owner, "Idempotency-Key": str(uuid4())},
    )
    assert uploaded.status_code == 201
    attachment_id = uploaded.json()["id"]
    download = f"{API}/attachments/{attachment_id}/content"
    assert (await env.member.get(download, headers=owner)).content == content
    assert (await env.member.get(download, headers=peer)).status_code == 404
    linked = await env.member.post(
        f"{API}/captures",
        json={**PAYLOAD, "attachment_ids": [attachment_id], "visibility": "family"},
        headers={**owner, "Idempotency-Key": str(uuid4())},
    )
    assert linked.status_code == 202
    assert linked.json()["original"]["attachments"] == [uploaded.json()]
    assert (await env.member.get(download, headers=peer)).content == content
    hidden = await env.member.patch(
        f"{API}/captures/{linked.json()['id']}", json={"visibility": "private"}, headers=owner
    )
    assert hidden.status_code == 200
    assert (await env.member.get(download, headers=peer)).status_code == 404


async def test_worker_timeout_and_retry_preserve_original_and_version_history(env: Env) -> None:
    from app.domains.capture.processing import (
        CaptureWork,
        ProcessingResult,
        process_once,
    )
    from app.domains.capture.service import reprocess
    from app.domains.identity.content_access import ContentAccess

    member = await enrolled_device(env)
    headers = bearer(member["access_token"])
    created = await env.member.post(
        f"{API}/captures", json=PAYLOAD, headers={**headers, "Idempotency-Key": str(uuid4())}
    )
    assert created.status_code == 202
    capture_id = UUID(created.json()["id"])
    path = f"{API}/captures/{capture_id}"
    query = """
        SELECT j.id FROM jobs j
        JOIN capture_processing_runs r ON j.payload->>'run_id' = CAST(r.id AS text)
        WHERE r.capture_id = :capture_id AND r.number = 1
        """
    job_id = (await env.sql(query, capture_id=capture_id))[0][0]
    await env.sql("UPDATE jobs SET max_attempts=1 WHERE id=:id", id=job_id)

    async def slow(work: CaptureWork) -> ProcessingResult:
        assert work.original.text == PAYLOAD["text"]
        await asyncio.sleep(30)
        raise AssertionError("job timeout did not fire")

    assert await process_once(env.app.state.db, slow, timeout_seconds=0.1)
    failed = (await env.member.get(path, headers=headers)).json()
    assert failed["status"] == "failed"
    assert failed["original"]["text"] == PAYLOAD["text"]
    assert failed["failure"]["code"] == "processing_timeout"
    assert failed["failure"]["retryable"] is True
    turns = await env.member.get(
        f"{API}/conversations/{failed['conversation_id']}/messages", headers=headers
    )
    replies = [
        row["text"]
        for row in turns.json()["items"]
        if row["role"] == "assistant" and row["capture_id"] == str(capture_id)
    ]
    assert replies == [
        "I couldn't process this message. The original is saved; you can retry in Capture History."
    ]

    headers["Idempotency-Key"] = str(uuid4())
    for _ in range(2):
        assert (await env.member.post(f"{path}/retry", headers=headers)).json()[
            "status"
        ] == "received"
    assert await process_once(env.app.state.db)
    finished = (await env.member.get(path, headers=headers)).json()
    assert finished["status"] == "needs_review"
    assert finished["original"] == failed["original"]
    access = ContentAccess(UUID(member["me"]["family"]["id"]), UUID(member["me"]["user"]["id"]))
    async with env.app.state.db.sessionmaker() as db:
        await reprocess(db, access, capture_id, uuid4(), version="intake-v2")
        await db.commit()
    assert await process_once(env.app.state.db)
    versions = await env.sql(
        """
        SELECT r.version FROM capture_processing_runs r
        JOIN capture_interpretations i ON i.run_id=r.id
        WHERE r.capture_id=:capture_id ORDER BY r.number
        """,
        capture_id=capture_id,
    )
    assert [row[0] for row in versions] == ["intake-v1", "intake-v2"]


async def test_scheduler_recovers_expired_capture_lease(env: Env) -> None:
    from app.domains.capture.processing import process_once, schedule_once
    from app.domains.capture.service import JOB_TYPE

    headers = bearer((await enrolled_device(env))["access_token"])
    created = await env.member.post(
        f"{API}/captures", json=PAYLOAD, headers={**headers, "Idempotency-Key": str(uuid4())}
    )
    assert created.status_code == 202
    now = utcnow()
    async with env.app.state.db.sessionmaker() as db:
        abandoned = await queue.claim(db, JOB_TYPE, now, lease_seconds=1)
        assert abandoned is not None
        await db.commit()
    assert await schedule_once(env.app.state.db, now=now + timedelta(seconds=2)) == 1
    await env.sql(
        "UPDATE jobs SET available_at=:now WHERE id=:id AND status='pending'",
        id=abandoned.id,
        now=utcnow(),
    )
    assert await process_once(env.app.state.db)
    capture = await env.member.get(f"{API}/captures/{created.json()['id']}", headers=headers)
    assert capture.json()["status"] == "needs_review"
