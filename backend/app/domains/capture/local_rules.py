import re
from typing import Literal
from zoneinfo import ZoneInfoNotFoundError

from app.core.clock import utcnow
from app.domains.capture.assistant_types import AssistantReply, ProposedIntent
from app.domains.capture.processing import CaptureWork, ProcessingResult
from app.domains.temporal import resolve

TASK = r"(?:создай задачу|create task)"
REMINDER = r"(?:напомни мне|remind me)"
MULTIPLE = re.compile(rf"[\s;.!?]+(?:{TASK}|{REMINDER})(?=[\s:]|$)", re.IGNORECASE)


def _reply(text: str, *, asks: bool = False) -> ProcessingResult:
    return ProcessingResult(
        "needs_review" if asks else "processed",
        {"disposition": "clarify" if asks else "local_receipt"},
        reply=AssistantReply(text, asks=asks),
    )


async def process_local_command(work: CaptureWork) -> ProcessingResult:
    text = (work.original.text or "").strip()
    russian = bool(re.search(r"[А-Яа-яЁё]", text))
    locale: Literal["en", "ru"] = "ru" if russian else "en"
    if work.original.attachments or work.original.url or re.search(r"https?://", text, re.I):
        return _reply(
            "Сообщение сохранено. Для действия отправьте команду текстом, без ссылки или вложения."
            if russian
            else "Message saved. Send a text command without a link or attachment to take action."
        )
    if "\n" in text or ";" in text or MULTIPLE.search(text):
        return _reply(
            "Сообщение сохранено. Отправьте одну команду за раз."
            if russian
            else "Message saved. Send one command at a time."
        )
    if task := re.fullmatch(rf"{TASK}\s*:\s*(.*)", text, re.IGNORECASE):
        title = task[1].strip()
        if 1 <= len(title) <= 200:
            return ProcessingResult(
                "needs_review",
                {"disposition": "propose"},
                reply=AssistantReply("Подтвердите задачу." if russian else "Confirm the task."),
                private_task=(title, locale),
            )
    if re.match(rf"{TASK}(?:\s|:|$)", text, re.IGNORECASE):
        return _reply(
            "Укажите название (до 200 символов): «Создай задачу: Купить молоко»."
            if russian
            else "Include a title (up to 200 characters): “Create task: Buy milk”.",
            asks=True,
        )
    if re.match(rf"{REMINDER}(?:\s|:|$)", text, re.IGNORECASE):
        if len(text) <= 500 and (
            match := re.fullmatch(rf"{REMINDER}\s+(.+?)\s*:\s+(.*)", text, re.IGNORECASE)
        ):
            phrase, title = match[1].strip(), match[2].strip()
            now = utcnow()
            try:
                timing = resolve(phrase, now=work.received_at or now, timezone=work.timezone)
            except (ValueError, ZoneInfoNotFoundError):
                timing = None
            if (
                1 <= len(title) <= 200
                and len(phrase) <= 256
                and timing is not None
                and timing.instant is not None
                and timing.instant > now
            ):
                return ProcessingResult(
                    "needs_review",
                    {"disposition": "propose"},
                    reply=AssistantReply(
                        "Подтвердите напоминание." if russian else "Confirm the reminder."
                    ),
                    proposed_intents=(
                        ProposedIntent(
                            intent="reminder.create",
                            subject=title,
                            source_phrase=text,
                            detail=None,
                            confidence=1,
                            referenced_seq=None,
                            temporal_phrase=phrase,
                            recipient_type="member",
                        ),
                    ),
                    temporal_resolutions=(timing,),
                )
        return _reply(
            "Укажите название и однозначные будущие дату и время: "
            "«Напомни мне завтра в 09:00: Купить молоко». При необходимости добавьте смещение UTC."
            if russian
            else "Include a title and an unambiguous future date and time: "
            "“Remind me tomorrow at 09:00: Buy milk”. Include a UTC offset if needed.",
            asks=True,
        )
    return _reply(
        "Сообщение сохранено. Действие не выполнено. "
        "Сейчас поддерживаются только личные задачи и разовые напоминания."
        if russian
        else "Message saved. No action was taken. "
        "Only private tasks and one-time reminders are supported."
    )
