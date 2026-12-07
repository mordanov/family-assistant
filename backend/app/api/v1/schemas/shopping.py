from datetime import datetime
from decimal import Decimal
from typing import Annotated, Literal
from uuid import UUID

from pydantic import Field, StringConstraints, model_validator

from app.api.v1.schemas.common import ApiModel, Page, RecordRef

ShoppingName = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=160)
]
ShoppingUnit = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=32)]
ShoppingStatus = Literal["active", "purchased", "removed"]
UnitConflictChoice = Literal["use_existing_unit", "keep_separate"]


class ShoppingItemCreate(ApiModel):
    name: ShoppingName
    quantity: Decimal = Field(default=Decimal("1"), gt=0, max_digits=12, decimal_places=3)
    unit: ShoppingUnit | None = None
    category: ShoppingName | None = None
    source_capture_id: UUID | None = None
    unit_conflict_choice: UnitConflictChoice | None = None
    existing_item_id: UUID | None = None

    @model_validator(mode="after")
    def _unit_choice_is_complete(self) -> "ShoppingItemCreate":
        if self.unit_conflict_choice == "use_existing_unit" and self.existing_item_id is None:
            raise ValueError("existing_item_id is required when using an existing unit")
        if self.unit_conflict_choice != "use_existing_unit" and self.existing_item_id is not None:
            raise ValueError("existing_item_id is only valid when using an existing unit")
        return self


class ShoppingItemPatch(ApiModel):
    name: ShoppingName | None = None
    quantity: Decimal | None = Field(default=None, gt=0, max_digits=12, decimal_places=3)
    unit: ShoppingUnit | None = None
    category: ShoppingName | None = None

    @model_validator(mode="after")
    def _has_changes(self) -> "ShoppingItemPatch":
        if not self.model_fields_set:
            raise ValueError("at least one field must be provided")
        if any(
            field in self.model_fields_set and getattr(self, field) is None
            for field in ("name", "quantity")
        ):
            raise ValueError("name and quantity cannot be null")
        return self


class ShoppingItem(ApiModel):
    id: UUID
    name: str
    quantity: Decimal
    unit: str | None
    category: str | None
    status: ShoppingStatus
    visibility: Literal["family"]
    source_capture: RecordRef | None
    added_by: UUID
    created_at: datetime
    updated_at: datetime


class ShoppingList(Page[ShoppingItem]):
    id: UUID
    name: str
