from datetime import datetime, timedelta
from typing import Any, Protocol
from urllib.parse import urlencode
from uuid import UUID

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.clock import utcnow
from app.core.config import Settings
from app.core.crypto import keyed_hash, new_token
from app.core.errors import ApiError, ErrorCode
from app.domains.google import crypto
from app.domains.google.client import GoogleProviderError
from app.domains.google.contracts import (
    GoogleCalendarInfo,
    GoogleCalendarView,
    GoogleConnectionDetail,
    GoogleConnectionView,
    GoogleEventInfo,
    GoogleIdentity,
    GoogleIntegrationStatus,
    GoogleTokenGrant,
)
from app.domains.google.models import GoogleCalendarRow, GoogleConnectionRow, GoogleOAuthFlowRow
from app.domains.identity.sessions import DevicePrincipal

STATE_PURPOSE = "google-oauth-state"
CALLBACK_PURPOSE = "google-oauth-callback"
ANDROID_CALLBACK_URI = "miveralta://google-oauth"
SHAREABLE_ROLES = {"reader", "writer", "owner"}
ACTION_ROLES = {"writer", "owner"}


class GoogleProvider(Protocol):
    def authorization_url(self, redirect_uri: str, state: str) -> str: ...

    async def exchange_code(self, code: str, redirect_uri: str) -> GoogleTokenGrant: ...

    async def identify(self, access_token: str) -> GoogleIdentity: ...

    async def list_calendars(self, access_token: str) -> list[GoogleCalendarInfo]: ...

    async def list_events(
        self,
        access_token: str,
        calendar_id: str,
        time_min: datetime,
        time_max: datetime,
        query: str | None = None,
    ) -> list[GoogleEventInfo]: ...

    async def get_event(
        self, access_token: str, calendar_id: str, event_id: str
    ) -> GoogleEventInfo | None: ...

    async def create_event(
        self, access_token: str, calendar_id: str, event_id: str, payload: dict[str, Any]
    ) -> GoogleEventInfo: ...

    async def patch_event(
        self,
        access_token: str,
        calendar_id: str,
        event_id: str,
        etag: str,
        payload: dict[str, Any],
    ) -> GoogleEventInfo: ...

    async def delete_event(
        self, access_token: str, calendar_id: str, event_id: str, etag: str
    ) -> None: ...

    async def refresh(self, refresh_token: str) -> GoogleTokenGrant: ...

    async def revoke(self, refresh_token: str) -> None: ...


def _not_configured() -> ApiError:
    return ApiError(503, ErrorCode.UNAVAILABLE, "Google OAuth is not configured")


def _bad_callback() -> ApiError:
    return ApiError(400, ErrorCode.BAD_REQUEST, "Invalid or expired Google OAuth callback")


def _not_found() -> ApiError:
    return ApiError(404, ErrorCode.NOT_FOUND, "Google integration resource not found")


def _provider_unavailable() -> ApiError:
    return ApiError(503, ErrorCode.UNAVAILABLE, "Google integration is temporarily unavailable")


def _connection_view(row: GoogleConnectionRow) -> GoogleConnectionView:
    return GoogleConnectionView(
        id=row.id,
        email=row.email,
        status=row.status,
        connected_at=row.connected_at,
    )


def _can_enable_actions(connection: GoogleConnectionRow, calendar: GoogleCalendarRow) -> bool:
    return (
        connection.status == "connected"
        and calendar.access_role in ACTION_ROLES
        and "https://www.googleapis.com/auth/calendar.events" in connection.granted_scopes.split()
    )


def _calendar_view(
    connection: GoogleConnectionRow, calendar: GoogleCalendarRow
) -> GoogleCalendarView:
    return GoogleCalendarView(
        id=calendar.id,
        summary=calendar.summary,
        timezone=calendar.timezone,
        access_role=calendar.access_role,
        sharing_enabled=calendar.sharing_enabled,
        actions_enabled=calendar.actions_enabled,
        can_enable_actions=_can_enable_actions(connection, calendar),
    )


def _connection_detail(
    connection: GoogleConnectionRow, calendars: list[GoogleCalendarRow]
) -> GoogleConnectionDetail:
    return GoogleConnectionDetail(
        **_connection_view(connection).model_dump(),
        calendars=[_calendar_view(connection, calendar) for calendar in calendars],
    )


async def start_connection(
    db: AsyncSession,
    settings: Settings,
    principal: DevicePrincipal,
    provider: GoogleProvider,
    now: datetime | None = None,
) -> tuple[str, datetime]:
    if not settings.google_oauth_configured:
        raise _not_configured()
    revocation_pending = await db.scalar(
        select(GoogleConnectionRow.id).where(
            GoogleConnectionRow.owner_id == principal.user.id,
            GoogleConnectionRow.status == "revocation_pending",
        )
    )
    if revocation_pending is not None:
        raise ApiError(
            409,
            ErrorCode.CONFLICT,
            "Retry Google disconnection before reconnecting",
        )
    now = now or utcnow()
    await db.execute(delete(GoogleOAuthFlowRow).where(GoogleOAuthFlowRow.expires_at <= now))
    raw_state = new_token("gs")
    expires_at = now + timedelta(seconds=settings.google_oauth_state_ttl_seconds)
    db.add(
        GoogleOAuthFlowRow(
            family_id=principal.family.id,
            owner_id=principal.user.id,
            device_id=principal.device.id,
            state_hash=keyed_hash(settings.signing_key, STATE_PURPOSE, raw_state),
            status="pending",
            expires_at=expires_at,
        )
    )
    await db.flush()
    redirect_uri = str(settings.google_oauth_redirect_uri)
    return provider.authorization_url(redirect_uri, raw_state), expires_at


async def complete_callback(
    db: AsyncSession,
    settings: Settings,
    provider: GoogleProvider,
    state: str,
    code: str | None,
    provider_error: str | None,
    now: datetime | None = None,
) -> str:
    if not settings.google_oauth_configured:
        raise _not_configured()
    now = now or utcnow()
    state_hash = keyed_hash(settings.signing_key, STATE_PURPOSE, state)
    flow = (
        await db.execute(
            select(GoogleOAuthFlowRow)
            .where(GoogleOAuthFlowRow.state_hash == state_hash)
            .with_for_update()
        )
    ).scalar_one_or_none()
    if flow is None or flow.status != "pending" or flow.expires_at <= now:
        if flow is not None and flow.status == "pending":
            flow.status = "expired"
            await db.commit()
        raise _bad_callback()

    completion_code = new_token("gc")
    flow.status = "processing"
    flow.callback_code_hash = keyed_hash(settings.signing_key, CALLBACK_PURPOSE, completion_code)
    flow.expires_at = now + timedelta(seconds=settings.google_oauth_completion_ttl_seconds)
    await db.commit()

    failure_code: str | None = None
    connection_id: UUID | None = None
    if provider_error is not None:
        failure_code = (
            "provider_cancelled" if provider_error == "access_denied" else "provider_error"
        )
    elif not code:
        failure_code = "provider_response_invalid"
    else:
        try:
            connection_id = await _exchange_and_store(db, settings, provider, flow, code)
        except GoogleProviderError as exc:
            failure_code = "provider_unauthorized" if exc.unauthorized else exc.code

    flow = await db.get_one(GoogleOAuthFlowRow, flow.id)
    flow.status = "ready"
    flow.connection_id = connection_id
    flow.failure_code = failure_code
    await db.commit()
    return f"{ANDROID_CALLBACK_URI}?{urlencode({'code': completion_code})}"


async def _exchange_and_store(
    db: AsyncSession,
    settings: Settings,
    provider: GoogleProvider,
    flow: GoogleOAuthFlowRow,
    code: str,
) -> UUID:
    grant = await provider.exchange_code(code, str(settings.google_oauth_redirect_uri))
    if "https://www.googleapis.com/auth/calendar.readonly" not in grant.scopes:
        raise GoogleProviderError("google_calendar_read_scope_missing")
    identity = await provider.identify(grant.access_token)
    calendars = await provider.list_calendars(grant.access_token)
    existing = (
        await db.execute(
            select(GoogleConnectionRow)
            .where(
                GoogleConnectionRow.owner_id == flow.owner_id,
                GoogleConnectionRow.provider_subject == identity.subject,
            )
            .with_for_update()
        )
    ).scalar_one_or_none()
    refresh_token = grant.refresh_token
    if refresh_token is None and existing is not None and existing.refresh_token_encrypted:
        try:
            refresh_token = crypto.decrypt_refresh_token(settings, existing.refresh_token_encrypted)
        except crypto.TokenDecryptionError:
            existing.status = "needs_reauth"
            existing.refresh_token_encrypted = None
            raise GoogleProviderError(
                "google_refresh_token_unavailable", unauthorized=True
            ) from None
    if not refresh_token:
        raise GoogleProviderError("google_refresh_token_missing")
    scopes = grant.scopes or (existing.granted_scopes.split() if existing else ())
    if existing is None:
        existing = GoogleConnectionRow(
            family_id=flow.family_id,
            owner_id=flow.owner_id,
            provider_subject=identity.subject,
            email=identity.email,
            refresh_token_encrypted=crypto.encrypt_refresh_token(settings, refresh_token),
            granted_scopes=" ".join(sorted(set(scopes))),
            status="connected",
        )
        db.add(existing)
        await db.flush()
    else:
        existing.email = identity.email
        existing.refresh_token_encrypted = crypto.encrypt_refresh_token(settings, refresh_token)
        existing.granted_scopes = " ".join(sorted(set(scopes)))
        existing.status = "connected"
        existing.updated_at = utcnow()
    await _sync_calendars(db, existing, calendars)
    await db.flush()
    return existing.id


async def _sync_calendars(
    db: AsyncSession, connection: GoogleConnectionRow, found: list[GoogleCalendarInfo]
) -> None:
    existing = list(
        (
            await db.execute(
                select(GoogleCalendarRow).where(GoogleCalendarRow.connection_id == connection.id)
            )
        ).scalars()
    )
    by_provider_id = {calendar.provider_calendar_id: calendar for calendar in existing}
    found_ids = {calendar.provider_calendar_id for calendar in found}
    for info in found:
        row = by_provider_id.get(info.provider_calendar_id)
        if row is None:
            row = GoogleCalendarRow(
                connection_id=connection.id,
                provider_calendar_id=info.provider_calendar_id,
                summary=info.summary,
                timezone=info.timezone,
                access_role=info.access_role,
            )
            db.add(row)
        else:
            row.summary = info.summary
            row.timezone = info.timezone
            row.access_role = info.access_role
            row.updated_at = utcnow()
            if row.access_role not in SHAREABLE_ROLES:
                row.sharing_enabled = False
            if not _can_enable_actions(connection, row):
                row.actions_enabled = False
    for stale in existing:
        if stale.provider_calendar_id not in found_ids:
            await db.delete(stale)


async def redeem_callback(
    db: AsyncSession,
    settings: Settings,
    principal: DevicePrincipal,
    completion_code: str,
    now: datetime | None = None,
) -> GoogleConnectionDetail:
    now = now or utcnow()
    code_hash = keyed_hash(settings.signing_key, CALLBACK_PURPOSE, completion_code)
    flow = (
        await db.execute(
            select(GoogleOAuthFlowRow)
            .where(GoogleOAuthFlowRow.callback_code_hash == code_hash)
            .with_for_update()
        )
    ).scalar_one_or_none()
    if (
        flow is None
        or flow.status != "ready"
        or flow.expires_at <= now
        or flow.owner_id != principal.user.id
        or flow.device_id != principal.device.id
    ):
        if flow is not None and flow.status == "ready" and flow.expires_at <= now:
            flow.status = "expired"
            await db.commit()
        raise _not_found()
    flow.status = "redeemed"
    flow.consumed_at = now
    if flow.failure_code is not None:
        failure_code = flow.failure_code
        await db.commit()
        if failure_code == "provider_cancelled":
            raise ApiError(400, ErrorCode.BAD_REQUEST, "Google connection was cancelled")
        raise _provider_unavailable()
    if flow.connection_id is None:
        await db.commit()
        raise _provider_unavailable()
    connection = await db.get_one(GoogleConnectionRow, flow.connection_id)
    calendars = list(
        (
            await db.execute(
                select(GoogleCalendarRow)
                .where(GoogleCalendarRow.connection_id == connection.id)
                .order_by(GoogleCalendarRow.summary, GoogleCalendarRow.id)
            )
        ).scalars()
    )
    await db.commit()
    return _connection_detail(connection, calendars)


async def list_connections(
    db: AsyncSession, principal: DevicePrincipal
) -> list[GoogleConnectionView]:
    rows = list(
        (
            await db.execute(
                select(GoogleConnectionRow)
                .where(GoogleConnectionRow.owner_id == principal.user.id)
                .order_by(GoogleConnectionRow.connected_at, GoogleConnectionRow.id)
            )
        ).scalars()
    )
    return [_connection_view(row) for row in rows]


async def integration_status(
    db: AsyncSession, settings: Settings, principal: DevicePrincipal
) -> GoogleIntegrationStatus:
    connections = await list_connections(db, principal)
    if not settings.google_oauth_configured:
        status = "not_configured"
    elif any(row.status == "revocation_pending" for row in connections):
        status = "error"
    elif any(row.status == "connected" for row in connections):
        status = "connected"
    elif any(row.status == "needs_reauth" for row in connections):
        status = "needs_reauth"
    elif any(row.status == "error" for row in connections):
        status = "error"
    else:
        status = "disconnected"
    return GoogleIntegrationStatus(status=status, connections=connections)


async def list_family_calendars(
    db: AsyncSession, principal: DevicePrincipal
) -> list[GoogleCalendarView]:
    rows = (
        await db.execute(
            select(GoogleConnectionRow, GoogleCalendarRow)
            .join(
                GoogleCalendarRow,
                GoogleCalendarRow.connection_id == GoogleConnectionRow.id,
            )
            .where(
                GoogleConnectionRow.family_id == principal.family.id,
                GoogleConnectionRow.status == "connected",
                (
                    (GoogleConnectionRow.owner_id == principal.user.id)
                    | (
                        GoogleCalendarRow.sharing_enabled.is_(True)
                        & GoogleCalendarRow.access_role.in_(SHAREABLE_ROLES)
                    )
                ),
            )
            .order_by(GoogleCalendarRow.summary, GoogleCalendarRow.id)
        )
    ).all()
    return [_calendar_view(connection, calendar) for connection, calendar in rows]


async def require_calendar_access(
    db: AsyncSession,
    principal: DevicePrincipal,
    calendar_id: UUID,
    *,
    for_action: bool = False,
) -> GoogleCalendarRow:
    row = (
        await db.execute(
            select(GoogleConnectionRow, GoogleCalendarRow)
            .join(
                GoogleCalendarRow,
                GoogleCalendarRow.connection_id == GoogleConnectionRow.id,
            )
            .where(
                GoogleCalendarRow.id == calendar_id,
                GoogleConnectionRow.family_id == principal.family.id,
                GoogleConnectionRow.status == "connected",
                (
                    (GoogleConnectionRow.owner_id == principal.user.id)
                    | (GoogleCalendarRow.sharing_enabled.is_(True))
                ),
            )
        )
    ).one_or_none()
    if row is None:
        raise _not_found()
    connection, calendar = row
    if for_action and (
        not calendar.actions_enabled or not _can_enable_actions(connection, calendar)
    ):
        raise ApiError(409, ErrorCode.CONFLICT, "Google calendar actions are not enabled")
    if not for_action and calendar.access_role not in SHAREABLE_ROLES:
        raise _not_found()
    return calendar


async def update_calendar_permissions(
    db: AsyncSession,
    principal: DevicePrincipal,
    calendar_id: UUID,
    sharing_enabled: bool,
    actions_enabled: bool,
) -> GoogleCalendarView:
    row = (
        await db.execute(
            select(GoogleConnectionRow, GoogleCalendarRow)
            .join(
                GoogleCalendarRow,
                GoogleCalendarRow.connection_id == GoogleConnectionRow.id,
            )
            .where(
                GoogleCalendarRow.id == calendar_id,
                GoogleConnectionRow.owner_id == principal.user.id,
            )
            .with_for_update()
        )
    ).one_or_none()
    if row is None:
        raise _not_found()
    connection, calendar = row
    if connection.status != "connected":
        raise _not_found()
    if sharing_enabled and calendar.access_role not in SHAREABLE_ROLES:
        raise ApiError(409, ErrorCode.CONFLICT, "Google calendar is not readable")
    if actions_enabled and not _can_enable_actions(connection, calendar):
        raise ApiError(409, ErrorCode.CONFLICT, "Google calendar does not support actions")
    calendar.sharing_enabled = sharing_enabled
    calendar.actions_enabled = actions_enabled
    calendar.updated_at = utcnow()
    await db.commit()
    return _calendar_view(connection, calendar)


async def refresh_calendars(
    db: AsyncSession,
    settings: Settings,
    principal: DevicePrincipal,
    provider: GoogleProvider,
    connection_id: UUID,
) -> list[GoogleCalendarView]:
    connection = (
        await db.execute(
            select(GoogleConnectionRow)
            .where(
                GoogleConnectionRow.id == connection_id,
                GoogleConnectionRow.owner_id == principal.user.id,
            )
            .with_for_update()
        )
    ).scalar_one_or_none()
    if connection is None or connection.status != "connected":
        raise _not_found()
    if connection.refresh_token_encrypted is None:
        connection.status = "needs_reauth"
        await db.commit()
        raise _provider_unavailable()
    try:
        refresh_token = crypto.decrypt_refresh_token(settings, connection.refresh_token_encrypted)
    except crypto.TokenDecryptionError:
        connection.status = "needs_reauth"
        connection.refresh_token_encrypted = None
        connection.updated_at = utcnow()
        calendar_rows = list(
            (
                await db.execute(
                    select(GoogleCalendarRow).where(
                        GoogleCalendarRow.connection_id == connection.id
                    )
                )
            ).scalars()
        )
        for calendar in calendar_rows:
            calendar.sharing_enabled = False
            calendar.actions_enabled = False
        await db.commit()
        raise ApiError(409, ErrorCode.CONFLICT, "Google access must be reauthorized") from None
    try:
        grant = await provider.refresh(refresh_token)
        calendars = await provider.list_calendars(grant.access_token)
    except GoogleProviderError as exc:
        if exc.unauthorized:
            connection.status = "needs_reauth"
            connection.refresh_token_encrypted = None
            connection.updated_at = utcnow()
            for calendar in (
                await db.execute(
                    select(GoogleCalendarRow).where(
                        GoogleCalendarRow.connection_id == connection.id
                    )
                )
            ).scalars():
                calendar.sharing_enabled = False
                calendar.actions_enabled = False
            await db.commit()
        raise _provider_unavailable() from None
    if grant.refresh_token is not None:
        connection.refresh_token_encrypted = crypto.encrypt_refresh_token(
            settings, grant.refresh_token
        )
    if grant.scopes:
        connection.granted_scopes = " ".join(sorted(set(grant.scopes)))
    connection.updated_at = utcnow()
    await _sync_calendars(db, connection, calendars)
    rows = list(
        (
            await db.execute(
                select(GoogleCalendarRow)
                .where(GoogleCalendarRow.connection_id == connection.id)
                .order_by(GoogleCalendarRow.summary, GoogleCalendarRow.id)
            )
        ).scalars()
    )
    await db.commit()
    return [_calendar_view(connection, calendar) for calendar in rows]


async def disconnect(
    db: AsyncSession,
    settings: Settings,
    principal: DevicePrincipal,
    provider: GoogleProvider,
    connection_id: UUID,
) -> None:
    connection = (
        await db.execute(
            select(GoogleConnectionRow)
            .where(
                GoogleConnectionRow.id == connection_id,
                GoogleConnectionRow.owner_id == principal.user.id,
            )
            .with_for_update()
        )
    ).scalar_one_or_none()
    if connection is None:
        raise _not_found()
    try:
        refresh_token = (
            crypto.decrypt_refresh_token(settings, connection.refresh_token_encrypted)
            if connection.refresh_token_encrypted
            else None
        )
    except crypto.TokenDecryptionError:
        refresh_token = None
    calendars = list(
        (
            await db.execute(
                select(GoogleCalendarRow).where(GoogleCalendarRow.connection_id == connection.id)
            )
        ).scalars()
    )
    for calendar in calendars:
        calendar.sharing_enabled = False
        calendar.actions_enabled = False
    connection.status = "revocation_pending" if refresh_token else "disconnected"
    if refresh_token is None:
        connection.refresh_token_encrypted = None
    connection.updated_at = utcnow()
    await db.commit()
    if refresh_token:
        try:
            await provider.revoke(refresh_token)
        except GoogleProviderError:
            raise _provider_unavailable() from None
        connection.status = "disconnected"
        connection.refresh_token_encrypted = None
        connection.updated_at = utcnow()
        await db.commit()
