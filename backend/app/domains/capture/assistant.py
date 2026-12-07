import asyncio
from pathlib import Path
from re import IGNORECASE, compile, search
from urllib.parse import urlsplit, urlunsplit

from app.core.clock import utcnow
from app.domains.capture.assistant_types import (
    PROMPT_VERSION,
    REGISTRY_VERSION,
    AIProvider,
    AssistantReply,
    Extraction,
    ProviderFailure,
    RecentMessage,
    TurnInput,
)
from app.domains.capture.attachments import attachment_path
from app.domains.capture.processing import CaptureWork, ProcessingResult

MAX_INPUT_CHARS = 12_000
MAX_TRANSCRIPT_CHARS = 50_000
MAX_AUDIO_BYTES = 25 * 1024 * 1024
HTTP_LINK = compile(r"https?://[^\s<>\"'`]+", IGNORECASE)


def _safe_link(value: str) -> str:
    try:
        parsed = urlsplit(value)
    except ValueError:
        return ""
    return urlunsplit((parsed.scheme, parsed.netloc.rpartition("@")[2], parsed.path, "", ""))


def _redact_links(text: str) -> str:
    return HTTP_LINK.sub(lambda match: _safe_link(match[0]), text)


class Assistant:
    def __init__(
        self,
        provider: AIProvider,
        attachment_dir: Path,
        *,
        extraction_model: str,
        transcription_model: str,
    ) -> None:
        self.provider = provider
        self.attachment_dir = attachment_dir
        self.extraction_model = extraction_model
        self.transcription_model = transcription_model

    async def __call__(self, work: CaptureWork) -> ProcessingResult:
        original = work.original
        subtitles = []
        timestamp = utcnow()
        for attachment in original.attachments:
            if attachment.kind != "audio":
                continue
            if attachment.size_bytes > MAX_AUDIO_BYTES:
                raise ProviderFailure("audio_too_large", retry_now=False)
            file = attachment_path(self.attachment_dir, attachment.id)
            if not await asyncio.to_thread(file.is_file):
                raise ProviderFailure("audio_missing", retry_now=False)
            text = (await self.provider.transcribe(file)).strip()
            if not text or len(text) > MAX_TRANSCRIPT_CHARS:
                raise ProviderFailure("transcription_invalid", retry_now=False)
            subtitles.append(text)

        transcript = "\n\n".join(subtitles)[:MAX_TRANSCRIPT_CHARS] if subtitles else None
        # A preserved original link is not fetched, and query/fragment credentials are not sent.
        link = _safe_link(original.url) if original.url else None
        current = "\n\n".join(part for part in (original.text, link, transcript) if part)
        metadata = {
            "model": self.extraction_model,
            "transcription_model": self.transcription_model if subtitles else None,
            "prompt_version": PROMPT_VERSION,
            "registry_version": REGISTRY_VERSION,
            "processing_version": work.version,
            "processed_at": timestamp.isoformat(),
        }
        if not current.strip():
            return ProcessingResult(
                "needs_review", {**metadata, "disposition": "attachment_without_supported_text"}
            )
        recent = tuple(
            RecentMessage(row.seq, row.role, _redact_links(row.text)) for row in work.recent
        )
        prompt = _redact_links(work.reply_to) if work.reply_to is not None else None
        turn = TurnInput(
            _redact_links(current)[:MAX_INPUT_CHARS], recent, prompt, timestamp, work.timezone
        )
        extracted = await self.provider.extract(turn)
        result, error = _checked_reply(turn, extracted)
        record = {
            **metadata,
            "disposition": extracted.mode if not error else "clarify",
            "output": extracted.model_dump(mode="json") if not error else None,
            "validation_error": error,
        }
        needs_review = result.asks or extracted.mode == "propose"
        return ProcessingResult(
            "needs_review" if needs_review else "processed", record, transcript, result
        )


def _checked_reply(turn: TurnInput, output: Extraction) -> tuple[AssistantReply, str | None]:
    known = {row.seq for row in turn.recent if row.role == "user"}
    options = tuple(option.strip() for option in output.options)
    invalid_reference = (
        output.target_seq is not None
        and output.target_seq not in known
        or any(
            item.referenced_seq is not None and item.referenced_seq not in known
            for item in output.intents
        )
    )
    malformed = (
        (output.mode == "propose") != bool(output.intents)
        or (output.mode in ("correct", "retract")) != (output.target_seq is not None)
        or (output.mode != "clarify" and bool(options))
        or not output.reply.strip()
        or any(not option or len(option) > 160 for option in options)
        or len({option.casefold() for option in options}) != len(options)
        or len(options) == 1
    )
    if invalid_reference or malformed:
        prompt = (
            "Уточните, пожалуйста, что именно вы имеете в виду."
            if search(r"[А-Яа-яЁё]", turn.text)
            else "Could you clarify what you mean?"
        )
        return AssistantReply(prompt, asks=True), (
            "invalid_reference" if invalid_reference else "invalid_extraction_shape"
        )
    return AssistantReply(
        output.reply.strip(),
        asks=output.mode == "clarify",
        options=options,
        supersedes_seq=output.target_seq,
    ), None
