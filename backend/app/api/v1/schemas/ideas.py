from datetime import datetime
from typing import Annotated
from uuid import UUID

from pydantic import Field, StringConstraints, model_validator

from app.api.v1.schemas.common import ApiModel, RecordRef, Visibility

Title = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
Description = Annotated[str, StringConstraints(strip_whitespace=True, max_length=4_000)]
Tag = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=64)]


class IdeaCreate(ApiModel):
    title: Title
    description: Description | None = None
    visibility: Visibility = "family"
    tags: list[Tag] = Field(default_factory=list, max_length=20)
    source_capture_ids: list[UUID] = Field(default_factory=list, max_length=20)
    trip_ids: list[UUID] = Field(default_factory=list, max_length=20)
    task_ids: list[UUID] = Field(default_factory=list, max_length=20)


class IdeaPatch(ApiModel):
    title: Title | None = None
    description: Description | None = None
    visibility: Visibility | None = None
    tags: list[Tag] | None = Field(default=None, max_length=20)
    source_capture_ids: list[UUID] | None = Field(default=None, max_length=20)
    trip_ids: list[UUID] | None = Field(default=None, max_length=20)
    task_ids: list[UUID] | None = Field(default=None, max_length=20)

    @model_validator(mode="after")
    def _has_changes(self) -> "IdeaPatch":
        if not self.model_fields_set:
            raise ValueError("at least one field must be provided")
        for field in ("title", "visibility"):
            if field in self.model_fields_set and getattr(self, field) is None:
                raise ValueError(f"{field} cannot be null")
        return self


class Idea(ApiModel):
    id: UUID
    title: str
    description: str | None
    visibility: Visibility
    tags: list[str]
    source_captures: list[RecordRef]
    trips: list[RecordRef]
    tasks: list[RecordRef]
    created_at: datetime
    updated_at: datetime
