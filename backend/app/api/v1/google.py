from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import datetime
from typing import Annotated
from uuid import UUID

import httpx
from fastapi import APIRouter, Query, Request, Response, status
from fastapi.responses import RedirectResponse

from app.api.v1.deps import AppSettings, DbSession, Member, rate_limit
from app.api.v1.schemas.common import ERROR_RESPONSES
from app.api.v1.security import IdempotencyKey
from app.core.config import Settings
from app.core.errors import ApiError, ErrorCode
from app.domains.google import calendar_actions, service
from app.domains.google.client import GoogleClient, GoogleProviderError
from app.domains.google.contracts import (
    GoogleCalendarActionCreate,
    GoogleCalendarActionResolve,
    GoogleCalendarActionView,
    GoogleCalendarEventView,
    GoogleCalendarPermissions,
    GoogleCalendarView,
    GoogleCallbackRedemption,
    GoogleConnectionDetail,
    GoogleConnectionView,
    GoogleIntegrationStatus,
    GoogleStartResponse,
)

router = APIRouter(
    prefix="/api/v1/integrations/google",
    tags=["google-integrations"],
    responses=ERROR_RESPONSES,
)


@asynccontextmanager
async def _provider(
    request: Request,
    settings: Settings,
    *,
    allow_unconfigured: bool = False,
) -> AsyncIterator[service.GoogleProvider | None]:
    injected = getattr(request.app.state, "google_client", None)
    if injected is not None:
        yield injected
        return
    if not settings.google_oauth_configured:
        if allow_unconfigured:
            client_secret = (
                settings.google_oauth_client_secret.get_secret_value()
                if settings.google_oauth_client_secret
                else ""
            )
            async with httpx.AsyncClient(timeout=10, trust_env=False) as client:
                yield GoogleClient(
                    client,
                    settings.google_oauth_client_id or "",
                    client_secret,
                )
            return
        raise ApiError(503, ErrorCode.UNAVAILABLE, "Google OAuth is not configured")
    assert settings.google_oauth_client_secret is not None
    assert settings.google_oauth_client_id is not None
    async with httpx.AsyncClient(timeout=10, trust_env=False) as client:
        yield GoogleClient(
            client,
            settings.google_oauth_client_id,
            settings.google_oauth_client_secret.get_secret_value(),
        )


def _provider_error(error: GoogleProviderError) -> ApiError:
    if error.unauthorized:
        return ApiError(409, ErrorCode.CONFLICT, "Google access must be reauthorized")
    return ApiError(503, ErrorCode.UNAVAILABLE, "Google integration is temporarily unavailable")


@router.post("/connect", response_model=GoogleStartResponse)
async def connect(
    request: Request,
    principal: Member,
    db: DbSession,
    settings: AppSettings,
) -> GoogleStartResponse:
    rate_limit(request, "google-oauth-start", str(principal.user.id), 5, 60)
    async with _provider(request, settings) as provider:
        assert provider is not None
        authorization_url, expires_at = await service.start_connection(
            db, settings, principal, provider
        )
    await db.commit()
    return GoogleStartResponse(authorization_url=authorization_url, expires_at=expires_at)


@router.get("/callback")
async def callback(
    state: Annotated[str, Query(min_length=1, max_length=256)],
    request: Request,
    db: DbSession,
    settings: AppSettings,
    code: Annotated[str | None, Query(min_length=1, max_length=4096)] = None,
    error: Annotated[str | None, Query(min_length=1, max_length=128)] = None,
) -> RedirectResponse:
    async with _provider(request, settings) as provider:
        assert provider is not None
        location = await service.complete_callback(
            db, settings, provider, state=state, code=code, provider_error=error
        )
    return RedirectResponse(location, status_code=status.HTTP_302_FOUND)


@router.post("/callback/redeem", response_model=GoogleConnectionDetail)
async def redeem_callback(
    body: GoogleCallbackRedemption,
    principal: Member,
    db: DbSession,
    settings: AppSettings,
) -> GoogleConnectionDetail:
    return await service.redeem_callback(db, settings, principal, body.code)


@router.get("/status", response_model=GoogleIntegrationStatus)
async def integration_status(
    principal: Member, db: DbSession, settings: AppSettings
) -> GoogleIntegrationStatus:
    return await service.integration_status(db, settings, principal)


@router.get("/connections", response_model=list[GoogleConnectionView])
async def list_connections(principal: Member, db: DbSession) -> list[GoogleConnectionView]:
    return await service.list_connections(db, principal)


@router.get("/calendars", response_model=list[GoogleCalendarView])
async def list_calendars(principal: Member, db: DbSession) -> list[GoogleCalendarView]:
    return await service.list_family_calendars(db, principal)


@router.patch("/calendars/{calendar_id}", response_model=GoogleCalendarView)
async def update_calendar_permissions(
    calendar_id: UUID,
    body: GoogleCalendarPermissions,
    principal: Member,
    db: DbSession,
) -> GoogleCalendarView:
    return await service.update_calendar_permissions(
        db,
        principal,
        calendar_id,
        sharing_enabled=body.sharing_enabled,
        actions_enabled=body.actions_enabled,
    )


@router.get(
    "/calendars/{calendar_id}/events",
    response_model=list[GoogleCalendarEventView],
)
async def list_calendar_events(
    calendar_id: UUID,
    time_min: datetime,
    time_max: datetime,
    principal: Member,
    db: DbSession,
    request: Request,
    settings: AppSettings,
    query: Annotated[str | None, Query(alias="q", min_length=1, max_length=160)] = None,
) -> list[GoogleCalendarEventView]:
    async with _provider(request, settings) as provider:
        assert provider is not None
        return await calendar_actions.list_events(
            db, settings, principal, provider, calendar_id, time_min, time_max, query
        )


@router.post(
    "/calendar-actions",
    status_code=status.HTTP_201_CREATED,
    response_model=GoogleCalendarActionView,
)
async def create_calendar_action(
    body: GoogleCalendarActionCreate,
    principal: Member,
    idempotency_key: IdempotencyKey,
    db: DbSession,
    request: Request,
    settings: AppSettings,
    response: Response,
) -> GoogleCalendarActionView:
    async with _provider(request, settings) as provider:
        assert provider is not None
        action, replay = await calendar_actions.stage_action(
            db, settings, principal, provider, body, idempotency_key
        )
    if replay:
        response.status_code = status.HTTP_200_OK
    return await calendar_actions.action_view(db, action)


@router.post(
    "/calendar-actions/{action_id}/resolve",
    response_model=GoogleCalendarActionView,
)
async def resolve_calendar_action(
    action_id: UUID,
    body: GoogleCalendarActionResolve,
    principal: Member,
    db: DbSession,
    request: Request,
    settings: AppSettings,
) -> GoogleCalendarActionView:
    async with _provider(request, settings) as provider:
        assert provider is not None
        return await calendar_actions.resolve_action(
            db, settings, principal, provider, action_id, body.action_digest
        )


@router.post(
    "/connections/{connection_id}/refresh-calendars",
    response_model=list[GoogleCalendarView],
)
async def refresh_calendars(
    connection_id: UUID,
    request: Request,
    principal: Member,
    db: DbSession,
    settings: AppSettings,
) -> list[GoogleCalendarView]:
    async with _provider(request, settings) as provider:
        assert provider is not None
        try:
            return await service.refresh_calendars(db, settings, principal, provider, connection_id)
        except GoogleProviderError as exc:
            raise _provider_error(exc) from None


@router.delete(
    "/connections/{connection_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
async def disconnect(
    connection_id: UUID,
    request: Request,
    principal: Member,
    db: DbSession,
    settings: AppSettings,
) -> Response:
    async with _provider(request, settings, allow_unconfigured=True) as provider:
        assert provider is not None
        await service.disconnect(db, settings, principal, provider, connection_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
