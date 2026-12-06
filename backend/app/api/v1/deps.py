"""Request-scoped dependencies: DB session, authenticated principals, rate limits, cursors."""

import base64
import binascii
from collections.abc import AsyncIterator
from typing import Annotated
from uuid import UUID

from fastapi import Depends, Request
from fastapi.security import HTTPAuthorizationCredentials
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.security import admin_csrf, admin_session, device_bearer, enrollment_poll
from app.core.config import Settings
from app.core.errors import ApiError, ErrorCode
from app.core.ratelimit import RateLimiter
from app.domains.identity import admin_auth, sessions
from app.domains.identity.content_access import ContentAccess


async def db_session(request: Request) -> AsyncIterator[AsyncSession]:
    async for session in request.app.state.db.session():
        yield session


def get_settings(request: Request) -> Settings:
    settings: Settings = request.app.state.settings
    return settings


DbSession = Annotated[AsyncSession, Depends(db_session)]
AppSettings = Annotated[Settings, Depends(get_settings)]


def client_ip(request: Request) -> str:
    return request.client.host if request.client else "unknown"


def rate_limit(request: Request, scope: str, key: str, limit: int, window_seconds: float) -> None:
    limiter: RateLimiter = request.app.state.rate_limiter
    limiter.hit(f"{scope}:{key}", limit, window_seconds)


async def require_device(
    db: DbSession,
    settings: AppSettings,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(device_bearer)],
) -> sessions.DevicePrincipal:
    if credentials is None:
        raise sessions.unauthorized()
    return await sessions.authenticate(db, settings, credentials.credentials)


def poll_token(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(enrollment_poll)],
) -> str:
    if credentials is None:
        raise sessions.unauthorized()
    return credentials.credentials


async def require_admin(
    db: DbSession,
    settings: AppSettings,
    token: Annotated[str | None, Depends(admin_session)],
) -> admin_auth.AdminPrincipal:
    return await admin_auth.authenticate(db, settings, token)


async def require_admin_mutation(
    principal: Annotated[admin_auth.AdminPrincipal, Depends(require_admin)],
    csrf: Annotated[str | None, Depends(admin_csrf)],
) -> admin_auth.AdminPrincipal:
    admin_auth.require_csrf(principal, csrf)
    return principal


Member = Annotated[sessions.DevicePrincipal, Depends(require_device)]


def content_access(principal: Member) -> ContentAccess:
    return ContentAccess(family_id=principal.family.id, member_id=principal.user.id)


MemberContent = Annotated[ContentAccess, Depends(content_access)]
PollToken = Annotated[str, Depends(poll_token)]
Admin = Annotated[admin_auth.AdminPrincipal, Depends(require_admin)]
AdminMutation = Annotated[admin_auth.AdminPrincipal, Depends(require_admin_mutation)]


def encode_cursor(value: UUID) -> str:
    return base64.urlsafe_b64encode(value.bytes).decode().rstrip("=")


def decode_cursor(cursor: str | None) -> UUID | None:
    if not cursor:
        return None
    try:
        return UUID(bytes=base64.urlsafe_b64decode(cursor + "=" * (-len(cursor) % 4)))
    except (ValueError, binascii.Error) as exc:
        raise ApiError(400, ErrorCode.BAD_REQUEST, "Invalid cursor") from exc
