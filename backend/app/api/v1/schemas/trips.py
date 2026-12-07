from datetime import date, datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import Field, StringConstraints, model_validator

from app.api.v1.schemas.common import ApiModel, RecordRef, Visibility
from app.api.v1.schemas.member import FamilyMember

TripText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
PreparationStatus = Literal["needed", "packed"]


class PreparationItemCreate(ApiModel):
    name: TripText


class PreparationItemPatch(ApiModel):
    status: PreparationStatus


class PreparationItem(ApiModel):
    id: UUID
    name: str
    status: PreparationStatus


class TripCreate(ApiModel):
    destination: TripText
    start_date: date | None = None
    end_date: date | None = None
    visibility: Visibility = "family"
    participant_ids: list[UUID] = Field(default_factory=list, max_length=20)
    preparation_items: list[PreparationItemCreate] = Field(default_factory=list, max_length=100)
    idea_ids: list[UUID] = Field(default_factory=list, max_length=20)
    task_ids: list[UUID] = Field(default_factory=list, max_length=20)
    source_capture_ids: list[UUID] = Field(default_factory=list, max_length=20)

    @model_validator(mode="after")
    def _dates_are_ordered(self) -> "TripCreate":
        if (
            self.start_date is not None
            and self.end_date is not None
            and self.end_date < self.start_date
        ):
            raise ValueError("end_date must not precede start_date")
        return self


class TripPatch(ApiModel):
    destination: TripText | None = None
    start_date: date | None = None
    end_date: date | None = None
    visibility: Visibility | None = None
    participant_ids: list[UUID] | None = Field(default=None, max_length=20)
    preparation_items: list[PreparationItemCreate] | None = Field(default=None, max_length=100)
    idea_ids: list[UUID] | None = Field(default=None, max_length=20)
    task_ids: list[UUID] | None = Field(default=None, max_length=20)
    source_capture_ids: list[UUID] | None = Field(default=None, max_length=20)

    @model_validator(mode="after")
    def _changes_are_valid(self) -> "TripPatch":
        if not self.model_fields_set:
            raise ValueError("at least one field must be provided")
        for field in ("destination", "visibility"):
            if field in self.model_fields_set and getattr(self, field) is None:
                raise ValueError(f"{field} cannot be null")
        if (
            self.start_date is not None
            and self.end_date is not None
            and self.end_date < self.start_date
        ):
            raise ValueError("end_date must not precede start_date")
        return self


class TripDateChange(ApiModel):
    id: UUID
    old_start_date: date | None
    old_end_date: date | None
    new_start_date: date | None
    new_end_date: date | None
    changed_by: UUID
    changed_at: datetime


class Trip(ApiModel):
    id: UUID
    destination: str
    start_date: date | None
    end_date: date | None
    visibility: Visibility
    participants: list[FamilyMember]
    preparation_items: list[PreparationItem]
    ideas: list[RecordRef]
    tasks: list[RecordRef]
    source_captures: list[RecordRef]
    created_at: datetime
    updated_at: datetime
