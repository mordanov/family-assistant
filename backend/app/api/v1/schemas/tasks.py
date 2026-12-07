from datetime import date, datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import Field, StringConstraints, model_validator

from app.api.v1.schemas.common import ApiModel, RecordRef, Visibility

TaskText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
TaskDescription = Annotated[str, StringConstraints(strip_whitespace=True, max_length=4_000)]
TaskStatus = Literal["open", "in_progress", "completed", "cancelled"]
TaskPriority = Literal["low", "normal", "high"]
TaskTopic = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=64)]


class TaskAssignmentConfirmation(ApiModel):
    task_title: TaskText
    assignee_id: UUID


class TaskCreate(ApiModel):
    title: TaskText
    description: TaskDescription | None = None
    due_date: date | None = None
    due_at: datetime | None = None
    due_timezone: str | None = Field(default=None, max_length=64)
    temporal_phrase: str | None = Field(default=None, max_length=256)
    temporal_resolution_version: str | None = Field(default=None, max_length=64)
    priority: TaskPriority = "normal"
    visibility: Visibility = "private"
    assignee_id: UUID | None = None
    assignment_confirmation: TaskAssignmentConfirmation | None = None
    source_capture_ids: list[UUID] = Field(default_factory=list, max_length=20)
    topics: list[TaskTopic] = Field(default_factory=list, max_length=20)
    idea_ids: list[UUID] = Field(default_factory=list, max_length=20)
    trip_ids: list[UUID] = Field(default_factory=list, max_length=20)

    @model_validator(mode="after")
    def _due_date_is_valid(self) -> "TaskCreate":
        if self.due_at is not None and (self.due_at.tzinfo is None or self.due_timezone is None):
            raise ValueError("due_at requires a timezone-aware instant and due_timezone")
        if self.due_at is None and self.temporal_phrase is not None:
            raise ValueError("temporal_phrase requires a resolved due_at")
        return self


class TaskPatch(ApiModel):
    title: TaskText | None = None
    description: TaskDescription | None = None
    due_date: date | None = None
    due_at: datetime | None = None
    due_timezone: str | None = Field(default=None, max_length=64)
    temporal_phrase: str | None = Field(default=None, max_length=256)
    temporal_resolution_version: str | None = Field(default=None, max_length=64)
    priority: TaskPriority | None = None
    visibility: Visibility | None = None
    assignee_id: UUID | None = None
    assignment_confirmation: TaskAssignmentConfirmation | None = None
    source_capture_ids: list[UUID] | None = Field(default=None, max_length=20)
    topics: list[TaskTopic] | None = Field(default=None, max_length=20)
    idea_ids: list[UUID] | None = Field(default=None, max_length=20)
    trip_ids: list[UUID] | None = Field(default=None, max_length=20)
    status: TaskStatus | None = None

    @model_validator(mode="after")
    def _changes_are_valid(self) -> "TaskPatch":
        if not self.model_fields_set:
            raise ValueError("at least one field must be provided")
        for field in ("title", "priority", "visibility", "status"):
            if field in self.model_fields_set and getattr(self, field) is None:
                raise ValueError(f"{field} cannot be null")
        if self.due_at is not None and (self.due_at.tzinfo is None or self.due_timezone is None):
            raise ValueError("due_at requires a timezone-aware instant and due_timezone")
        if self.due_at is None and self.temporal_phrase is not None:
            raise ValueError("temporal_phrase requires a resolved due_at")
        return self


class Task(ApiModel):
    id: UUID
    can_edit: bool
    can_update_status: bool
    title: str
    description: str | None
    due_date: date | None
    due_at: datetime | None
    due_timezone: str | None
    temporal_phrase: str | None
    temporal_resolution_version: str | None
    priority: TaskPriority
    visibility: Visibility
    assignee_id: UUID | None
    status: TaskStatus
    source_captures: list[RecordRef]
    topics: list[str]
    ideas: list[RecordRef]
    trips: list[RecordRef]
    created_at: datetime
    updated_at: datetime
