"""Device sessions: short-lived opaque access tokens and rotating refresh tokens.

Only keyed hashes of tokens are stored. A device has at most one active access token and one active
refresh token; presenting an already-rotated refresh token revokes the device.
"""

from dataclasses import dataclass
from datetime import datetime, timedelta

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.clock import utcnow
from app.core.config import Settings
from app.core.crypto import keyed_hash, new_token
from app.core.errors import ApiError, ErrorCode
from app.domains.identity import audit
from app.domains.identity.models import ROLE_MEMBER, Device, Family, RefreshToken, User
from app.domains.notifications.models import PushRegistrationRow

ACCESS_PURPOSE = "device-access"
REFRESH_PURPOSE = "device-refresh"
LAST_SEEN_RESOLUTION = timedelta(minutes=5)


@dataclass(frozen=True, slots=True)
class IssuedSession:
    access_token: str
    access_expires_at: datetime
    refresh_token: str
    refresh_expires_at: datetime
    device: Device
    user: User
    family: Family


@dataclass(frozen=True, slots=True)
class DevicePrincipal:
    device: Device
    user: User
    family: Family


def unauthorized() -> ApiError:
    return ApiError(401, ErrorCode.UNAUTHORIZED, "Invalid credential")


def session_revoked() -> ApiError:
    return ApiError(401, ErrorCode.SESSION_REVOKED, "This device session is no longer valid")


async def issue(session: AsyncSession, settings: Settings, device: Device) -> IssuedSession:
    """Mints a fresh token pair for an active device, invalidating any previous pair."""
    now = utcnow()
    user = await session.get_one(User, device.user_id)
    family = await session.get_one(Family, user.family_id)
    await session.execute(
        update(RefreshToken)
        .where(RefreshToken.device_id == device.id, RefreshToken.status == "active")
        .values(status="revoked")
    )
    access = new_token("at")
    refresh = new_token("rt")
    refresh_expires_at = now + timedelta(days=settings.refresh_token_ttl_days)
    device.access_token_hash = keyed_hash(settings.signing_key, ACCESS_PURPOSE, access)
    device.access_expires_at = now + timedelta(seconds=settings.access_token_ttl_seconds)
    device.last_seen_at = now
    session.add(
        RefreshToken(
            device_id=device.id,
            token_hash=keyed_hash(settings.signing_key, REFRESH_PURPOSE, refresh),
            expires_at=refresh_expires_at,
        )
    )
    return IssuedSession(
        access_token=access,
        access_expires_at=device.access_expires_at,
        refresh_token=refresh,
        refresh_expires_at=refresh_expires_at,
        device=device,
        user=user,
        family=family,
    )


async def revoke_device(session: AsyncSession, device: Device, reason: str) -> None:
    if device.status == "active":
        device.status = "revoked"
        device.revoked_at = utcnow()
        device.revoked_reason = reason
    device.access_expires_at = None
    await session.execute(
        update(RefreshToken)
        .where(RefreshToken.device_id == device.id, RefreshToken.status == "active")
        .values(status="revoked")
    )
    await session.execute(
        update(PushRegistrationRow)
        .where(PushRegistrationRow.device_id == device.id)
        .values(status="disabled", token=None)
    )


async def refresh(session: AsyncSession, settings: Settings, raw_token: str) -> IssuedSession:
    token_hash = keyed_hash(settings.signing_key, REFRESH_PURPOSE, raw_token)
    token = (
        await session.execute(
            select(RefreshToken).where(RefreshToken.token_hash == token_hash).with_for_update()
        )
    ).scalar_one_or_none()
    if token is None:
        raise unauthorized()
    device = (
        await session.execute(select(Device).where(Device.id == token.device_id).with_for_update())
    ).scalar_one()
    user = await session.get_one(User, device.user_id)

    if token.status == "rotated" and device.status == "active":
        await revoke_device(session, device, "refresh_reuse")
        audit.record(
            session,
            family_id=user.family_id,
            actor=audit.Actor("device", device.id, device.name),
            action="session.refresh_reuse_detected",
            outcome="failure",
            target_type="device",
            target_id=device.id,
        )
        await session.commit()
        raise session_revoked()
    if (
        token.status != "active"
        or device.status != "active"
        or user.status != "active"
        or token.expires_at <= utcnow()
    ):
        raise session_revoked()

    token.status = "rotated"
    token.rotated_at = utcnow()
    issued = await issue(session, settings, device)
    await session.commit()
    return issued


async def authenticate(
    session: AsyncSession, settings: Settings, raw_token: str
) -> DevicePrincipal:
    token_hash = keyed_hash(settings.signing_key, ACCESS_PURPOSE, raw_token)
    device = (
        await session.execute(select(Device).where(Device.access_token_hash == token_hash))
    ).scalar_one_or_none()
    if device is None:
        raise unauthorized()
    user = await session.get_one(User, device.user_id)
    if device.status != "active" or user.status != "active" or user.role != ROLE_MEMBER:
        raise session_revoked()
    now = utcnow()
    if device.access_expires_at is None or device.access_expires_at <= now:
        raise unauthorized()
    if device.last_seen_at is None or now - device.last_seen_at > LAST_SEEN_RESOLUTION:
        device.last_seen_at = now
        await session.commit()
    family = await session.get_one(Family, user.family_id)
    return DevicePrincipal(device=device, user=user, family=family)


async def logout(session: AsyncSession, principal: DevicePrincipal) -> None:
    await revoke_device(session, principal.device, "logout")
    audit.record(
        session,
        family_id=principal.family.id,
        actor=audit.Actor("member", principal.user.id, principal.user.display_name),
        action="device.logged_out",
        target_type="device",
        target_id=principal.device.id,
    )
    await session.commit()
