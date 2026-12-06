"""Member (Android) API contract. Handlers are stubs until their tickets implement them."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, File, Form, Query, Response, UploadFile, status
from fastapi.security import HTTPAuthorizationCredentials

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
    EnrollmentChallenge,
    EnrollmentCreateRequest,
    EnrollmentStatusResponse,
    FamilyMember,
    FamilySettings,
    FamilySummary,
    Me,
    RefreshRequest,
)
from app.api.v1.security import (
    Cursor,
    IdempotencyKey,
    Limit,
    device_bearer,
    enrollment_poll,
    not_implemented,
)

router = APIRouter(prefix="/api/v1", responses=ERROR_RESPONSES)

PollToken = Annotated[HTTPAuthorizationCredentials | None, Depends(enrollment_poll)]
Device = Annotated[HTTPAuthorizationCredentials | None, Depends(device_bearer)]


# --- Enrollment and device sessions ---------------------------------------------------------


@router.post(
    "/auth/enrollment-requests",
    tags=["enrollment"],
    status_code=status.HTTP_201_CREATED,
    response_model=EnrollmentChallenge,
)
async def create_enrollment_request(
    body: EnrollmentCreateRequest, idempotency_key: IdempotencyKey
) -> EnrollmentChallenge:
    not_implemented()


@router.get(
    "/auth/enrollment-requests/{request_id}/status",
    tags=["enrollment"],
    response_model=EnrollmentStatusResponse,
)
async def get_enrollment_status(request_id: UUID, token: PollToken) -> EnrollmentStatusResponse:
    not_implemented()


@router.post(
    "/auth/enrollment-requests/{request_id}/cancel",
    tags=["enrollment"],
    status_code=status.HTTP_204_NO_CONTENT,
)
async def cancel_enrollment_request(request_id: UUID, token: PollToken) -> None:
    not_implemented()


@router.post("/auth/session/refresh", tags=["session"], response_model=DeviceSession)
async def refresh_session(body: RefreshRequest) -> DeviceSession:
    not_implemented()


@router.post("/auth/logout", tags=["session"], status_code=status.HTTP_204_NO_CONTENT)
async def logout(device: Device) -> None:
    not_implemented()


@router.get("/auth/me", tags=["session"], response_model=Me)
async def get_me(device: Device) -> Me:
    not_implemented()


# --- Family ----------------------------------------------------------------------------------


@router.get("/families/current", tags=["family"], response_model=FamilySummary)
async def get_family(device: Device) -> FamilySummary:
    not_implemented()


@router.get("/families/current/members", tags=["family"], response_model=list[FamilyMember])
async def list_family_members(device: Device) -> list[FamilyMember]:
    not_implemented()


@router.get("/families/current/settings", tags=["family"], response_model=FamilySettings)
async def get_family_settings(device: Device) -> FamilySettings:
    not_implemented()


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
