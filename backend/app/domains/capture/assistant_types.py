from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Annotated, Literal, Protocol

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

PROMPT_VERSION = "assistant-extraction-v4"
REGISTRY_VERSION = "family-intents-v2"
IntentName = Literal[
    "idea.create",
    "task.create",
    "task.complete",
    "knowledge.search",
    "knowledge.summarize",
    "calendar.create",
    "calendar.reschedule",
    "calendar.cancel",
    "movie.add",
    "recipe.save",
    "shopping.add",
    "shopping.complete",
    "trip.create",
    "reminder.create",
    "capture.share",
]


class ProposedIntent(BaseModel):
    model_config = ConfigDict(
        extra="forbid", hide_input_in_errors=True, json_schema_serialization_defaults_required=True
    )
    intent: IntentName
    subject: str = Field(min_length=1, max_length=400)
    detail: str | None = Field(max_length=2_000)
    confidence: float = Field(ge=0, le=1)
    referenced_seq: int | None = Field(ge=1)
    temporal_phrase: str | None = Field(default=None, min_length=1, max_length=256)


class ReferenceCandidate(BaseModel):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)
    target_seq: int = Field(ge=1)
    relation_type: Literal["related_to", "part_of", "follows"]
    rationale: str = Field(min_length=1, max_length=300)
    confidence: float = Field(ge=0, le=1)


Topic = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=64)]


class Extraction(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
        hide_input_in_errors=True,
        json_schema_serialization_defaults_required=True,
    )
    mode: Literal["discussion", "propose", "clarify", "correct", "retract"]
    reply: str = Field(min_length=1, max_length=1_500)
    options: list[str] = Field(max_length=5)
    intents: list[ProposedIntent] = Field(max_length=8)
    target_seq: int | None = Field(ge=1)
    topics: list[Topic] = Field(default_factory=list, max_length=8)
    references: list[ReferenceCandidate] = Field(default_factory=list, max_length=8)

    @model_validator(mode="after")
    def _topics_are_unique(self) -> "Extraction":
        if len({topic.casefold() for topic in self.topics}) != len(self.topics):
            raise ValueError("topics must be unique")
        return self


@dataclass(frozen=True, slots=True)
class RecentMessage:
    seq: int
    role: str
    text: str


@dataclass(frozen=True, slots=True)
class TurnInput:
    text: str
    recent: tuple[RecentMessage, ...]
    reply_to: str | None
    now: datetime
    timezone: str


@dataclass(frozen=True, slots=True)
class AssistantReply:
    text: str
    asks: bool = False
    options: tuple[str, ...] = ()
    supersedes_seq: int | None = None


class ProviderFailure(Exception):
    def __init__(
        self,
        code: Literal[
            "transcription_unavailable",
            "transcription_invalid",
            "extraction_unavailable",
            "extraction_invalid",
            "audio_missing",
            "audio_too_large",
            "provider_not_configured",
        ],
        *,
        retry_now: bool = True,
    ) -> None:
        self.code = code
        self.retry_now = retry_now
        super().__init__(code)


class AIProvider(Protocol):
    async def transcribe(self, file: Path) -> str: ...
    async def extract(self, turn: TurnInput) -> Extraction: ...
