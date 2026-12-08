"""Administrator Web API. Cookie session + CSRF; never reachable with device tokens."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Query, Request, Response, status
from sqlalchemy import select

from app.api.v1.deps import (
    Admin,
    AdminMutation,
    AppSettings,
    DbSession,
    client_ip,
    decode_cursor,
    encode_cursor,
    rate_limit,
)
from app.api.v1.schemas.admin import (
    AdminLoginRequest,
    AdminMe,
    ApprovalResult,
    ApproveByCodeRequest,
    AttachDeviceDecision,
    AuditActor,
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
from app.api.v1.schemas.member import DeviceInfo
from app.api.v1.security import ADMIN_SESSION_COOKIE, Cursor, IdempotencyKey, Limit
from app.domains.google.models import GoogleConnectionRow
from app.domains.identity import admin_auth, enrollment, members, models
from app.domains.privacy import service as privacy_service
from app.domains.privacy.contracts import (
    PrivacyRequestConfirm,
    PrivacyRequestCreate,
    PrivacyRequestView,
)

router = APIRouter(prefix="/api/v1/admin", responses=ERROR_RESPONSES)

COOKIE_PATH = "/api/v1/admin"


def _admin_me(principal: admin_auth.AdminPrincipal) -> AdminMe:
    return AdminMe(
        admin_id=principal.user.id,
        username=principal.user.username or "",
        csrf_token=principal.csrf_token,
    )


def _pending(request: models.EnrollmentRequest) -> PendingEnrollment:
    return PendingEnrollment(
        request_id=request.id,
        display_name=request.display_name,
        device=DeviceInfo(
            name=request.device_name,
            platform="android",
            os_version=request.device_os_version,
            app_version=request.device_app_version,
        ),
        created_at=request.created_at,
        expires_at=request.expires_at,
    )


def _member_view(user: models.User, active_devices: int) -> MemberAdminView:
    return MemberAdminView(
        id=user.id,
        display_name=user.display_name,
        status=user.status,
        created_at=user.created_at,
        active_device_count=active_devices,
    )


async def _member_with_count(db: DbSession, user: models.User) -> MemberAdminView:
    counts = await members.active_device_counts(db, [user.id])
    return _member_view(user, counts.get(user.id, 0))


def _device_view(device: models.Device) -> DeviceAdminView:
    return DeviceAdminView(
        id=device.id,
        user_id=device.user_id,
        name=device.name,
        platform="android",
        app_version=device.app_version,
        enrolled_at=device.enrolled_at,
        last_seen_at=device.last_seen_at,
        status=device.status,
    )


def _next_cursor(has_more: bool, last_id: UUID | None) -> str | None:
    return encode_cursor(last_id) if has_more and last_id is not None else None


# --- Authentication ------------------------------------------------------------------------


@router.post("/auth/login", tags=["admin-auth"], response_model=AdminMe)
async def admin_login(
    body: AdminLoginRequest,
    request: Request,
    response: Response,
    db: DbSession,
    settings: AppSettings,
) -> AdminMe:
    rate_limit(request, "admin-login", client_ip(request), limit=10, window_seconds=60)
    result = await admin_auth.login(db, settings, body.username, body.password)
    response.set_cookie(
        ADMIN_SESSION_COOKIE,
        result.session_token,
        max_age=settings.admin_session_ttl_seconds,
        path=COOKIE_PATH,
        secure=True,
        httponly=True,
        samesite="strict",
    )
    return _admin_me(result.principal)


@router.post("/auth/logout", tags=["admin-auth"], status_code=status.HTTP_204_NO_CONTENT)
async def admin_logout(principal: AdminMutation, response: Response, db: DbSession) -> None:
    await admin_auth.logout(db, principal)
    response.delete_cookie(
        ADMIN_SESSION_COOKIE, path=COOKIE_PATH, secure=True, httponly=True, samesite="strict"
    )


@router.get("/auth/me", tags=["admin-auth"], response_model=AdminMe)
async def admin_me(principal: Admin) -> AdminMe:
    return _admin_me(principal)


@router.post(
    "/privacy/requests",
    tags=["privacy"],
    status_code=status.HTTP_202_ACCEPTED,
    response_model=PrivacyRequestView,
)
async def create_family_deletion(
    body: PrivacyRequestCreate,
    principal: AdminMutation,
    db: DbSession,
    settings: AppSettings,
    request: Request,
    idempotency_key: IdempotencyKey,
) -> PrivacyRequestView:
    rate_limit(request, "privacy-request", str(principal.user.id), limit=5, window_seconds=3600)
    result, _ = await privacy_service.create_family_deletion(
        db, settings, principal.user, idempotency_key, body
    )
    return result


@router.post(
    "/privacy/requests/{request_id}/confirm",
    tags=["privacy"],
    status_code=status.HTTP_202_ACCEPTED,
    response_model=PrivacyRequestView,
)
async def confirm_family_deletion(
    request_id: UUID,
    body: PrivacyRequestConfirm,
    principal: AdminMutation,
    db: DbSession,
    request: Request,
) -> PrivacyRequestView:
    rate_limit(request, "privacy-confirm", str(principal.user.id), limit=5, window_seconds=3600)
    return await privacy_service.confirm_family_delete(
        db, principal.user, request_id, body.action_digest
    )


@router.get(
    "/privacy/requests/failed",
    tags=["privacy"],
    response_model=list[PrivacyRequestView],
)
async def list_failed_privacy_requests(principal: Admin, db: DbSession) -> list[PrivacyRequestView]:
    return await privacy_service.list_failed_requests(db, principal.user)


@router.post(
    "/privacy/requests/{request_id}/retry",
    tags=["privacy"],
    status_code=status.HTTP_202_ACCEPTED,
    response_model=PrivacyRequestView,
)
async def retry_failed_privacy_request(
    request_id: UUID,
    principal: AdminMutation,
    db: DbSession,
    request: Request,
) -> PrivacyRequestView:
    rate_limit(request, "privacy-retry", str(principal.user.id), limit=10, window_seconds=3600)
    return await privacy_service.retry_failed_request(db, principal.user, request_id)


# --- Enrollment ----------------------------------------------------------------------------


@router.get(
    "/enrollment/pending", tags=["admin-enrollment"], response_model=list[PendingEnrollment]
)
async def list_pending_enrollments(principal: Admin, db: DbSession) -> list[PendingEnrollment]:
    return [_pending(r) for r in await enrollment.list_pending(db, principal.user.family_id)]


@router.post(
    "/enrollment/lookup-by-code", tags=["admin-enrollment"], response_model=PendingEnrollment
)
async def lookup_enrollment(
    body: EnrollmentLookupRequest, principal: AdminMutation, db: DbSession, settings: AppSettings
) -> PendingEnrollment:
    return _pending(await enrollment.lookup(db, settings, principal.user, body.code))


@router.post(
    "/enrollment/approve-by-code", tags=["admin-enrollment"], response_model=ApprovalResult
)
async def approve_enrollment(
    body: ApproveByCodeRequest, principal: AdminMutation, db: DbSession, settings: AppSettings
) -> ApprovalResult:
    decision = body.decision
    if isinstance(decision, AttachDeviceDecision):
        create_name, attach_id = None, decision.user_id
    else:
        create_name, attach_id = decision.display_name, None
    approval = await enrollment.approve(
        db,
        settings,
        principal.user,
        code=body.code,
        request_id=body.request_id,
        create_member_name=create_name,
        attach_user_id=attach_id,
    )
    return ApprovalResult(
        request_id=approval.request_id,
        member=await _member_with_count(db, approval.member),
        device=_device_view(approval.device),
    )


@router.post(
    "/enrollment/{request_id}/reject",
    tags=["admin-enrollment"],
    status_code=status.HTTP_204_NO_CONTENT,
)
async def reject_enrollment(
    request_id: UUID, body: RejectEnrollmentRequest, principal: AdminMutation, db: DbSession
) -> None:
    await enrollment.reject(db, principal.user, request_id, body.reason)


# --- Members -------------------------------------------------------------------------------


@router.get("/users", tags=["admin-members"], response_model=Page[MemberAdminView])
async def list_members(
    principal: Admin, db: DbSession, cursor: Cursor = None, limit: Limit = 50
) -> Page[MemberAdminView]:
    rows = await members.list_members(db, principal.user, decode_cursor(cursor), limit)
    page = rows[:limit]
    counts = await members.active_device_counts(db, [u.id for u in page])
    return Page[MemberAdminView](
        items=[_member_view(u, counts.get(u.id, 0)) for u in page],
        next_cursor=_next_cursor(len(rows) > limit, page[-1].id if page else None),
    )


@router.get("/users/{user_id}", tags=["admin-members"], response_model=MemberAdminView)
async def get_member(user_id: UUID, principal: Admin, db: DbSession) -> MemberAdminView:
    return await _member_with_count(db, await members.get_member(db, principal.user, user_id))


@router.patch("/users/{user_id}", tags=["admin-members"], response_model=MemberAdminView)
async def update_member(
    user_id: UUID, body: MemberPatch, principal: AdminMutation, db: DbSession
) -> MemberAdminView:
    member = await members.rename(db, principal.user, user_id, body.display_name)
    return await _member_with_count(db, member)


@router.post("/users/{user_id}/disable", tags=["admin-members"], response_model=MemberAdminView)
async def disable_member(user_id: UUID, principal: AdminMutation, db: DbSession) -> MemberAdminView:
    member = await members.set_status(db, principal.user, user_id, "disabled")
    return await _member_with_count(db, member)


@router.post("/users/{user_id}/enable", tags=["admin-members"], response_model=MemberAdminView)
async def enable_member(user_id: UUID, principal: AdminMutation, db: DbSession) -> MemberAdminView:
    member = await members.set_status(db, principal.user, user_id, "active")
    return await _member_with_count(db, member)


@router.post(
    "/users/{user_id}/revoke-sessions",
    tags=["admin-members"],
    status_code=status.HTTP_204_NO_CONTENT,
)
async def revoke_member_sessions(user_id: UUID, principal: AdminMutation, db: DbSession) -> None:
    await members.revoke_sessions(db, principal.user, user_id)


# --- Devices -------------------------------------------------------------------------------


@router.get("/devices", tags=["admin-devices"], response_model=Page[DeviceAdminView])
async def list_devices(
    principal: Admin,
    db: DbSession,
    user_id: Annotated[UUID | None, Query()] = None,
    cursor: Cursor = None,
    limit: Limit = 50,
) -> Page[DeviceAdminView]:
    rows = await members.list_devices(db, principal.user, user_id, decode_cursor(cursor), limit)
    page = rows[:limit]
    return Page[DeviceAdminView](
        items=[_device_view(d) for d in page],
        next_cursor=_next_cursor(len(rows) > limit, page[-1].id if page else None),
    )


@router.post("/devices/{device_id}/revoke", tags=["admin-devices"], response_model=DeviceAdminView)
async def revoke_device(
    device_id: UUID, principal: AdminMutation, db: DbSession
) -> DeviceAdminView:
    return _device_view(await members.revoke_device(db, principal.user, device_id))


# --- Audit and integrations ----------------------------------------------------------------


def _audit_event(record: models.AuditRecord) -> AuditEvent:
    return AuditEvent(
        id=record.id,
        occurred_at=record.occurred_at,
        actor=AuditActor(
            type=record.actor_type,
            id=record.actor_id,
            label=record.actor_label,
        ),
        action=record.action,
        target_type=record.target_type,
        target_id=record.target_id,
        outcome=record.outcome,
        metadata=record.metadata_,
    )


@router.get("/audit-events", tags=["admin-audit"], response_model=Page[AuditEvent])
async def list_audit_events(
    principal: Admin,
    db: DbSession,
    action: Annotated[str | None, Query(max_length=64)] = None,
    cursor: Cursor = None,
    limit: Limit = 50,
) -> Page[AuditEvent]:
    rows = await members.list_audit(db, principal.user, action, decode_cursor(cursor), limit)
    page = rows[:limit]
    return Page[AuditEvent](
        items=[_audit_event(r) for r in page],
        next_cursor=_next_cursor(len(rows) > limit, page[-1].id if page else None),
    )


@router.get("/integrations", tags=["admin-integrations"], response_model=list[IntegrationStatus])
async def list_admin_integrations(
    principal: Admin, db: DbSession, settings: AppSettings
) -> list[IntegrationStatus]:
    connections = list(
        (
            await db.scalars(
                select(GoogleConnectionRow).where(
                    GoogleConnectionRow.family_id == principal.user.family_id
                )
            )
        ).all()
    )
    if not settings.google_oauth_configured:
        google_status = "not_configured"
    elif any(row.status == "revocation_pending" for row in connections):
        google_status = "error"
    elif any(row.status == "connected" for row in connections):
        google_status = "connected"
    elif any(row.status == "needs_reauth" for row in connections):
        google_status = "needs_reauth"
    elif any(row.status == "error" for row in connections):
        google_status = "error"
    else:
        google_status = "disconnected"

    return [
        IntegrationStatus(provider="google", scope="family", status=google_status),
        IntegrationStatus(
            provider="movies",
            scope="family",
            status=(
                "connected"
                if settings.tmdb_api_key and settings.movies_base_url and settings.movies_token
                else "not_configured"
            ),
        ),
        IntegrationStatus(
            provider="kitchen",
            scope="family",
            status=(
                "connected"
                if settings.family_kitchen_base_url and settings.family_kitchen_token
                else "not_configured"
            ),
        ),
    ]
