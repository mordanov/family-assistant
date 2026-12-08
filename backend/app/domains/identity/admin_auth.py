"""Administrator Web sessions: opaque HttpOnly cookie token plus a derived CSRF token."""

from dataclasses import dataclass
from datetime import timedelta

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.clock import utcnow
from app.core.config import Settings
from app.core.crypto import keyed_hash, new_token, tokens_equal, verify_password
from app.core.errors import ApiError, ErrorCode
from app.domains.identity import audit
from app.domains.identity.models import ROLE_ADMIN, AdminSession, User

SESSION_PURPOSE = "admin-session"
CSRF_PURPOSE = "admin-csrf"
LOGIN_FAILURE_LIMIT = 5
LOGIN_FAILURE_WINDOW = timedelta(minutes=15)


@dataclass(frozen=True, slots=True)
class AdminPrincipal:
    user: User
    session_id: object
    csrf_token: str


@dataclass(frozen=True, slots=True)
class LoginResult:
    session_token: str
    principal: AdminPrincipal


def csrf_token(settings: Settings, session_token: str) -> str:
    return keyed_hash(settings.signing_key, CSRF_PURPOSE, session_token)


def _unauthorized() -> ApiError:
    return ApiError(401, ErrorCode.UNAUTHORIZED, "Not signed in")


async def login(
    session: AsyncSession, settings: Settings, username: str, password: str
) -> LoginResult:
    username = username.strip()
    username_hash = keyed_hash(settings.signing_key, "admin-login-name", username.casefold())
    failures = await audit.count_failures(
        session,
        action="admin.login_failed",
        since=utcnow() - LOGIN_FAILURE_WINDOW,
        metadata_match={"username_hash": username_hash},
    )
    if failures >= LOGIN_FAILURE_LIMIT:
        raise ApiError(
            429,
            ErrorCode.RATE_LIMITED,
            "Too many failed sign-in attempts; try again later",
            headers={"Retry-After": str(int(LOGIN_FAILURE_WINDOW.total_seconds()))},
        )
    user = (
        await session.execute(
            select(User).where(User.username == username, User.role == ROLE_ADMIN)
        )
    ).scalar_one_or_none()
    valid = verify_password(user.password_hash if user else None, password)
    if user is None or not valid or user.status != "active":
        audit.record(
            session,
            family_id=user.family_id if user else None,
            actor=audit.Actor("anonymous", None, "admin login"),
            action="admin.login_failed",
            outcome="failure",
            metadata={"username_hash": username_hash},
        )
        await session.commit()
        raise ApiError(401, ErrorCode.UNAUTHORIZED, "Invalid username or password")

    token = new_token("ast")
    record = AdminSession(
        user_id=user.id,
        token_hash=keyed_hash(settings.signing_key, SESSION_PURPOSE, token),
        expires_at=utcnow() + timedelta(seconds=settings.admin_session_ttl_seconds),
    )
    session.add(record)
    audit.record(
        session,
        family_id=user.family_id,
        actor=audit.Actor("admin", user.id, username),
        action="admin.login_succeeded",
    )
    await session.commit()
    return LoginResult(token, AdminPrincipal(user, record.id, csrf_token(settings, token)))


async def authenticate(
    session: AsyncSession, settings: Settings, session_token: str | None
) -> AdminPrincipal:
    if not session_token:
        raise _unauthorized()
    row = (
        await session.execute(
            select(AdminSession, User)
            .join(User, User.id == AdminSession.user_id)
            .where(
                AdminSession.token_hash
                == keyed_hash(settings.signing_key, SESSION_PURPOSE, session_token),
                AdminSession.revoked_at.is_(None),
                AdminSession.expires_at > utcnow(),
                User.role == ROLE_ADMIN,
                User.status == "active",
            )
        )
    ).one_or_none()
    if row is None:
        raise _unauthorized()
    record, user = row
    return AdminPrincipal(user, record.id, csrf_token(settings, session_token))


def require_csrf(principal: AdminPrincipal, header_value: str | None) -> None:
    if not header_value or not tokens_equal(header_value, principal.csrf_token):
        raise ApiError(403, ErrorCode.FORBIDDEN, "Missing or invalid CSRF token")


async def logout(session: AsyncSession, principal: AdminPrincipal) -> None:
    await session.execute(
        update(AdminSession)
        .where(AdminSession.id == principal.session_id)
        .values(revoked_at=utcnow())
    )
    audit.record(
        session,
        family_id=principal.user.family_id,
        actor=audit.Actor("admin", principal.user.id, principal.user.username or "admin"),
        action="admin.logout",
    )
    await session.commit()
