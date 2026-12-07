from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from pathlib import Path
from typing import Annotated, Literal, Protocol

from pydantic import AnyHttpUrl, BaseModel, ConfigDict, Field, StringConstraints, model_validator

from app.domains.recipes.contracts import Ingredient

PROMPT_VERSION = "assistant-extraction-v7"
REGISTRY_VERSION = "family-intents-v5"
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
Topic = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=64)]
IntentText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
IntentUnit = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=32)]
IntentCategory = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=160)
]


class ProposedIntent(BaseModel):
    model_config = ConfigDict(
        extra="forbid", hide_input_in_errors=True, json_schema_serialization_defaults_required=True
    )

    model_config = ConfigDict(
        extra="forbid", hide_input_in_errors=True, json_schema_serialization_defaults_required=True
    )
    intent: IntentName
    subject: str = Field(min_length=1, max_length=400)
    source_phrase: str = Field(min_length=1, max_length=500)
    detail: str | None = Field(max_length=2_000)
    confidence: float = Field(ge=0, le=1)
    referenced_seq: int | None = Field(ge=1)
    temporal_phrase: str | None = Field(default=None, min_length=1, max_length=256)
    visibility: Literal["private", "family"] | None = None
    trip_reference: IntentText | None = None
    destination: IntentText | None = None
    participant_names: list[IntentText] | None = Field(default=None, max_length=20)
    priority: Literal["low", "normal", "high"] | None = None
    assignee_name: IntentText | None = None
    recipient_type: Literal["family", "member"] | None = None
    recurrence_frequency: Literal["daily", "weekly"] | None = None
    recurrence_weekdays: list[int] | None = Field(default=None, max_length=7)
    recipe_ingredients: list[Ingredient] | None = Field(default=None, max_length=100)
    recipe_instructions: list[str] | None = Field(default=None, max_length=100)
    recipe_prep_minutes: int | None = Field(default=None, ge=0, le=1440)
    recipe_cook_minutes: int | None = Field(default=None, ge=0, le=1440)
    recipe_categories: list[IntentCategory] | None = Field(default=None, max_length=30)
    recipe_attribution: str | None = Field(default=None, max_length=500)
    recipe_source_url: AnyHttpUrl | None = None
    target: IntentText | None = None
    quantity: Decimal | None = Field(default=None, gt=0, max_digits=12, decimal_places=3)
    unit: IntentUnit | None = None
    category: IntentCategory | None = None

    @model_validator(mode="after")
    def _fields_match_intent(self) -> "ProposedIntent":
        if not self.source_phrase.strip():
            raise ValueError("source_phrase must contain non-whitespace text")
        allowed = {
            "idea.create": {"visibility", "trip_reference"},
            "trip.create": {"visibility", "destination", "participant_names"},
            "task.create": {"visibility", "priority", "assignee_name"},
            "reminder.create": {
                "recipient_type",
                "recurrence_frequency",
                "recurrence_weekdays",
            },
            "recipe.save": {
                "visibility",
                "recipe_ingredients",
                "recipe_instructions",
                "recipe_prep_minutes",
                "recipe_cook_minutes",
                "recipe_categories",
                "recipe_attribution",
                "recipe_source_url",
            },
            "task.complete": {"target"},
            "shopping.add": {"quantity", "unit", "category"},
            "shopping.complete": {"target"},
        }.get(self.intent, set())
        fields = (
            "visibility",
            "trip_reference",
            "destination",
            "participant_names",
            "priority",
            "assignee_name",
            "recipient_type",
            "recurrence_frequency",
            "recurrence_weekdays",
            "recipe_ingredients",
            "recipe_instructions",
            "recipe_prep_minutes",
            "recipe_cook_minutes",
            "recipe_categories",
            "recipe_attribution",
            "recipe_source_url",
            "target",
            "quantity",
            "unit",
            "category",
        )
        irrelevant = [
            name for name in fields if getattr(self, name) is not None and name not in allowed
        ]
        if irrelevant:
            raise ValueError(f"fields are not valid for {self.intent}: {', '.join(irrelevant)}")
        if self.intent == "reminder.create":
            if self.recurrence_frequency == "daily" and self.recurrence_weekdays:
                raise ValueError("daily recurrence does not accept weekdays")
            if self.recurrence_frequency == "weekly" and (
                not self.recurrence_weekdays
                or len(set(self.recurrence_weekdays)) != len(self.recurrence_weekdays)
                or any(day not in range(1, 8) for day in self.recurrence_weekdays)
            ):
                raise ValueError("weekly recurrence requires unique weekdays from 1 to 7")
            if self.recurrence_frequency is None and self.recurrence_weekdays:
                raise ValueError("recurrence weekdays require a recurrence frequency")
        return self


class ReferenceCandidate(BaseModel):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)
    target_seq: int = Field(ge=1)
    relation_type: Literal["related_to", "part_of", "follows"]
    rationale: str = Field(min_length=1, max_length=300)
    confidence: float = Field(ge=0, le=1)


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
