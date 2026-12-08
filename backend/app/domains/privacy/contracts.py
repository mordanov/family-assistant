from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import Field

from app.api.v1.schemas.common import ApiModel

PrivacyOperation = Literal["export", "delete"]
PrivacyScope = Literal["user", "family"]
PartnerDataProvider = Literal["kitchen", "movies", "google_calendar"]


class PrivacyRequestCreate(ApiModel):
    operation: PrivacyOperation
    scope: PrivacyScope = "user"


class PrivacyRequestConfirm(ApiModel):
    action_digest: str = Field(pattern=r"^[0-9a-f]{64}$")


class PrivacyRequestView(ApiModel):
    id: UUID
    operation: PrivacyOperation
    scope: PrivacyScope
    status: Literal[
        "awaiting_confirmation", "pending", "processing", "completed", "expired", "failed"
    ]
    action_digest: str | None
    failure_code: str | None
    partner_data_remaining: list[PartnerDataProvider] = Field(default_factory=list)
    created_at: datetime
    completed_at: datetime | None


class PrivacyUsage(ApiModel):
    user_bytes: int
    user_budget_bytes: int
    family_bytes: int
    family_budget_bytes: int
