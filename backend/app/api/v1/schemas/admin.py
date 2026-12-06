from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import Field, StringConstraints

from app.api.v1.schemas.common import ApiModel
from app.api.v1.schemas.member import DeviceInfo, DisplayName, EnrollmentCode

AccountStatus = Literal["active", "disabled"]


class AdminLoginRequest(ApiModel):
    username: Annotated[str, StringConstraints(min_length=1, max_length=64)]
    password: Annotated[str, StringConstraints(min_length=1, max_length=256)]


class AdminMe(ApiModel):
    admin_id: UUID
    username: str
    csrf_token: str = Field(description="Send as X-CSRF-Token on every admin mutation.")


class PendingEnrollment(ApiModel):
    """What the administrator sees; never contains the code or polling token."""

    request_id: UUID
    display_name: str
    device: DeviceInfo
    created_at: datetime
    expires_at: datetime


class EnrollmentLookupRequest(ApiModel):
    code: EnrollmentCode


class CreateMemberDecision(ApiModel):
    type: Literal["create_member"]
    display_name: DisplayName


class AttachDeviceDecision(ApiModel):
    type: Literal["attach_device"]
    user_id: UUID


ApprovalDecision = Annotated[
    CreateMemberDecision | AttachDeviceDecision, Field(discriminator="type")
]


class ApproveByCodeRequest(ApiModel):
    code: EnrollmentCode
    request_id: UUID = Field(description="The request the admin reviewed; must match the code.")
    decision: ApprovalDecision


class RejectEnrollmentRequest(ApiModel):
    reason: Annotated[str, StringConstraints(max_length=200)] | None = None


class MemberAdminView(ApiModel):
    id: UUID
    display_name: str
    status: AccountStatus
    created_at: datetime
    active_device_count: int = Field(ge=0)


class MemberPatch(ApiModel):
    display_name: DisplayName


class DeviceAdminView(ApiModel):
    id: UUID
    user_id: UUID
    name: str
    platform: Literal["android"]
    app_version: str
    enrolled_at: datetime
    last_seen_at: datetime | None
    status: Literal["active", "revoked"]


class ApprovalResult(ApiModel):
    request_id: UUID
    member: MemberAdminView
    device: DeviceAdminView


class AuditActor(ApiModel):
    type: Literal["admin", "member", "device", "system", "anonymous"]
    id: UUID | None
    label: str


class AuditEvent(ApiModel):
    id: UUID
    occurred_at: datetime
    actor: AuditActor
    action: str = Field(description="Dotted verb, e.g. enrollment.approved, device.revoked.")
    target_type: str | None
    target_id: UUID | None
    outcome: Literal["success", "failure"]
    metadata: dict[str, str | int | bool | None] = Field(
        description="Non-secret, non-content context only."
    )
