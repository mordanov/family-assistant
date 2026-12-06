from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import Field, StringConstraints

from app.api.v1.schemas.common import ApiModel

ENROLLMENT_CODE_PATTERN = r"^\d{4}-\d{4}-\d{4}$"

DisplayName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=60)]
EnrollmentCode = Annotated[str, StringConstraints(pattern=ENROLLMENT_CODE_PATTERN)]
EnrollmentStatus = Literal["pending", "approved", "rejected", "expired", "cancelled"]


class DeviceInfo(ApiModel):
    """Self-reported, human-recognizable metadata only; no hardware fingerprints."""

    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=80)]
    platform: Literal["android"]
    os_version: Annotated[str, StringConstraints(max_length=32)] | None = None
    app_version: Annotated[str, StringConstraints(max_length=32)]


class EnrollmentCreateRequest(ApiModel):
    display_name: DisplayName
    device: DeviceInfo


class EnrollmentChallenge(ApiModel):
    request_id: UUID
    code: EnrollmentCode = Field(description="Shown to the person; never authorizes anything.")
    polling_token: str = Field(
        description="Opaque bearer for status/cancel of this request only. Store privately."
    )
    expires_at: datetime
    poll_interval_seconds: int = Field(ge=1)


class UserSummary(ApiModel):
    id: UUID
    display_name: str


class FamilySummary(ApiModel):
    id: UUID
    name: str
    timezone: str = Field(description="IANA zone, e.g. Europe/Madrid.")


class DeviceSummary(ApiModel):
    id: UUID
    name: str


class Me(ApiModel):
    user: UserSummary
    family: FamilySummary
    device: DeviceSummary


class DeviceSession(ApiModel):
    token_type: Literal["Bearer"]
    access_token: str
    access_expires_at: datetime
    refresh_token: str = Field(description="Rotates on every refresh; reuse revokes the device.")
    refresh_expires_at: datetime
    me: Me


class EnrollmentStatusResponse(ApiModel):
    status: EnrollmentStatus
    expires_at: datetime
    poll_interval_seconds: int | None = Field(
        default=None, ge=1, description="Present while pending."
    )
    session: DeviceSession | None = Field(
        default=None,
        description="Returned exactly once with status=approved; the polling token is then spent.",
    )


class RefreshRequest(ApiModel):
    refresh_token: str


class FamilyMember(ApiModel):
    id: UUID
    display_name: str


class QuietHours(ApiModel):
    start: Annotated[str, StringConstraints(pattern=r"^\d{2}:\d{2}$")]
    end: Annotated[str, StringConstraints(pattern=r"^\d{2}:\d{2}$")]


class FamilySettings(ApiModel):
    timezone: str
    default_visibility: Literal["family", "private"]
    quiet_hours: QuietHours | None = None
