"""Member (Android) API. Routes still calling not_implemented() are contract stubs."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, File, Form, Query, Request, Response, UploadFile, status
from fastapi.security import HTTPAuthorizationCredentials
from sqlalchemy import select

from app.api.v1.deps import AppSettings, DbSession, Member, PollToken, client_ip, rate_limit
from app.api.v1.schemas.assistant import (
    ActionRecord,
    ActionStatus,
    Attachment,
    AttachmentKind,
    Capture,
    CaptureCreate,
    CapturePatch,
    CaptureStatus,
    Conversation,
    IntegrationStatus,
    Interaction,
    InteractionStatus,
    Message,
    ResolveRequest,
)
from app.api.v1.schemas.common import ERROR_RESPONSES, Page
from app.api.v1.schemas.member import (
    DeviceSession,
    DeviceSummary,
    EnrollmentChallenge,
    EnrollmentCreateRequest,
    EnrollmentStatusResponse,
    FamilyMember,
    FamilySettings,
    FamilySummary,
    Me,
    RefreshRequest,
    UserSummary,
)
from app.api.v1.security import (
    Cursor,
    IdempotencyKey,
    Limit,
    device_bearer,
    not_implemented,
)
from app.domains.identity import enrollment, models, sessions

router = APIRouter(prefix="/api/v1", responses=ERROR_RESPONSES)

Device = Annotated[HTTPAuthorizationCredentials | None, Depends(device_bearer)]


# --- Enrollment and device sessions ---------------------------------------------------------


def _device_session(issued: sessions.IssuedSession) -> DeviceSession:
    return DeviceSession(
        token_type="Bearer",  # noqa: S106
        access_token=issued.access_token,
        access_expires_at=issued.access_expires_at,
        refresh_token=issued.refresh_token,
        refresh_expires_at=issued.refresh_expires_at,
        me=_me(issued.user, issued.family, issued.device),
    )


def _me(user: models.User, family: models.Family, device: models.Device) -> Me:
    return Me(
        user=UserSummary(id=user.id, display_name=user.display_name),
        family=FamilySummary(id=family.id, name=family.name, timezone=family.timezone),
        device=DeviceSummary(id=device.id, name=device.name),
    )


@router.post(
    "/auth/enrollment-requests",
    tags=["enrollment"],
    status_code=status.HTTP_201_CREATED,
    response_model=EnrollmentChallenge,
)
async def create_enrollment_request(
    body: EnrollmentCreateRequest,
    idempotency_key: IdempotencyKey,
    request: Request,
    db: DbSession,
    settings: AppSettings,
) -> EnrollmentChallenge:
    rate_limit(request, "enroll-create", client_ip(request), limit=10, window_seconds=600)
    challenge = await enrollment.create_request(
        db,
        settings,
        display_name=body.display_name,
        device=enrollment.DeviceDetails(
            name=body.device.name,
            platform=body.device.platform,
            os_version=body.device.os_version,
            app_version=body.device.app_version,
        ),
        idempotency_key=idempotency_key,
    )
    return EnrollmentChallenge(
        request_id=challenge.request_id,
        code=challenge.code,
        polling_token=challenge.polling_token,
        expires_at=challenge.expires_at,
        poll_interval_seconds=settings.enrollment_poll_interval_seconds,
    )


@router.get(
    "/auth/enrollment-requests/{request_id}/status",
    tags=["enrollment"],
    response_model=EnrollmentStatusResponse,
)
async def get_enrollment_status(
    request_id: UUID, token: PollToken, request: Request, db: DbSession, settings: AppSettings
) -> EnrollmentStatusResponse:
    rate_limit(request, "enroll-poll", str(request_id), limit=60, window_seconds=60)
    rate_limit(request, "enroll-poll-ip", client_ip(request), limit=240, window_seconds=60)
    result = await enrollment.poll(db, settings, request_id, token)
    pending = result.status == "pending"
    return EnrollmentStatusResponse(
        status=result.status,
        expires_at=result.expires_at,
        poll_interval_seconds=settings.enrollment_poll_interval_seconds if pending else None,
        session=_device_session(result.session) if result.session else None,
    )


@router.post(
    "/auth/enrollment-requests/{request_id}/cancel",
    tags=["enrollment"],
    status_code=status.HTTP_204_NO_CONTENT,
)
async def cancel_enrollment_request(
    request_id: UUID, token: PollToken, request: Request, db: DbSession, settings: AppSettings
) -> None:
    rate_limit(request, "enroll-poll", str(request_id), limit=60, window_seconds=60)
    await enrollment.cancel(db, settings, request_id, token)


@router.post("/auth/session/refresh", tags=["session"], response_model=DeviceSession)
async def refresh_session(
    body: RefreshRequest, request: Request, db: DbSession, settings: AppSettings
) -> DeviceSession:
    rate_limit(request, "refresh", client_ip(request), limit=30, window_seconds=60)
    return _device_session(await sessions.refresh(db, settings, body.refresh_token))


@router.post("/auth/logout", tags=["session"], status_code=status.HTTP_204_NO_CONTENT)
async def logout(member: Member, db: DbSession) -> None:
    await sessions.logout(db, member)


@router.get("/auth/me", tags=["session"], response_model=Me)
async def get_me(member: Member) -> Me:
    return _me(member.user, member.family, member.device)


# --- Family ----------------------------------------------------------------------------------


@router.get("/families/current", tags=["family"], response_model=FamilySummary)
async def get_family(member: Member) -> FamilySummary:
    family = member.family
    return FamilySummary(id=family.id, name=family.name, timezone=family.timezone)


@router.get("/families/current/members", tags=["family"], response_model=list[FamilyMember])
async def list_family_members(member: Member, db: DbSession) -> list[FamilyMember]:
    users = await db.execute(
        select(models.User)
        .where(
            models.User.family_id == member.family.id,
            models.User.role == models.ROLE_MEMBER,
            models.User.status == "active",
        )
        .order_by(models.User.display_name, models.User.id)
    )
    return [FamilyMember(id=u.id, display_name=u.display_name) for u in users.scalars()]


@router.get("/families/current/settings", tags=["family"], response_model=FamilySettings)
async def get_family_settings(member: Member) -> FamilySettings:
    family = member.family
    return FamilySettings(
        timezone=family.timezone,
        default_visibility=family.default_visibility,
        quiet_hours=None,
    )


# --- Attachments and captures ----------------------------------------------------------------


@router.post(
    "/attachments",
    tags=["captures"],
    status_code=status.HTTP_201_CREATED,
    response_model=Attachment,
)
async def upload_attachment(
    device: Device,
    idempotency_key: IdempotencyKey,
    kind: Annotated[AttachmentKind, Form()],
    file: Annotated[UploadFile, File()],
) -> Attachment:
    not_implemented()


@router.get(
    "/attachments/{attachment_id}/content",
    tags=["captures"],
    response_class=Response,
    responses={200: {"content": {"application/octet-stream": {}}}},
)
async def get_attachment_content(attachment_id: UUID, device: Device) -> Response:
    not_implemented()


@router.get("/captures", tags=["captures"], response_model=Page[Capture])
async def list_captures(
    device: Device,
    cursor: Cursor = None,
    limit: Limit = 50,
    capture_status: Annotated[CaptureStatus | None, Query(alias="status")] = None,
) -> Page[Capture]:
    not_implemented()


@router.post(
    "/captures",
    tags=["captures"],
    status_code=status.HTTP_202_ACCEPTED,
    response_model=Capture,
    responses={200: {"model": Capture, "description": "Replay of an earlier Idempotency-Key."}},
)
async def create_capture(
    body: CaptureCreate, device: Device, idempotency_key: IdempotencyKey
) -> Capture:
    not_implemented()


@router.get("/captures/{capture_id}", tags=["captures"], response_model=Capture)
async def get_capture(capture_id: UUID, device: Device) -> Capture:
    not_implemented()


@router.patch("/captures/{capture_id}", tags=["captures"], response_model=Capture)
async def update_capture(capture_id: UUID, body: CapturePatch, device: Device) -> Capture:
    not_implemented()


@router.post("/captures/{capture_id}/retry", tags=["captures"], response_model=Capture)
async def retry_capture(
    capture_id: UUID, device: Device, idempotency_key: IdempotencyKey
) -> Capture:
    not_implemented()


# --- Conversation, interactions and actions --------------------------------------------------


@router.get("/conversations/current", tags=["conversation"], response_model=Conversation)
async def get_current_conversation(device: Device) -> Conversation:
    not_implemented()


@router.get(
    "/conversations/{conversation_id}/messages",
    tags=["conversation"],
    response_model=Page[Message],
)
async def list_messages(
    conversation_id: UUID,
    device: Device,
    cursor: Annotated[str | None, Query(description="Older page (newest first).")] = None,
    after_seq: Annotated[
        int | None, Query(ge=0, description="Catch up: messages with seq > after_seq, ascending.")
    ] = None,
    limit: Limit = 50,
) -> Page[Message]:
    not_implemented()


@router.get("/interactions", tags=["conversation"], response_model=Page[Interaction])
async def list_interactions(
    device: Device,
    interaction_status: Annotated[InteractionStatus | None, Query(alias="status")] = None,
    cursor: Cursor = None,
    limit: Limit = 50,
) -> Page[Interaction]:
    not_implemented()


@router.get("/interactions/{interaction_id}", tags=["conversation"], response_model=Interaction)
async def get_interaction(interaction_id: UUID, device: Device) -> Interaction:
    not_implemented()


@router.post(
    "/interactions/{interaction_id}/resolve", tags=["conversation"], response_model=Interaction
)
async def resolve_interaction(
    interaction_id: UUID,
    body: ResolveRequest,
    device: Device,
    idempotency_key: IdempotencyKey,
) -> Interaction:
    not_implemented()


@router.get("/actions", tags=["actions"], response_model=Page[ActionRecord])
async def list_actions(
    device: Device,
    action_status: Annotated[ActionStatus | None, Query(alias="status")] = None,
    cursor: Cursor = None,
    limit: Limit = 50,
) -> Page[ActionRecord]:
    not_implemented()


@router.get("/integrations", tags=["integrations"], response_model=list[IntegrationStatus])
async def list_integrations(device: Device) -> list[IntegrationStatus]:
    not_implemented()
