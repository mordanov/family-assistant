"""Administrator management of members, devices and the audit log. Never touches content."""

from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.clock import utcnow
from app.core.errors import ApiError, ErrorCode
from app.domains.identity import audit, sessions
from app.domains.identity.models import ROLE_MEMBER, AuditRecord, Device, User


def _actor(admin: User) -> audit.Actor:
    return audit.Actor("admin", admin.id, admin.username or admin.display_name)


def _not_found() -> ApiError:
    return ApiError(404, ErrorCode.NOT_FOUND, "Not found")


async def active_device_counts(session: AsyncSession, user_ids: list[UUID]) -> dict[UUID, int]:
    if not user_ids:
        return {}
    rows = await session.execute(
        select(Device.user_id, func.count())
        .where(Device.user_id.in_(user_ids), Device.status == "active")
        .group_by(Device.user_id)
    )
    return {user_id: int(count) for user_id, count in rows}


async def list_members(
    session: AsyncSession, admin: User, after: UUID | None, limit: int
) -> list[User]:
    query = select(User).where(User.family_id == admin.family_id, User.role == ROLE_MEMBER)
    if after is not None:
        query = query.where(User.id > after)
    return list((await session.execute(query.order_by(User.id).limit(limit + 1))).scalars())


async def get_member(
    session: AsyncSession, admin: User, user_id: UUID, *, lock: bool = False
) -> User:
    query = select(User).where(
        User.id == user_id, User.family_id == admin.family_id, User.role == ROLE_MEMBER
    )
    member = (
        await session.execute(query.with_for_update() if lock else query)
    ).scalar_one_or_none()
    if member is None:
        raise _not_found()
    return member


async def rename(session: AsyncSession, admin: User, user_id: UUID, display_name: str) -> User:
    member = await get_member(session, admin, user_id, lock=True)
    if member.display_name != display_name:
        member.display_name = display_name
        member.updated_at = utcnow()
        audit.record(
            session,
            family_id=admin.family_id,
            actor=_actor(admin),
            action="member.renamed",
            target_type="user",
            target_id=member.id,
        )
    await session.commit()
    return member


async def _revoke_all(session: AsyncSession, member: User, reason: str) -> int:
    devices = (
        await session.execute(
            select(Device)
            .where(Device.user_id == member.id, Device.status == "active")
            .with_for_update()
        )
    ).scalars()
    count = 0
    for device in devices:
        await sessions.revoke_device(session, device, reason)
        count += 1
    return count


async def set_status(session: AsyncSession, admin: User, user_id: UUID, status: str) -> User:
    member = await get_member(session, admin, user_id, lock=True)
    if member.status != status:
        member.status = status
        member.updated_at = utcnow()
        revoked = await _revoke_all(session, member, "user_disabled") if status == "disabled" else 0
        audit.record(
            session,
            family_id=admin.family_id,
            actor=_actor(admin),
            action="member.disabled" if status == "disabled" else "member.enabled",
            target_type="user",
            target_id=member.id,
            metadata={"devices_revoked": revoked} if status == "disabled" else {},
        )
    await session.commit()
    return member


async def revoke_sessions(session: AsyncSession, admin: User, user_id: UUID) -> None:
    member = await get_member(session, admin, user_id, lock=True)
    revoked = await _revoke_all(session, member, "admin_revoke_all")
    audit.record(
        session,
        family_id=admin.family_id,
        actor=_actor(admin),
        action="member.sessions_revoked",
        target_type="user",
        target_id=member.id,
        metadata={"devices_revoked": revoked},
    )
    await session.commit()


async def list_devices(
    session: AsyncSession, admin: User, user_id: UUID | None, after: UUID | None, limit: int
) -> list[Device]:
    query = (
        select(Device)
        .join(User, User.id == Device.user_id)
        .where(User.family_id == admin.family_id, User.role == ROLE_MEMBER)
    )
    if user_id is not None:
        query = query.where(Device.user_id == user_id)
    if after is not None:
        query = query.where(Device.id > after)
    return list((await session.execute(query.order_by(Device.id).limit(limit + 1))).scalars())


async def revoke_device(session: AsyncSession, admin: User, device_id: UUID) -> Device:
    device = (
        await session.execute(
            select(Device)
            .join(User, User.id == Device.user_id)
            .where(Device.id == device_id, User.family_id == admin.family_id)
            .with_for_update(of=Device)
        )
    ).scalar_one_or_none()
    if device is None:
        raise _not_found()
    if device.status == "active":
        await sessions.revoke_device(session, device, "admin_revoked")
        audit.record(
            session,
            family_id=admin.family_id,
            actor=_actor(admin),
            action="device.revoked",
            target_type="device",
            target_id=device.id,
            metadata={"user_id": str(device.user_id)},
        )
    await session.commit()
    return device


async def list_audit(
    session: AsyncSession, admin: User, action: str | None, before: UUID | None, limit: int
) -> list[AuditRecord]:
    query = select(AuditRecord).where(AuditRecord.family_id == admin.family_id)
    if action:
        query = query.where(AuditRecord.action == action)
    if before is not None:
        query = query.where(AuditRecord.id < before)
    return list(
        (await session.execute(query.order_by(AuditRecord.id.desc()).limit(limit + 1))).scalars()
    )
