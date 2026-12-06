"""Administrator Web API contract. Cookie session + CSRF; never reachable with device tokens."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query, status

from app.api.v1.schemas.admin import (
    AdminLoginRequest,
    AdminMe,
    ApprovalResult,
    ApproveByCodeRequest,
    AuditEvent,
    DeviceAdminView,
    EnrollmentLookupRequest,
    MemberAdminView,
    MemberPatch,
    PendingEnrollment,
    RejectEnrollmentRequest,
)
from app.api.v1.schemas.assistant import IntegrationStatus
from app.api.v1.schemas.common import ERROR_RESPONSES, Page
from app.api.v1.security import Cursor, Limit, admin_csrf, admin_session, not_implemented

router = APIRouter(prefix="/api/v1/admin", responses=ERROR_RESPONSES)

Session = Annotated[str | None, Depends(admin_session)]
Csrf = Annotated[str | None, Depends(admin_csrf)]


@router.post("/auth/login", tags=["admin-auth"], response_model=AdminMe)
async def admin_login(body: AdminLoginRequest) -> AdminMe:
    not_implemented()


@router.post("/auth/logout", tags=["admin-auth"], status_code=status.HTTP_204_NO_CONTENT)
async def admin_logout(session: Session, csrf: Csrf) -> None:
    not_implemented()


@router.get("/auth/me", tags=["admin-auth"], response_model=AdminMe)
async def admin_me(session: Session) -> AdminMe:
    not_implemented()


@router.get(
    "/enrollment/pending", tags=["admin-enrollment"], response_model=list[PendingEnrollment]
)
async def list_pending_enrollments(session: Session) -> list[PendingEnrollment]:
    not_implemented()


@router.post(
    "/enrollment/lookup-by-code", tags=["admin-enrollment"], response_model=PendingEnrollment
)
async def lookup_enrollment(
    body: EnrollmentLookupRequest, session: Session, csrf: Csrf
) -> PendingEnrollment:
    not_implemented()


@router.post(
    "/enrollment/approve-by-code", tags=["admin-enrollment"], response_model=ApprovalResult
)
async def approve_enrollment(
    body: ApproveByCodeRequest, session: Session, csrf: Csrf
) -> ApprovalResult:
    not_implemented()


@router.post(
    "/enrollment/{request_id}/reject",
    tags=["admin-enrollment"],
    status_code=status.HTTP_204_NO_CONTENT,
)
async def reject_enrollment(
    request_id: UUID, body: RejectEnrollmentRequest, session: Session, csrf: Csrf
) -> None:
    not_implemented()


@router.get("/users", tags=["admin-members"], response_model=Page[MemberAdminView])
async def list_members(
    session: Session, cursor: Cursor = None, limit: Limit = 50
) -> Page[MemberAdminView]:
    not_implemented()


@router.get("/users/{user_id}", tags=["admin-members"], response_model=MemberAdminView)
async def get_member(user_id: UUID, session: Session) -> MemberAdminView:
    not_implemented()


@router.patch("/users/{user_id}", tags=["admin-members"], response_model=MemberAdminView)
async def update_member(
    user_id: UUID, body: MemberPatch, session: Session, csrf: Csrf
) -> MemberAdminView:
    not_implemented()


@router.post("/users/{user_id}/disable", tags=["admin-members"], response_model=MemberAdminView)
async def disable_member(user_id: UUID, session: Session, csrf: Csrf) -> MemberAdminView:
    not_implemented()


@router.post("/users/{user_id}/enable", tags=["admin-members"], response_model=MemberAdminView)
async def enable_member(user_id: UUID, session: Session, csrf: Csrf) -> MemberAdminView:
    not_implemented()


@router.post(
    "/users/{user_id}/revoke-sessions",
    tags=["admin-members"],
    status_code=status.HTTP_204_NO_CONTENT,
)
async def revoke_member_sessions(user_id: UUID, session: Session, csrf: Csrf) -> None:
    not_implemented()


@router.get("/devices", tags=["admin-devices"], response_model=Page[DeviceAdminView])
async def list_devices(
    session: Session,
    user_id: Annotated[UUID | None, Query()] = None,
    cursor: Cursor = None,
    limit: Limit = 50,
) -> Page[DeviceAdminView]:
    not_implemented()


@router.post("/devices/{device_id}/revoke", tags=["admin-devices"], response_model=DeviceAdminView)
async def revoke_device(device_id: UUID, session: Session, csrf: Csrf) -> DeviceAdminView:
    not_implemented()


@router.get("/audit-events", tags=["admin-audit"], response_model=Page[AuditEvent])
async def list_audit_events(
    session: Session,
    action: Annotated[str | None, Query(max_length=64)] = None,
    cursor: Cursor = None,
    limit: Limit = 50,
) -> Page[AuditEvent]:
    not_implemented()


@router.get("/integrations", tags=["admin-integrations"], response_model=list[IntegrationStatus])
async def list_admin_integrations(session: Session) -> list[IntegrationStatus]:
    not_implemented()
