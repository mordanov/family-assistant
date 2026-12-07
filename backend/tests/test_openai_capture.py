import json
from pathlib import Path

import httpx
import pytest
from pydantic import ValidationError

from app.core.clock import utcnow
from app.core.config import Settings
from app.domains.capture.assistant_types import ProviderFailure, TurnInput


def test_enabling_incomplete_provider_config_does_not_log_key() -> None:
    with pytest.raises(ValidationError) as error:
        Settings.model_validate({"ai_enabled": True, "openai_api_key": "synthetic-private-key"})
    assert "explicit extraction and transcription models" in str(error.value)
    assert "synthetic-private-key" not in str(error.value)


async def test_openai_transcription_and_structured_outputs_use_separate_contracts(
    tmp_path: Path,
) -> None:
    from app.infrastructure.openai_capture import OpenAICapture

    output = {
        "mode": "propose",
        "reply": "Two ideas to review.",
        "options": [],
        "target_seq": None,
        "intents": [
            {
                "intent": "idea.create",
                "subject": "Lunch",
                "confidence": 0.8,
                "detail": None,
                "referenced_seq": None,
            },
            {
                "intent": "shopping.add",
                "subject": "Bread",
                "confidence": 0.9,
                "detail": None,
                "referenced_seq": None,
            },
        ],
    }

    def answer(request: httpx.Request) -> httpx.Response:
        assert request.headers["Authorization"] == "Bearer synthetic-key"
        if request.url.path == "/v1/audio/transcriptions":
            assert b'filename="capture.m4a"' in request.content
            assert b"fake audio" in request.content
            assert b"synthetic-audio" in request.content
            return httpx.Response(200, json={"text": "Lunch and buy bread."})
        assert request.url.path == "/v1/responses"
        body = json.loads(request.content)
        assert body["store"] is False
        assert body["model"] == "synthetic-extraction"
        assert "tools" not in body
        schema = body["text"]["format"]
        assert schema["strict"] is True
        assert schema["schema"]["additionalProperties"] is False
        return httpx.Response(
            200,
            json={
                "status": "completed",
                "output": [
                    {
                        "type": "message",
                        "content": [{"type": "output_text", "text": json.dumps(output)}],
                    },
                ],
            },
        )

    file = tmp_path / "original"
    file.write_bytes(b"fake audio")
    async with httpx.AsyncClient(
        base_url="https://api.openai.com/v1/", transport=httpx.MockTransport(answer)
    ) as client:
        adapter = OpenAICapture(client, "synthetic-key", "synthetic-extraction", "synthetic-audio")
        transcript = await adapter.transcribe(file)
        extracted = await adapter.extract(
            TurnInput(transcript, (), None, utcnow(), "Europe/Madrid")
        )
    assert transcript == "Lunch and buy bread."
    assert [intent.intent for intent in extracted.intents] == ["idea.create", "shopping.add"]


async def test_provider_error_does_not_expose_response_body() -> None:
    from app.infrastructure.openai_capture import OpenAICapture

    def unavailable(_: httpx.Request) -> httpx.Response:
        return httpx.Response(429, text="sensitive provider response")

    async with httpx.AsyncClient(
        base_url="https://api.openai.com/v1/", transport=httpx.MockTransport(unavailable)
    ) as client:
        adapter = OpenAICapture(client, "synthetic-key", "synthetic-extraction", "synthetic-audio")
        with pytest.raises(ProviderFailure, match="^extraction_unavailable$") as error:
            await adapter.extract(TurnInput("synthetic note", (), None, utcnow(), "Europe/Madrid"))
    assert error.value.retry_now


async def test_provider_input_strips_link_credentials_but_does_not_rewrite_capture(
    tmp_path: Path,
) -> None:
    from uuid import uuid4

    from app.api.v1.schemas.assistant import CaptureOriginal
    from app.domains.capture.assistant import Assistant
    from app.domains.capture.assistant_types import Extraction, RecentMessage
    from app.domains.capture.processing import CaptureWork

    class Provider:
        async def transcribe(self, file: Path) -> str:
            raise AssertionError("unexpected audio")

        async def extract(self, turn: TurnInput) -> Extraction:
            assert turn.text == "Read https://example.org/trip"
            assert turn.recent[0].text == "Earlier: https://example.org/trips"
            assert turn.reply_to == "Which URL: https://example.org/question"
            return Extraction(
                mode="discussion", reply="Okay.", options=[], intents=[], target_seq=None
            )

    original_text = "Read https://alice:secret@example.org/trip?token=secret#secret"
    work = CaptureWork(
        uuid4(),
        "test",
        CaptureOriginal(text=original_text, url=None, attachments=[]),
        (RecentMessage(1, "user", "Earlier: https://example.org/trips?key=secret"),),
        "Which URL: https://example.org/question#secret",
    )
    worker = Assistant(
        Provider(), tmp_path, extraction_model="mock-text", transcription_model="mock-audio"
    )
    assert (await worker(work)).status == "processed"
    assert work.original.text == original_text
