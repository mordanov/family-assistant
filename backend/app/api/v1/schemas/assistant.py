from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import (
    AfterValidator,
    AnyHttpUrl,
    AwareDatetime,
    Field,
    StringConstraints,
    model_validator,
)

from app.api.v1.schemas.common import ApiModel, RecordRef, Visibility

CaptureSource = Literal["chat_text", "chat_voice", "share_text", "share_url", "share_file"]
CaptureStatus = Literal["received", "processing", "processed", "needs_review", "failed"]
AttachmentKind = Literal["audio", "image", "file"]


def _validate_original_url(value: str) -> str:
    AnyHttpUrl(value)
    return value


OriginalUrl = Annotated[
    str,
    Field(min_length=1, max_length=2083, json_schema_extra={"format": "uri"}),
    AfterValidator(_validate_original_url),
]


class Attachment(ApiModel):
    id: UUID
    kind: AttachmentKind
    media_type: str
    size_bytes: int = Field(ge=0)
    duration_ms: int | None = Field(default=None, ge=0)
    created_at: datetime


class CaptureCreate(ApiModel):
    source: CaptureSource
    text: Annotated[str, StringConstraints(max_length=20_000)] | None = None
    url: OriginalUrl | None = None
    attachment_ids: list[UUID] = Field(default_factory=list, max_length=10)
    conversation_id: UUID | None = Field(
        default=None, description="Omit to post into the member's current conversation."
    )
    visibility: Visibility | None = Field(
        default=None, description="Only when the member chose explicitly; otherwise policy decides."
    )
    client_created_at: AwareDatetime = Field(
        description="When the member captured it on the device."
    )

    @model_validator(mode="after")
    def _has_content(self) -> "CaptureCreate":
        if not (self.text and self.text.strip()) and self.url is None and not self.attachment_ids:
            raise ValueError("a capture needs text, url or attachments")
        return self


class CaptureOriginal(ApiModel):
    """Exactly what the member sent. Never rewritten; corrections live elsewhere."""

    text: str | None
    url: OriginalUrl | None
    attachments: list[Attachment]


class Failure(ApiModel):
    code: str = Field(description="ErrorCode value or a provider-specific failure code.")
    message: str
    retryable: bool


class Capture(ApiModel):
    id: UUID
    conversation_id: UUID | None = Field(description="Only returned to the conversation owner.")
    source: CaptureSource
    original: CaptureOriginal
    transcript: str | None = None
    status: CaptureStatus
    visibility: Visibility
    failure: Failure | None = None
    client_created_at: datetime
    created_at: datetime
    updated_at: datetime


class CapturePatch(ApiModel):
    """The only member-editable capture property. Original content is immutable."""

    visibility: Visibility


SearchQuery = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)]


class SearchRequest(ApiModel):
    q: SearchQuery
    created_after: AwareDatetime | None = None
    created_before: AwareDatetime | None = None
    status: CaptureStatus | None = None
    limit: int = Field(default=20, ge=1, le=100)
    cursor: Annotated[str, StringConstraints(max_length=2_048)] | None = None

    @model_validator(mode="after")
    def _date_range_is_ordered(self) -> "SearchRequest":
        if (
            self.created_after is not None
            and self.created_before is not None
            and self.created_before <= self.created_after
        ):
            raise ValueError("created_before must be later than created_after")
        return self


class SearchHit(ApiModel):
    capture_id: UUID
    title: str
    snippet: str
    score: float = Field(ge=0, le=1)
    created_at: datetime
    record: RecordRef
    related: list[RecordRef] = Field(default_factory=list)


class RelationshipSuggestion(ApiModel):
    id: UUID
    source: RecordRef
    target: RecordRef
    relation_type: Literal["related_to", "part_of", "follows"]
    rationale: str
    confidence: float = Field(ge=0, le=1)
    provenance: Literal["ai_inferred", "user_stated"]
    model: str
    prompt_version: str
    status: Literal["pending", "accepted", "rejected", "expired"]
    source_seq: int = Field(ge=1)
    target_seq: int = Field(ge=1)
    created_at: datetime
    resolved_at: datetime | None = None


class RelationshipResolveRequest(ApiModel):
    decision: Literal["accept", "reject"]


class Conversation(ApiModel):
    id: UUID
    started_at: datetime
    last_message_at: datetime | None
    last_seq: int = Field(ge=0)


# --- Results: what the assistant did --------------------------------------------------------


class SavedResult(ApiModel):
    type: Literal["saved"]
    intent: str
    summary: str
    record: RecordRef
    visibility: Visibility
    undo_available: bool


class AlreadyExistsResult(ApiModel):
    type: Literal["already_exists"]
    intent: str
    summary: str
    record: RecordRef


class DoneResult(ApiModel):
    type: Literal["done"]
    intent: str
    summary: str
    record: RecordRef | None = None
    undo_available: bool


class AnswerResult(ApiModel):
    type: Literal["answer"]
    summary: str
    citations: list[RecordRef]


class FailedResult(ApiModel):
    type: Literal["failed"]
    intent: str | None
    summary: str
    failure: Failure


ActionResult = Annotated[
    SavedResult | AlreadyExistsResult | DoneResult | AnswerResult | FailedResult,
    Field(discriminator="type"),
]


# --- Pending interactions --------------------------------------------------------------------

InteractionType = Literal["clarification", "choice", "confirmation"]
InteractionStatus = Literal["pending", "resolved", "expired", "cancelled"]


class InteractionOption(ApiModel):
    id: str
    label: str
    description: str | None = None


class ActionDetail(ApiModel):
    label: str
    value: str


class ProposedAction(ApiModel):
    intent: str
    summary: str = Field(description="Exact action and consequences shown to the member.")
    details: list[ActionDetail]
    action_digest: str = Field(
        description="Fingerprint of the exact action; confirming requires echoing it."
    )


class Resolution(ApiModel):
    type: Literal["confirmed", "rejected", "chosen", "answered"]
    option_id: str | None = None
    resolved_at: datetime
    action_result: ActionResult | None = None


class Interaction(ApiModel):
    id: UUID
    conversation_id: UUID
    type: InteractionType
    status: InteractionStatus
    prompt: str
    options: list[InteractionOption] = Field(default_factory=list)
    proposed_action: ProposedAction | None = None
    resolution: Resolution | None = None
    created_at: datetime
    expires_at: datetime

    @model_validator(mode="after")
    def _shape_matches_type(self) -> "Interaction":
        if self.type == "choice" and not self.options:
            raise ValueError("a choice needs options")
        if self.type == "confirmation" and self.proposed_action is None:
            raise ValueError("a confirmation needs proposed_action")
        return self


class ConfirmResolve(ApiModel):
    type: Literal["confirm"]
    action_digest: str


class RejectResolve(ApiModel):
    type: Literal["reject"]


class ChooseResolve(ApiModel):
    type: Literal["choose"]
    option_id: str


class AnswerResolve(ApiModel):
    type: Literal["answer"]
    text: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=4_000)]


ResolveRequest = Annotated[
    ConfirmResolve | RejectResolve | ChooseResolve | AnswerResolve,
    Field(discriminator="type"),
]


# --- Conversation messages -------------------------------------------------------------------


class Message(ApiModel):
    id: UUID
    conversation_id: UUID
    seq: int = Field(ge=1, description="Monotonic per conversation; use after_seq to catch up.")
    role: Literal["user", "assistant"]
    created_at: datetime
    text: str | None
    capture_id: UUID | None = Field(
        default=None, description="user: the capture; assistant: the capture it answers."
    )
    results: list[ActionResult] = Field(default_factory=list)
    interaction: Interaction | None = Field(
        default=None, description="Current state of the interaction this message asks for."
    )


# --- Actions ---------------------------------------------------------------------------------

ActionStatus = Literal[
    "awaiting_confirmation", "executing", "succeeded", "failed", "rejected", "cancelled"
]


class ActionRecord(ApiModel):
    id: UUID
    intent: str
    summary: str
    status: ActionStatus
    interaction_id: UUID | None
    result: ActionResult | None
    created_at: datetime
    updated_at: datetime


# --- Integrations ----------------------------------------------------------------------------


class IntegrationStatus(ApiModel):
    """Status only; tokens and secrets never leave the backend."""

    provider: Literal["google", "movies", "kitchen"]
    scope: Literal["user", "family"]
    status: Literal["not_configured", "disconnected", "connected", "needs_reauth", "error"]
    account_label: str | None = None
    connected_at: datetime | None = None
