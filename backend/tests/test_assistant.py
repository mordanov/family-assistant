import asyncio
from datetime import timedelta
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

import pytest

from app.core.clock import utcnow
from app.domains.capture.processing import process_once
from tests.test_captures import PAYLOAD
from tests.test_identity import API, Env, bearer, enrolled_device
from tests.test_identity import env as env  # noqa: F401


@pytest.mark.parametrize(
    ("text", "intent", "table", "title"),
    [
        ("Создай задачу: Купить молоко", "task.create", "tasks", "Купить молоко"),
        ("Remind me tomorrow at 09:00: Buy milk", "reminder.create", "reminders", "Buy milk"),
    ],
)
@pytest.mark.parametrize("decision", ["confirm", "reject"])
async def test_local_command_requires_owner_confirmation(
    env: Env, text: str, intent: str, table: str, title: str, decision: str
) -> None:
    from app.domains.capture.local_rules import process_local_command

    owner = bearer((await enrolled_device(env, "Local owner"))["access_token"])
    peer = bearer((await enrolled_device(env, "Local peer"))["access_token"])
    response = await env.member.post(
        f"{API}/captures",
        json={**PAYLOAD, "text": text},
        headers={**owner, "Idempotency-Key": str(uuid4())},
    )
    assert response.status_code == 202
    assert await process_once(env.app.state.db, process_local_command)
    actions = (await env.member.get(f"{API}/actions", headers=owner)).json()["items"]
    assert len(actions) == 1 and actions[0]["status"] == "awaiting_confirmation"
    assert actions[0]["intent"] == intent
    interaction = f"{API}/interactions/{actions[0]['interaction_id']}"
    proposed = (await env.member.get(interaction, headers=owner)).json()["proposed_action"]
    assert any(detail["value"] == title for detail in proposed["details"])
    query = "SELECT title FROM tasks" if table == "tasks" else "SELECT title FROM reminders"
    assert not await env.sql(query)
    body = {"type": "confirm", "action_digest": proposed["action_digest"]}
    key = str(uuid4())
    assert (
        await env.member.post(
            f"{interaction}/resolve", json=body, headers={**peer, "Idempotency-Key": key}
        )
    ).status_code == 404
    resolution = body if decision == "confirm" else {"type": "reject"}
    for _ in range(2):
        resolved = await env.member.post(
            f"{interaction}/resolve", json=resolution, headers={**owner, "Idempotency-Key": key}
        )
        assert resolved.status_code == 200
    if decision == "reject":
        assert not await env.sql(query)
    elif intent == "task.create":
        assert await env.sql("SELECT title, visibility FROM tasks") == [(title, "private")]
    else:
        assert await env.sql("SELECT title, recipient_member_id = owner_id FROM reminders") == [
            (title, True)
        ]


@pytest.mark.parametrize(
    ("text", "expected", "clarifies"),
    [
        ("Создай задачу:", "Укажите название", True),
        ("Напомни мне завтра: Купить молоко", "дату и время", True),
        ("Обновить календарь", "Действие не выполнено", False),
        ("Create task: First; remind me tomorrow at 09:00: Second", "one command", False),
        ("Создай задачу: Купить молоко; обнови календарь", "одну команду", False),
        ("Remind me every day at 09:00: Buy milk", "future date and time", True),
        ("Remind me 2099-10-25 at 02:30: Buy milk", "UTC offset", True),
        ("Create task: https://example.com", "without a link", False),
    ],
)
async def test_local_command_replies_without_unsafe_proposal(
    env: Env, text: str, expected: str, clarifies: bool
) -> None:
    from app.domains.capture.local_rules import process_local_command

    owner = bearer((await enrolled_device(env, "Local owner"))["access_token"])
    response = await env.member.post(
        f"{API}/captures",
        json={**PAYLOAD, "text": text},
        headers={**owner, "Idempotency-Key": str(uuid4())},
    )
    assert response.status_code == 202
    assert await process_once(env.app.state.db, process_local_command)
    replies = await env.sql("SELECT text FROM conversation_messages WHERE role = 'assistant'")
    assert len(replies) == 1 and expected in replies[0][0]
    pending = await env.sql("SELECT type FROM pending_interactions")
    assert pending == ([("clarification",)] if clarifies else [])
    assert not await env.sql("SELECT title FROM tasks UNION ALL SELECT title FROM reminders")


@pytest.mark.parametrize("flag", ["ai_enabled", "embeddings_enabled"])
def test_local_command_mode_rejects_external_processing(flag: str) -> None:
    from pydantic import ValidationError

    from app.core.config import Settings

    assert not Settings.model_validate({}).local_rules_enabled
    with pytest.raises(ValidationError, match="Local rules cannot be combined"):
        Settings.model_validate({"local_rules_enabled": True, flag: True})


async def test_local_command_worker_processes_without_outbound_requests(
    env: Env, monkeypatch: pytest.MonkeyPatch
) -> None:
    import httpx

    from app.core.config import Settings
    from app.domains.capture.processing import Processor
    from app.infrastructure.db import Database
    from scripts import capture_jobs

    owner = bearer((await enrolled_device(env, "Local owner"))["access_token"])
    response = await env.member.post(
        f"{API}/captures",
        json={**PAYLOAD, "text": "Create task: Buy apples"},
        headers={**owner, "Idempotency-Key": str(uuid4())},
    )
    assert response.status_code == 202

    async def no_request(*args: object, **kwargs: object) -> None:
        raise AssertionError("Local capture processing must not call a provider")

    async def run_one(database: Database, mode: str, *, processor: Processor, **_: object) -> None:
        assert mode == "worker"
        assert await process_once(database, processor)

    with monkeypatch.context() as patch:
        patch.setattr(httpx.AsyncClient, "send", no_request)
        patch.setattr(capture_jobs, "_loop", run_one)
        await capture_jobs._worker(
            env.app.state.db, Settings.model_validate({"local_rules_enabled": True})
        )
    action = (await env.member.get(f"{API}/actions", headers=owner)).json()["items"][0]
    assert action["status"] == "awaiting_confirmation"


def test_extraction_accepts_bounded_topics_and_reference_candidates() -> None:
    from app.domains.capture.assistant_types import Extraction

    extracted = Extraction.model_validate(
        {
            "mode": "discussion",
            "reply": "Noted.",
            "options": [],
            "intents": [],
            "target_seq": None,
            "topics": ["family travel"],
            "references": [
                {
                    "target_seq": 2,
                    "relation_type": "related_to",
                    "rationale": "Both messages discuss the same trip.",
                    "confidence": 0.8,
                }
            ],
        }
    )
    assert extracted.topics == ["family travel"]
    assert extracted.references[0].target_seq == 2


async def test_assistant_discards_unknown_relationship_without_losing_valid_intent(
    tmp_path: Path,
) -> None:
    from app.api.v1.schemas.assistant import CaptureOriginal
    from app.domains.capture.assistant import Assistant
    from app.domains.capture.assistant_types import Extraction, RecentMessage
    from app.domains.capture.processing import CaptureWork

    class Provider:
        async def transcribe(self, file: Path) -> str:
            raise AssertionError("unexpected audio")

        async def extract(self, turn: Any) -> Extraction:
            return Extraction.model_validate(
                {
                    "mode": "propose",
                    "reply": "I can add that task.",
                    "options": [],
                    "intents": [
                        {
                            "intent": "task.create",
                            "subject": "Buy milk",
                            "source_phrase": "This mentions an earlier item.",
                            "detail": None,
                            "confidence": 0.9,
                            "referenced_seq": None,
                            "temporal_phrase": None,
                        }
                    ],
                    "target_seq": None,
                    "topics": [],
                    "references": [
                        {
                            "target_seq": 99,
                            "relation_type": "related_to",
                            "rationale": "Unverified reference.",
                            "confidence": 0.7,
                        }
                    ],
                }
            )

    worker = Assistant(Provider(), tmp_path, extraction_model="test", transcription_model="test")
    result = await worker(
        CaptureWork(
            uuid4(),
            "test",
            CaptureOriginal(text="This mentions an earlier item.", url=None, attachments=[]),
            (RecentMessage(2, "user", "Earlier item."),),
        )
    )
    assert result.status == "needs_review"
    assert result.reply is not None
    assert result.reply.text == "I can add that task."
    output = result.interpretation["output"]
    assert isinstance(output, dict)
    assert output["intents"][0]["intent"] == "task.create"
    assert output["references"] == []


async def test_movie_add_chat_intent_routes_to_movies_without_claiming_success(
    env: Env, tmp_path: Path
) -> None:
    from app.domains.capture.assistant import Assistant
    from app.domains.capture.assistant_types import Extraction, ProposedIntent, TurnInput

    owner = bearer((await enrolled_device(env, "Movie chat owner"))["access_token"])
    text = "Add The Princess Bride to Movies"
    captured = await env.member.post(
        f"{API}/captures",
        json={**PAYLOAD, "text": text},
        headers={**owner, "Idempotency-Key": str(uuid4())},
    )
    assert captured.status_code == 202

    class Provider:
        async def transcribe(self, file: Path) -> str:
            raise AssertionError("text must not call transcription")

        async def extract(self, turn: TurnInput) -> Extraction:
            return Extraction(
                mode="propose",
                reply="Added to your movies.",
                options=[],
                target_seq=None,
                intents=[
                    ProposedIntent(
                        intent="movie.add",
                        subject="The Princess Bride",
                        source_phrase=turn.text,
                        detail=None,
                        confidence=0.95,
                        referenced_seq=None,
                    )
                ],
            )

    worker = Assistant(Provider(), tmp_path, extraction_model="test", transcription_model="test")
    assert await process_once(env.app.state.db, worker)

    messages = await env.member.get(
        f"{API}/conversations/{captured.json()['conversation_id']}/messages",
        headers=owner,
        params={"after_seq": 0},
    )
    assistant_reply = next(
        item["text"] for item in messages.json()["items"] if item["role"] == "assistant"
    )
    assert "Open Movies from the menu" in assistant_reply
    assert "The Princess Bride" in assistant_reply
    assert "haven't added" in assistant_reply
    assert await env.sql("SELECT count(*) FROM movie_actions") == [(0,)]


@pytest.mark.parametrize("scenario", ["confirmed", "rejected", "expired", "changed", "retracted"])
async def test_sharing_action_requires_exact_single_use_owner_confirmation(
    env: Env,
    tmp_path: Path,
    scenario: str,
) -> None:
    from app.domains.capture.assistant import Assistant
    from app.domains.capture.assistant_types import Extraction, ProposedIntent, TurnInput

    owner = bearer((await enrolled_device(env, "Sharing owner"))["access_token"])
    peer = bearer((await enrolled_device(env, "Sharing peer"))["access_token"])

    async def capture(text: str) -> str:
        response = await env.member.post(
            f"{API}/captures",
            json={**PAYLOAD, "text": text},
            headers={**owner, "Idempotency-Key": str(uuid4())},
        )
        assert response.status_code == 202
        return str(response.json()["id"])

    class Provider:
        async def transcribe(self, file: Path) -> str:
            raise AssertionError("unexpected audio")

        async def extract(self, turn: TurnInput) -> Extraction:
            if turn.text == "Retract the first note":
                return Extraction(
                    mode="retract", reply="Noted.", options=[], intents=[], target_seq=1
                )
            return Extraction(
                mode="propose",
                reply="Suggestion only",
                options=[],
                target_seq=None,
                intents=[
                    ProposedIntent.model_validate(
                        {
                            "intent": "capture.share",
                            "subject": "Share note",
                            "source_phrase": turn.text,
                            "detail": None,
                            "confidence": 1,
                            "referenced_seq": 1,
                        }
                    )
                ],
            )

    note = await capture("Bring fennel seeds")
    assert await process_once(env.app.state.db)
    await capture(
        "Поделись предыдущей заметкой с семьёй"
        if scenario == "rejected"
        else "Share the previous note with my family"
    )
    worker = Assistant(Provider(), tmp_path, extraction_model="test", transcription_model="test")
    assert await process_once(env.app.state.db, worker)
    target = f"{API}/captures/{note}"
    assert (await env.member.get(target, headers=peer)).status_code == 404
    actions = (await env.member.get(f"{API}/actions", headers=owner)).json()["items"]
    assert len(actions) == 1 and actions[0]["status"] == "awaiting_confirmation"
    interaction = f"{API}/interactions/{actions[0]['interaction_id']}"
    proposed = (await env.member.get(interaction, headers=owner)).json()["proposed_action"]
    assert any(detail["value"] == "Bring fennel seeds" for detail in proposed["details"])
    assert proposed["details"][0]["label"] == ("Заметка" if scenario == "rejected" else "Note")
    confirm = {"type": "confirm", "action_digest": proposed["action_digest"]}

    async def resolve(actor: dict[str, str], body: dict[str, str], key: str) -> int:
        response = await env.member.post(
            f"{interaction}/resolve", json=body, headers={**actor, "Idempotency-Key": key}
        )
        return response.status_code

    assert await resolve(peer, confirm, str(uuid4())) == 404
    assert await resolve(owner, {**confirm, "action_digest": "0" * 64}, str(uuid4())) == 409
    assert await resolve(owner, {"type": "answer", "text": "yes"}, str(uuid4())) == 409
    assert (await env.member.get(target, headers=peer)).status_code == 404
    key = str(uuid4())
    if scenario == "rejected":
        assert await resolve(owner, {"type": "reject"}, key) == 200
    elif scenario == "expired":
        await env.sql("UPDATE pending_interactions SET expires_at = now() - interval '1 minute'")
        assert await resolve(owner, confirm, key) == 409
    elif scenario == "changed":
        for visibility in ("family", "private"):
            updated = await env.member.patch(target, json={"visibility": visibility}, headers=owner)
            assert updated.status_code == 200
        assert await resolve(owner, confirm, key) == 409
    elif scenario == "retracted":
        await capture("Retract the first note")
        assert await process_once(env.app.state.db, worker)
        assert (await env.member.get(interaction, headers=owner)).json()["status"] == "cancelled"
        assert await resolve(owner, confirm, key) == 409
    if scenario != "confirmed":
        assert (await env.member.get(target, headers=peer)).status_code == 404
        outcome = (await env.member.get(f"{API}/actions", headers=owner)).json()["items"][0]
        assert (
            outcome["status"]
            == {
                "rejected": "rejected",
                "expired": "cancelled",
                "changed": "cancelled",
                "retracted": "cancelled",
            }[scenario]
        )
        assert outcome["result"] is None
        return
    assert await asyncio.gather(*(resolve(owner, confirm, key) for _ in range(2))) == [200, 200]
    assert await resolve(owner, confirm, str(uuid4())) == 409
    assert (await env.member.get(target, headers=peer)).json()["visibility"] == "family"
    assert (await env.member.get(f"{API}/actions", headers=peer)).json()["items"] == []
    outcome = (await env.member.get(f"{API}/actions", headers=owner)).json()["items"][0]
    assert outcome["status"] == "succeeded"
    assert outcome["result"]["record"]["id"] == note
    events = await env.sql(
        "SELECT action, metadata FROM audit_events WHERE target_type = 'assistant_action'"
        " ORDER BY action"
    )
    assert [event[0] for event in events] == [
        "assistant_action.confirmation_required",
        "assistant_action.confirmed",
        "assistant_action.succeeded",
    ]
    assert events[-1][1]["idempotency_key"] == key


@pytest.fixture(autouse=True)
async def clean_queue(env: Env) -> None:
    await env.sql("TRUNCATE jobs, outbox_events")


async def test_bounded_context_and_one_use_choice(env: Env, tmp_path: Path) -> None:
    from app.domains.capture.assistant import Assistant
    from app.domains.capture.assistant_types import Extraction, TurnInput

    headers = bearer((await enrolled_device(env, "Turn owner"))["access_token"])
    peer = bearer((await enrolled_device(env, "Turn peer"))["access_token"])

    async def capture(text: str, actor: dict[str, str]) -> dict[str, Any]:
        response = await env.member.post(
            f"{API}/captures",
            json={**PAYLOAD, "text": text},
            headers={**actor, "Idempotency-Key": str(uuid4())},
        )
        assert response.status_code == 202
        result: dict[str, Any] = response.json()
        return result

    class Provider:
        async def transcribe(self, file: Path) -> str:
            raise AssertionError("text must not call transcription")

        async def extract(self, turn: TurnInput) -> Extraction:
            context = [message.text for message in turn.recent]
            assert "Other member's private text" not in context
            if turn.text == "Add two more to that trip":
                assert "Weekend trip to Madrid" in context
                return Extraction(
                    mode="clarify",
                    reply="Two more people or nights?",
                    options=["People", "Nights"],
                    intents=[],
                    target_seq=None,
                )
            if turn.text == "Nights":
                assert turn.reply_to == "Two more people or nights?"
            return Extraction(
                mode="discussion",
                reply="Noted in conversation only.",
                options=[],
                intents=[],
                target_seq=None,
            )

    worker = Assistant(
        Provider(),
        tmp_path,
        extraction_model="synthetic-extraction",
        transcription_model="synthetic-audio",
    )
    first = await capture("Weekend trip to Madrid", headers)
    await capture("Other member's private text", peer)
    other = await capture("Add two more to that trip", headers)
    for _ in range(3):
        assert await process_once(env.app.state.db, worker)
    path = f"{API}/captures/{other['id']}"
    assert (await env.member.get(path, headers=headers)).json()["status"] == "needs_review"
    listed = await env.member.get(
        f"{API}/interactions", headers=headers, params={"status": "pending"}
    )
    interaction = listed.json()["items"][0]
    resolve = f"{API}/interactions/{interaction['id']}/resolve"
    body = {"type": "choose", "option_id": interaction["options"][1]["id"]}
    key = str(uuid4())
    assert (
        await env.member.post(resolve, json=body, headers={**peer, "Idempotency-Key": key})
    ).status_code == 404
    responses = await asyncio.gather(
        *(
            env.member.post(resolve, json=body, headers={**headers, "Idempotency-Key": key})
            for _ in range(2)
        )
    )
    assert all(response.status_code == 200 for response in responses)
    answers = [response.json() for response in responses]
    assert answers[0] == answers[1]
    assert answers[0]["status"] == "resolved"
    conflict = await env.member.post(
        resolve,
        json={"type": "choose", "option_id": interaction["options"][0]["id"]},
        headers={**headers, "Idempotency-Key": key},
    )
    assert conflict.json()["error"]["code"] == "idempotency_key_reused"
    replay = await env.member.post(
        resolve, json=body, headers={**headers, "Idempotency-Key": str(uuid4())}
    )
    assert replay.status_code == 409
    assert await process_once(env.app.state.db, worker)
    page = await env.member.get(
        f"{API}/conversations/{first['conversation_id']}/messages",
        headers=headers,
        params={"after_seq": 0},
    )
    turns = page.json()["items"]
    assert [turn["seq"] for turn in turns] == list(range(1, 7))
    assert [turn["text"] for turn in turns if turn["role"] == "user"].count("Nights") == 1
    assert turns[-1]["text"] == "Noted in conversation only."


async def test_newer_job_waits_for_earlier_turn_without_spending_an_attempt(env: Env) -> None:
    from app.domains.capture.assistant_types import AssistantReply
    from app.domains.capture.processing import CaptureWork, ProcessingResult

    headers = bearer((await enrolled_device(env, "Ordering owner"))["access_token"])
    for note in ("First note", "Second note"):
        response = await env.member.post(
            f"{API}/captures",
            json={**PAYLOAD, "text": note},
            headers={**headers, "Idempotency-Key": str(uuid4())},
        )
        assert response.status_code == 202
    await env.sql("""
        UPDATE jobs SET priority=1 WHERE id = (SELECT id FROM jobs ORDER BY created_at DESC LIMIT 1)
    """)
    completed: list[str] = []

    async def process(work: CaptureWork) -> ProcessingResult:
        assert work.original.text is not None
        if work.original.text == "Second note":
            assert "reply to First note" in [message.text for message in work.recent]
        completed.append(work.original.text)
        return ProcessingResult(
            "processed",
            {},
            reply=AssistantReply(f"reply to {work.original.text}"),
        )

    assert await process_once(env.app.state.db, process)
    assert completed == []
    assert (await env.sql("SELECT attempts FROM jobs WHERE priority=1"))[0][0] == 0
    assert await process_once(env.app.state.db, process)
    await env.sql("UPDATE jobs SET available_at=:ready_at WHERE priority=1", ready_at=utcnow())
    assert await process_once(env.app.state.db, process)
    assert completed == ["First note", "Second note"]


async def test_insufficient_lease_budget_refunds_without_calling_provider(
    env: Env,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.domains.capture import conversation, processing
    from app.domains.capture.processing import CaptureWork, ProcessingResult

    headers = bearer((await enrolled_device(env, "Slow setup owner"))["access_token"])
    created = await env.member.post(
        f"{API}/captures",
        json=PAYLOAD,
        headers={**headers, "Idempotency-Key": str(uuid4())},
    )
    assert created.status_code == 202
    real_context = conversation.context

    async def slow_context(
        *args: Any,
        **kwargs: Any,
    ) -> Any:
        result = await real_context(*args, **kwargs)
        monkeypatch.setattr(processing, "utcnow", lambda: utcnow() + timedelta(seconds=5))
        return result

    async def call(_: CaptureWork) -> ProcessingResult:
        pytest.fail("must not start provider when there is insufficient lease time")

    monkeypatch.setattr(conversation, "context", slow_context)
    assert await process_once(env.app.state.db, call, timeout_seconds=6, lease_seconds=10)
    state = await env.sql("SELECT status, attempts, lease_token FROM jobs")
    assert tuple(state[0]) == ("pending", 0, None)
    capture = await env.member.get(f"{API}/captures/{created.json()['id']}", headers=headers)
    assert capture.json()["status"] == "received"


async def test_retracted_turn_is_still_visible_but_not_sent_in_later_context(
    env: Env, tmp_path: Path
) -> None:
    from app.domains.capture.assistant import Assistant
    from app.domains.capture.assistant_types import Extraction, ProposedIntent, TurnInput

    headers = bearer((await enrolled_device(env, "Correction owner"))["access_token"])
    original = "The old trip was Madrid."

    class Provider:
        async def transcribe(self, file: Path) -> str:
            raise AssertionError("unexpected audio")

        async def extract(self, turn: TurnInput) -> Extraction:
            def prior() -> int:
                return next(message.seq for message in turn.recent if message.text == original)

            if turn.text == original:
                return Extraction(
                    mode="clarify",
                    reply="Which month?",
                    options=[],
                    intents=[],
                    target_seq=None,
                )
            if turn.text == "Add two nights to that trip and get bread":
                return Extraction(
                    mode="propose",
                    reply="Two proposals for review.",
                    options=[],
                    target_seq=None,
                    intents=[
                        ProposedIntent(
                            intent="trip.create",
                            subject="Madrid",
                            source_phrase="Add two nights to that trip",
                            detail="Two additional nights",
                            confidence=0.9,
                            referenced_seq=prior(),
                        ),
                        ProposedIntent(
                            intent="shopping.add",
                            subject="Bread",
                            source_phrase="get bread",
                            detail=None,
                            confidence=0.9,
                            referenced_seq=None,
                        ),
                    ],
                )
            if turn.text == "Retract the first turn":
                return Extraction(
                    mode="retract",
                    reply="That turn is excluded from future context.",
                    options=[],
                    intents=[],
                    target_seq=prior(),
                )
            if turn.text == "What was the first message?":
                assert original not in [message.text for message in turn.recent]
            return Extraction(
                mode="discussion", reply="Let’s discuss.", options=[], intents=[], target_seq=None
            )

    worker = Assistant(
        Provider(),
        tmp_path,
        extraction_model="synthetic-extraction",
        transcription_model="synthetic-audio",
    )
    responses: list[dict[str, Any]] = []
    for note in (
        original,
        "Add two nights to that trip and get bread",
        "Retract the first turn",
        "What was the first message?",
    ):
        response = await env.member.post(
            f"{API}/captures",
            json={**PAYLOAD, "text": note},
            headers={**headers, "Idempotency-Key": str(uuid4())},
        )
        assert response.status_code == 202
        responses.append(response.json())
        assert await process_once(env.app.state.db, worker)
    proposal = (
        await env.member.get(f"{API}/captures/{responses[1]['id']}", headers=headers)
    ).json()
    assert proposal["status"] == "needs_review"
    page = await env.member.get(
        f"{API}/conversations/{responses[0]['conversation_id']}/messages",
        headers=headers,
    )
    assert page.status_code == 200
    assert original in [message["text"] for message in page.json()["items"]]
    assert page.json()["items"][0]["role"] == "assistant"
    assert page.json()["items"][0]["text"] == "Let’s discuss."
    assert all(message["results"] == [] for message in page.json()["items"])
    prompts = await env.member.get(f"{API}/interactions", headers=headers)
    assert [(item["prompt"], item["status"]) for item in prompts.json()["items"]] == [
        ("Which month?", "cancelled")
    ]
    from app.core.errors import ApiError
    from app.domains.capture.service import reprocess
    from app.domains.identity.content_access import ContentAccess

    me = (await env.member.get(f"{API}/auth/me", headers=headers)).json()
    access = ContentAccess(UUID(me["family"]["id"]), UUID(me["user"]["id"]))
    async with env.app.state.db.sessionmaker() as db:
        with pytest.raises(ApiError) as error:
            await reprocess(db, access, UUID(responses[0]["id"]), uuid4(), version="test-rerun")
    assert error.value.status_code == 409


async def test_transcription_retry_keeps_original_audio(env: Env, tmp_path: Path) -> None:
    from app.domains.capture.assistant import Assistant
    from app.domains.capture.assistant_types import Extraction, ProviderFailure, TurnInput

    env.app.state.settings.attachment_dir = tmp_path
    headers = bearer((await enrolled_device(env, "Voice owner"))["access_token"])
    audio = b"\x00\x00\x00\x18ftypM4A \x00\x00\x00\x00M4A isom"
    uploaded = await env.member.post(
        f"{API}/attachments",
        headers={**headers, "Idempotency-Key": str(uuid4())},
        data={"kind": "audio"},
        files={"file": ("voice.m4a", audio, "audio/mp4")},
    )
    assert uploaded.status_code == 201
    attachment = uploaded.json()["id"]
    created = await env.member.post(
        f"{API}/captures",
        headers={**headers, "Idempotency-Key": str(uuid4())},
        json={**PAYLOAD, "source": "chat_voice", "text": None, "attachment_ids": [attachment]},
    )
    assert created.status_code == 202
    capture_id = created.json()["id"]
    await env.sql("UPDATE jobs SET max_attempts=1")

    class Provider:
        ready = False

        async def transcribe(self, file: Path) -> str:
            assert await asyncio.to_thread(file.read_bytes) == audio
            if not self.ready:
                raise ProviderFailure("transcription_unavailable")
            return "Transcript of the synthetic recording."

        async def extract(self, turn: TurnInput) -> Extraction:
            assert turn.text == "Transcript of the synthetic recording."
            return Extraction(
                mode="discussion", reply="Heard.", options=[], intents=[], target_seq=None
            )

    provider = Provider()
    worker = Assistant(
        provider,
        tmp_path,
        extraction_model="synthetic-extraction",
        transcription_model="synthetic-audio",
    )
    path = f"{API}/captures/{capture_id}"
    assert await process_once(env.app.state.db, worker)
    failed = (await env.member.get(path, headers=headers)).json()
    assert failed["failure"]["code"] == "transcription_unavailable"
    assert failed["failure"]["retryable"] is True
    assert (
        await env.member.get(f"{API}/attachments/{attachment}/content", headers=headers)
    ).content == audio
    provider.ready = True
    assert (
        await env.member.post(f"{path}/retry", headers={**headers, "Idempotency-Key": str(uuid4())})
    ).status_code == 200
    assert await process_once(env.app.state.db, worker)
    finished = (await env.member.get(path, headers=headers)).json()
    assert finished["original"] == failed["original"]
    assert finished["transcript"] == "Transcript of the synthetic recording."
    assert finished["status"] == "processed"
    run = await env.sql(
        """
        SELECT result FROM capture_interpretations i
        JOIN capture_processing_runs r ON r.id=i.run_id WHERE r.capture_id=:id
        """,
        id=UUID(capture_id),
    )
    assert "synthetic-audio" in str(run[0][0])
