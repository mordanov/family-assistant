from typing import Literal
from uuid import UUID

from pydantic import AnyHttpUrl, BaseModel, ConfigDict, Field

from app.core.errors import ErrorCode


class ApiModel(BaseModel):
    """Base for every wire model: unknown fields are rejected in both directions."""

    model_config = ConfigDict(extra="forbid")


class ErrorDetail(ApiModel):
    loc: list[str | int]
    msg: str


class ErrorBody(ApiModel):
    code: ErrorCode
    message: str = Field(description="English, for logs and diagnostics; clients localize by code.")
    request_id: str | None
    details: list[ErrorDetail] | None = None


class ErrorEnvelope(ApiModel):
    error: ErrorBody


class Page[T](ApiModel):
    items: list[T]
    next_cursor: str | None = Field(description="Opaque; null on the last page.")


Visibility = Literal["family", "private"]

RecordType = Literal[
    "idea",
    "task",
    "shopping_item",
    "trip",
    "recipe",
    "movie",
    "calendar_event",
    "reminder",
    "capture",
]


class RecordRef(ApiModel):
    """A permission-checked pointer to a record the caller is allowed to see."""

    type: RecordType
    id: UUID
    title: str
    url: AnyHttpUrl | None = Field(
        default=None, description="Canonical external link (Movies, Kitchen, Google), if any."
    )


ERROR_RESPONSES: dict[int | str, dict[str, object]] = {
    status: {"model": ErrorEnvelope} for status in (400, 401, 403, 404, 409, 422, 429, 501, 503)
}
