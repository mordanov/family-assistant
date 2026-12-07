import asyncio
from collections.abc import Awaitable, Callable
from dataclasses import asdict
from pathlib import Path
from re import IGNORECASE, compile, search
from urllib.parse import urlsplit, urlunsplit
from zoneinfo import ZoneInfoNotFoundError

from pydantic import AnyHttpUrl
from pydantic_core import to_jsonable_python

from app.core.clock import utcnow
from app.domains.capture.actions import ShareRequest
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
from app.domains.recipes.fetch import (
    FetchedRecipePage,
    RecipeFetchError,
    extract_recipe_facts,
    fetch_recipe_page,
)
from app.domains.temporal import Resolution, resolve

MAX_INPUT_CHARS = 12_000
MAX_TRANSCRIPT_CHARS = 50_000
MAX_AUDIO_BYTES = 25 * 1024 * 1024
HTTP_LINK = compile(r"https?://[^\s<>\"'`]+", IGNORECASE)
NEEDS_EXACT_TIME = {"reminder.create", "calendar.create", "calendar.reschedule"}
TIMED_INTENTS = NEEDS_EXACT_TIME | {
    "task.create",
    "trip.create",
    "calendar.cancel",
    "knowledge.search",
}
SERIES_WORDS = compile(
    r"\b(?:every|daily|weekly|monthly|yearly|recurring|кажд\w*|ежедневно|еженедельно|"
    r"ежемесячно|ежегодно|по (?:будням|выходным|понедельникам|вторникам|средам|"
    r"четвергам|пятницам|субботам|воскресеньям))\b",
    IGNORECASE,
)
EXTRA_TIME = compile(r"\b[0-9]{1,2}:[0-9]{2}\b")
ALTERNATIVE_AFTER = compile(r"\s+(?:or|или)\b", IGNORECASE)
ALTERNATIVE_BEFORE = compile(r"\b(?:or|или)\s+$", IGNORECASE)
RecipeFetcher = Callable[[str], Awaitable[FetchedRecipePage]]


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
        recipe_fetcher: RecipeFetcher = fetch_recipe_page,
    ) -> None:
        self.provider = provider
        self.attachment_dir = attachment_dir
        self.extraction_model = extraction_model
        self.transcription_model = transcription_model
        self.recipe_fetcher = recipe_fetcher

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
            _redact_links(current)[:MAX_INPUT_CHARS],
            recent,
            prompt,
            work.received_at or timestamp,
            work.timezone,
        )
        extracted = await self.provider.extract(turn)
        recipe_intents = [item for item in extracted.intents if item.intent == "recipe.save"]
        if original.url is not None and len(recipe_intents) == 1:
            try:
                page = await self.recipe_fetcher(original.url)
            except RecipeFetchError:
                russian = bool(search(r"[А-Яа-яЁё]", turn.text))
                reply = AssistantReply(
                    "Не удалось безопасно получить рецепт; черновик не создан."
                    if russian
                    else "I couldn't safely retrieve that recipe; no draft was created.",
                    asks=True,
                )
                return ProcessingResult(
                    "needs_review",
                    {**metadata, "disposition": "recipe_fetch_failed"},
                    transcript,
                    reply,
                )
            facts = extract_recipe_facts(page)
            if facts.title is None:
                russian = bool(search(r"[А-Яа-яЁё]", turn.text))
                reply = AssistantReply(
                    "Как называется этот рецепт?" if russian else "What is the recipe title?",
                    asks=True,
                )
                return ProcessingResult(
                    "needs_review",
                    {**metadata, "disposition": "recipe_title_missing"},
                    transcript,
                    reply,
                )
            updated_intent = recipe_intents[0].model_copy(
                update={
                    "subject": facts.title,
                    "detail": facts.description,
                    "recipe_ingredients": facts.ingredients,
                    "recipe_instructions": facts.instructions,
                    "recipe_prep_minutes": facts.preparation_minutes,
                    "recipe_cook_minutes": facts.cooking_minutes,
                    "recipe_categories": facts.categories,
                    "recipe_attribution": facts.attribution,
                    "recipe_source_url": AnyHttpUrl(page.url),
                }
            )
            extracted = extracted.model_copy(
                update={
                    "intents": [
                        updated_intent if item is recipe_intents[0] else item
                        for item in extracted.intents
                    ]
                }
            )
        known_user_sequences = {message.seq for message in recent if message.role == "user"}
        extracted = extracted.model_copy(
            update={
                "references": [
                    candidate
                    for candidate in extracted.references
                    if candidate.target_seq in known_user_sequences
                ]
            }
        )
        result, error = _checked_reply(turn, extracted)
        temporal: list[Resolution | None] = []
        if error is None and extracted.mode == "propose":
            temporal, error = _time_proposals(turn, extracted)
            if error:
                russian = bool(search(r"[А-Яа-яЁё]", turn.text))
                if error == "date_without_action":
                    question = (
                        "Что вы хотите сделать в это время?"
                        if russian
                        else "What would you like to do about that time?"
                    )
                elif any(
                    item and item.problem in {"ambiguous_time", "offset_mismatch"}
                    for item in temporal
                ):
                    question = (
                        "Укажите дату и время со смещением UTC, например UTC+01:00."
                        if russian
                        else "Please include the date, time, and UTC offset."
                    )
                elif any(item and item.problem == "ambiguous_date" for item in temporal):
                    question = (
                        "Уточните, пожалуйста, дату поездки."
                        if russian
                        else "Could you clarify the date?"
                    )
                else:
                    question = (
                        "Укажите дату и время в одном сообщении, пожалуйста."
                        if russian
                        else "Could you include both the date and time in one message?"
                    )
                result = AssistantReply(question, asks=True)
        record = {
            **metadata,
            "disposition": extracted.mode if not error else "clarify",
            "output": extracted.model_dump(mode="json") if not error else None,
            "validation_error": error,
            "temporal": [to_jsonable_python(asdict(item)) if item else None for item in temporal],
        }
        needs_review = result.asks or extracted.mode == "propose"
        share_request = None
        if not error and len(extracted.intents) == 1:
            intent = extracted.intents[0]
            if intent.intent == "capture.share":
                russian = bool(search(r"[А-Яа-яЁё]", turn.text))
                if intent.referenced_seq is not None:
                    share_request = ShareRequest(intent.referenced_seq, "ru" if russian else "en")
                result = AssistantReply(
                    "Заметка не опубликована." if russian else "The note has not been shared."
                )
        proposed_intents = (
            tuple(extracted.intents) if not error and extracted.mode == "propose" else ()
        )
        return ProcessingResult(
            "needs_review" if needs_review else "processed",
            record,
            transcript,
            result,
            share_request,
            proposed_intents,
            tuple(temporal),
        )


def _time_proposals(
    turn: TurnInput, output: Extraction
) -> tuple[list[Resolution | None], str | None]:
    try:
        if turn.reply_to is None:
            only_date = resolve(turn.text.strip(" .!?"), now=turn.now, timezone=turn.timezone)
            if only_date.kind != "unresolved" or only_date.problem != "unsupported":
                return [only_date], "date_without_action"
        resolved: list[Resolution | None] = []
        needs_clarification = False
        exact_phrases = {item.temporal_phrase for item in output.intents if item.temporal_phrase}
        remaining = turn.text
        adjacent_alternative = False
        for quoted in sorted(exact_phrases, key=len, reverse=True):
            before, match, after = remaining.partition(quoted)
            if match:
                adjacent_alternative |= bool(
                    ALTERNATIVE_BEFORE.search(before) or ALTERNATIVE_AFTER.match(after)
                )
                remaining = f"{before} {after}"
        series_phrase = bool(SERIES_WORDS.search(turn.text))
        supported_recurrence = bool(output.intents) and all(
            item.intent == "reminder.create" and item.recurrence_frequency is not None
            for item in output.intents
        )
        competing_time = bool(
            EXTRA_TIME.search(remaining)
            or adjacent_alternative
            or (series_phrase and not supported_recurrence)
        )
        for intent in output.intents:
            phrase = intent.temporal_phrase
            if phrase is None:
                resolved.append(None)
                if intent.intent in NEEDS_EXACT_TIME:
                    needs_clarification = True
                continue
            if phrase not in turn.text:
                return [], "unquoted_time"
            value = resolve(phrase, now=turn.now, timezone=turn.timezone)
            resolved.append(value)
            if intent.intent in NEEDS_EXACT_TIME and (value.kind != "instant" or competing_time):
                needs_clarification = True
            if intent.intent in TIMED_INTENTS and value.kind in {"unresolved", "vague"}:
                needs_clarification = True
        return resolved, "ambiguous_time" if needs_clarification else None
    except ZoneInfoNotFoundError:
        return [], "invalid_timezone"


def _checked_reply(turn: TurnInput, output: Extraction) -> tuple[AssistantReply, str | None]:
    known = {row.seq for row in turn.recent if row.role == "user"}
    options = tuple(option.strip() for option in output.options)
    invalid_source_phrase = any(intent.source_phrase not in turn.text for intent in output.intents)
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
    if invalid_reference or invalid_source_phrase or malformed:
        prompt = (
            "Уточните, пожалуйста, что именно вы имеете в виду."
            if search(r"[А-Яа-яЁё]", turn.text)
            else "Could you clarify what you mean?"
        )
        return AssistantReply(prompt, asks=True), (
            "invalid_reference"
            if invalid_reference
            else "unquoted_source_phrase"
            if invalid_source_phrase
            else "invalid_extraction_shape"
        )
    return AssistantReply(
        output.reply.strip(),
        asks=output.mode == "clarify",
        options=options,
        supersedes_seq=output.target_seq,
    ), None
