"""Administrator bootstrap and recovery from deployment configuration (spec §16.1)."""

import logging

from sqlalchemy import select, text, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.clock import utcnow
from app.core.config import Settings
from app.core.crypto import hash_password
from app.domains.identity import audit
from app.domains.identity.models import ROLE_ADMIN, AdminSession, Family, User

logger = logging.getLogger("miveralta.bootstrap")
_LOCK_KEY = 0x4D495645  # serializes concurrent API processes


async def _family(session: AsyncSession, settings: Settings) -> Family:
    family = (
        await session.execute(select(Family).order_by(Family.created_at, Family.id).limit(1))
    ).scalar_one_or_none()
    if family is None:
        family = Family(name=settings.family_name, timezone=settings.family_timezone)
        session.add(family)
        await session.flush()
    return family


async def ensure_admin(session: AsyncSession, settings: Settings) -> bool:
    """Creates the first administrator if none exists. Never overwrites an existing password.

    Returns True when an administrator was created.
    """
    if settings.admin_username is None or settings.admin_bootstrap_password is None:
        logger.warning("admin bootstrap skipped: MIVERALTA_ADMIN_USERNAME/PASSWORD not set")
        return False
    await session.execute(text("SELECT pg_advisory_xact_lock(:k)"), {"k": _LOCK_KEY})
    exists = (
        await session.execute(select(User.id).where(User.role == ROLE_ADMIN).limit(1))
    ).first()
    if exists is not None:
        await session.commit()
        return False
    family = await _family(session, settings)
    admin = User(
        family_id=family.id,
        display_name=settings.admin_username,
        role=ROLE_ADMIN,
        username=settings.admin_username,
        password_hash=hash_password(settings.admin_bootstrap_password.get_secret_value()),
    )
    session.add(admin)
    await session.flush()
    audit.record(
        session,
        family_id=family.id,
        actor=audit.SYSTEM,
        action="admin.bootstrapped",
        target_type="user",
        target_id=admin.id,
    )
    await session.commit()
    logger.info("administrator bootstrapped", extra={"fields": {"username": admin.username}})
    return True


async def reset_admin_password(session: AsyncSession, settings: Settings) -> None:
    """Maintenance recovery: re-applies the configured password, re-enables the administrator
    and signs out its existing sessions. Run deliberately; never on ordinary startup."""
    if settings.admin_username is None or settings.admin_bootstrap_password is None:
        raise SystemExit("MIVERALTA_ADMIN_USERNAME and MIVERALTA_ADMIN_BOOTSTRAP_PASSWORD required")
    await session.execute(text("SELECT pg_advisory_xact_lock(:k)"), {"k": _LOCK_KEY})
    admin = (
        await session.execute(
            select(User).where(User.username == settings.admin_username, User.role == ROLE_ADMIN)
        )
    ).scalar_one_or_none()
    if admin is None:
        await session.commit()
        if not await ensure_admin(session, settings):
            raise SystemExit("another administrator exists; refusing to create a second one")
        return
    admin.password_hash = hash_password(settings.admin_bootstrap_password.get_secret_value())
    admin.status = "active"
    admin.updated_at = utcnow()
    await session.execute(
        update(AdminSession)
        .where(AdminSession.user_id == admin.id, AdminSession.revoked_at.is_(None))
        .values(revoked_at=utcnow())
    )
    audit.record(
        session,
        family_id=admin.family_id,
        actor=audit.SYSTEM,
        action="admin.password_reset",
        target_type="user",
        target_id=admin.id,
    )
    await session.commit()
