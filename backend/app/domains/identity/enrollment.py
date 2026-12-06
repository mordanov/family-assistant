"""Administrator-approved Android enrollment (spec §3.4, §16.1, §16.1.1).

Raw codes and polling tokens are returned to the requesting device only and never stored. The
initial device session is anchored at approval (member, device and consumed request commit in one
transaction); its tokens are minted on the single delivery poll, guarded by a row lock.
"""

import hashlib
import json
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Literal
from uuid import UUID

from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.clock import utcnow
from app.core.config import Settings
from app.core.crypto import keyed_hash, new_enrollment_code, new_token
from app.core.errors import ApiError, ErrorCode
from app.domains.identity import audit, sessions
from app.domains.identity.models import (
    ROLE_MEMBER,
    Device,
    EnrollmentRequest,
    Family,
    User,
)

CODE_PURPOSE = "enrollment-code"
POLL_PURPOSE = "enrollment-poll"
CODE_FAILURE_LIMIT = 10
CODE_FAILURE_WINDOW = timedelta(minutes=15)


@dataclass(frozen=True, slots=True)
class DeviceDetails:
    name: str
    platform: str
    os_version: str | None
    app_version: str


@dataclass(frozen=True, slots=True)
class Challenge:
    request_id: UUID
    code: str
    polling_token: str
    expires_at: datetime


@dataclass(frozen=True, slots=True)
class PollResult:
    status: str
    expires_at: datetime
    session: sessions.IssuedSession | None


@dataclass(frozen=True, slots=True)
class Approval:
    request_id: UUID
    member: User
    device: Device


def enrollment_unavailable(status: int = 409) -> ApiError:
    return ApiError(
        status, ErrorCode.ENROLLMENT_UNAVAILABLE, "No pending enrollment matches this request"
    )


def _code_hash(settings: Settings, code: str) -> str:
    return keyed_hash(settings.signing_key, CODE_PURPOSE, code)


def _digest(display_name: str, device: DeviceDetails) -> str:
    payload = json.dumps([display_name, device.name, device.os_version, device.app_version])
    return hashlib.sha256(payload.encode()).hexdigest()


def _is_open(request: EnrollmentRequest) -> bool:
    return request.status == "pending" and request.expires_at > utcnow()


async def default_family(session: AsyncSession) -> Family:
    family = (
        await session.execute(select(Family).order_by(Family.created_at, Family.id).limit(1))
    ).scalar_one_or_none()
    if family is None:
        raise ApiError(503, ErrorCode.UNAVAILABLE, "Enrollment is not configured yet")
    return family


async def create_request(
    session: AsyncSession,
    settings: Settings,
    *,
    display_name: str,
    device: DeviceDetails,
    idempotency_key: UUID,
) -> Challenge:
    family = await default_family(session)
    digest = _digest(display_name, device)
    for _ in range(3):
        existing = (
            await session.execute(
                select(EnrollmentRequest)
                .where(EnrollmentRequest.idempotency_key == idempotency_key)
                .with_for_update()
            )
        ).scalar_one_or_none()
        if existing is not None:
            return await _replay(session, settings, existing, digest)

        code, polling_token = new_enrollment_code(), new_token("ept")
        request = EnrollmentRequest(
            family_id=family.id,
            display_name=display_name,
            device_name=device.name,
            device_platform=device.platform,
            device_os_version=device.os_version,
            device_app_version=device.app_version,
            code_hash=_code_hash(settings, code),
            poll_token_hash=keyed_hash(settings.signing_key, POLL_PURPOSE, polling_token),
            idempotency_key=idempotency_key,
            request_digest=digest,
            expires_at=utcnow() + timedelta(seconds=settings.enrollment_ttl_seconds),
        )
        try:
            async with session.begin_nested():
                session.add(request)
        except IntegrityError:
            continue  # code collision or a concurrent replay of the same key; retry
        audit.record(
            session,
            family_id=family.id,
            actor=audit.PENDING_DEVICE,
            action="enrollment.requested",
            target_type="enrollment_request",
            target_id=request.id,
            metadata={"display_name": display_name, "device_name": device.name},
        )
        await session.commit()
        return Challenge(request.id, code, polling_token, request.expires_at)
    raise ApiError(503, ErrorCode.UNAVAILABLE, "Could not create an enrollment request")


async def _replay(
    session: AsyncSession, settings: Settings, request: EnrollmentRequest, digest: str
) -> Challenge:
    """A retried create re-issues fresh credentials for the same open request (raw values are
    never stored, so the originals cannot be returned); earlier ones stop working."""
    if request.request_digest != digest:
        raise ApiError(
            409, ErrorCode.IDEMPOTENCY_KEY_REUSED, "Idempotency-Key was used with another body"
        )
    if not _is_open(request):
        raise enrollment_unavailable()
    for _ in range(3):
        code, polling_token = new_enrollment_code(), new_token("ept")
        try:
            async with session.begin_nested():
                request.code_hash = _code_hash(settings, code)
                request.poll_token_hash = keyed_hash(
                    settings.signing_key, POLL_PURPOSE, polling_token
                )
                await session.flush()
        except IntegrityError:
            continue
        await session.commit()
        return Challenge(request.id, code, polling_token, request.expires_at)
    raise ApiError(503, ErrorCode.UNAVAILABLE, "Could not re-issue the enrollment request")


async def _by_poll_token(
    session: AsyncSession, settings: Settings, request_id: UUID, polling_token: str
) -> EnrollmentRequest:
    request = (
        await session.execute(
            select(EnrollmentRequest)
            .where(
                EnrollmentRequest.id == request_id,
                EnrollmentRequest.poll_token_hash
                == keyed_hash(settings.signing_key, POLL_PURPOSE, polling_token),
            )
            .with_for_update()
        )
    ).scalar_one_or_none()
    if request is None:
        raise sessions.unauthorized()
    return request


def _mark_expired(session: AsyncSession, request: EnrollmentRequest) -> None:
    request.status = "expired"
    request.resolved_at = utcnow()
    audit.record(
        session,
        family_id=request.family_id,
        actor=audit.SYSTEM,
        action="enrollment.expired",
        target_type="enrollment_request",
        target_id=request.id,
    )


async def poll(
    session: AsyncSession, settings: Settings, request_id: UUID, polling_token: str
) -> PollResult:
    request = await _by_poll_token(session, settings, request_id, polling_token)
    issued = None
    if request.status == "pending" and not _is_open(request):
        _mark_expired(session, request)
    elif request.status == "approved":
        if request.session_delivered_at is not None or request.device_id is None:
            raise sessions.unauthorized()  # the polling token is spent
        device = await session.get_one(Device, request.device_id)
        user = await session.get_one(User, device.user_id)
        if device.status != "active" or user.status != "active":
            raise sessions.unauthorized()
        issued = await sessions.issue(session, settings, device)
        request.session_delivered_at = utcnow()
        audit.record(
            session,
            family_id=request.family_id,
            actor=audit.Actor("device", device.id, device.name),
            action="enrollment.session_delivered",
            target_type="device",
            target_id=device.id,
        )
    await session.commit()
    return PollResult(request.status, request.expires_at, issued)


async def cancel(
    session: AsyncSession, settings: Settings, request_id: UUID, polling_token: str
) -> None:
    request = await _by_poll_token(session, settings, request_id, polling_token)
    if request.status == "cancelled":
        return
    if request.status == "pending" and _is_open(request):
        request.status = "cancelled"
        request.resolved_at = utcnow()
        audit.record(
            session,
            family_id=request.family_id,
            actor=audit.PENDING_DEVICE,
            action="enrollment.cancelled",
            target_type="enrollment_request",
            target_id=request.id,
        )
        await session.commit()
        return
    if request.status == "pending":
        _mark_expired(session, request)
        await session.commit()
    raise enrollment_unavailable()


# --- Administrator side --------------------------------------------------------------------


async def expire_stale(session: AsyncSession, family_id: UUID) -> None:
    expired = (
        await session.execute(
            update(EnrollmentRequest)
            .where(
                EnrollmentRequest.family_id == family_id,
                EnrollmentRequest.status == "pending",
                EnrollmentRequest.expires_at <= utcnow(),
            )
            .values(status="expired", resolved_at=utcnow())
            .returning(EnrollmentRequest.id)
        )
    ).scalars()
    for request_id in expired:
        audit.record(
            session,
            family_id=family_id,
            actor=audit.SYSTEM,
            action="enrollment.expired",
            target_type="enrollment_request",
            target_id=request_id,
        )
    await session.commit()


async def list_pending(session: AsyncSession, family_id: UUID) -> list[EnrollmentRequest]:
    await expire_stale(session, family_id)
    return list(
        (
            await session.execute(
                select(EnrollmentRequest)
                .where(
                    EnrollmentRequest.family_id == family_id,
                    EnrollmentRequest.status == "pending",
                )
                .order_by(EnrollmentRequest.created_at)
            )
        ).scalars()
    )


def _admin_actor(admin: User) -> audit.Actor:
    return audit.Actor("admin", admin.id, admin.username or admin.display_name)


async def _guard_code_attempts(session: AsyncSession, admin: User) -> None:
    failures = await audit.count_failures(
        session,
        action="enrollment.code_failed",
        since=utcnow() - CODE_FAILURE_WINDOW,
        actor_id=admin.id,
    )
    if failures >= CODE_FAILURE_LIMIT:
        raise ApiError(
            429,
            ErrorCode.RATE_LIMITED,
            "Too many failed code attempts; try again later",
            headers={"Retry-After": str(int(CODE_FAILURE_WINDOW.total_seconds()))},
        )


async def _fail_code(
    session: AsyncSession, admin: User, stage: Literal["lookup", "approve"], error: ApiError
) -> ApiError:
    family_id, actor = admin.family_id, _admin_actor(admin)
    await session.rollback()
    audit.record(
        session,
        family_id=family_id,
        actor=actor,
        action="enrollment.code_failed",
        outcome="failure",
        metadata={"stage": stage},
    )
    await session.commit()
    return error


async def lookup(
    session: AsyncSession, settings: Settings, admin: User, code: str
) -> EnrollmentRequest:
    await _guard_code_attempts(session, admin)
    request = (
        await session.execute(
            select(EnrollmentRequest).where(
                EnrollmentRequest.family_id == admin.family_id,
                EnrollmentRequest.code_hash == _code_hash(settings, code),
                EnrollmentRequest.status == "pending",
                EnrollmentRequest.expires_at > utcnow(),
            )
        )
    ).scalar_one_or_none()
    if request is None:
        raise await _fail_code(session, admin, "lookup", enrollment_unavailable(404))
    return request


async def approve(
    session: AsyncSession,
    settings: Settings,
    admin: User,
    *,
    code: str,
    request_id: UUID,
    create_member_name: str | None,
    attach_user_id: UUID | None,
) -> Approval:
    await _guard_code_attempts(session, admin)
    request = (
        await session.execute(
            select(EnrollmentRequest)
            .where(
                EnrollmentRequest.id == request_id,
                EnrollmentRequest.family_id == admin.family_id,
                EnrollmentRequest.code_hash == _code_hash(settings, code),
            )
            .with_for_update()
        )
    ).scalar_one_or_none()
    if request is None or not _is_open(request):
        raise await _fail_code(session, admin, "approve", enrollment_unavailable())

    actor = _admin_actor(admin)
    if attach_user_id is not None:
        member = (
            await session.execute(
                select(User)
                .where(
                    User.id == attach_user_id,
                    User.family_id == admin.family_id,
                    User.role == ROLE_MEMBER,
                )
                .with_for_update()
            )
        ).scalar_one_or_none()
        if member is None:
            raise ApiError(404, ErrorCode.NOT_FOUND, "Member not found")
        if member.status != "active":
            raise ApiError(409, ErrorCode.CONFLICT, "A disabled member cannot receive devices")
    else:
        assert create_member_name is not None
        member = User(family_id=admin.family_id, display_name=create_member_name, role=ROLE_MEMBER)
        session.add(member)
        await session.flush()
        audit.record(
            session,
            family_id=admin.family_id,
            actor=actor,
            action="member.created",
            target_type="user",
            target_id=member.id,
        )

    device = Device(
        user_id=member.id,
        name=request.device_name,
        platform=request.device_platform,
        os_version=request.device_os_version,
        app_version=request.device_app_version,
    )
    session.add(device)
    await session.flush()
    request.status = "approved"
    request.resolved_at = utcnow()
    request.resolved_by = admin.id
    request.device_id = device.id
    audit.record(
        session,
        family_id=admin.family_id,
        actor=actor,
        action="enrollment.approved",
        target_type="enrollment_request",
        target_id=request.id,
        metadata={
            "decision": "attach_device" if attach_user_id else "create_member",
            "user_id": str(member.id),
            "device_id": str(device.id),
        },
    )
    await session.commit()
    await session.refresh(device)
    await session.refresh(member)
    return Approval(request.id, member, device)


async def reject(session: AsyncSession, admin: User, request_id: UUID, reason: str | None) -> None:
    request = (
        await session.execute(
            select(EnrollmentRequest)
            .where(
                EnrollmentRequest.id == request_id,
                EnrollmentRequest.family_id == admin.family_id,
            )
            .with_for_update()
        )
    ).scalar_one_or_none()
    if request is None:
        raise ApiError(404, ErrorCode.NOT_FOUND, "Not found")
    if not _is_open(request):
        raise enrollment_unavailable()
    request.status = "rejected"
    request.resolved_at = utcnow()
    request.resolved_by = admin.id
    audit.record(
        session,
        family_id=admin.family_id,
        actor=_admin_actor(admin),
        action="enrollment.rejected",
        target_type="enrollment_request",
        target_id=request.id,
        metadata={"reason": reason} if reason else {},
    )
    await session.commit()
