import json
from datetime import datetime, timedelta
from hashlib import sha256
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.clock import utcnow
from app.core.config import Settings
from app.core.errors import ApiError, ErrorCode
from app.core.ids import uuid7
from app.domains.google import crypto, service
from app.domains.google.client import GoogleProviderError
from app.domains.google.contracts import (
    GoogleCalendarActionCreate,
    GoogleCalendarActionView,
    GoogleCalendarEventView,
    GoogleCalendarView,
    GoogleEventInfo,
)
from app.domains.google.models import (
    GoogleCalendarActionRow,
    GoogleCalendarEventRefRow,
    GoogleCalendarRow,
    GoogleConnectionRow,
)
from app.domains.identity import audit
from app.domains.identity.sessions import DevicePrincipal

ACTION_TTL = timedelta(minutes=10)
MAX_EVENT_RANGE = timedelta(days=31)


def _not_found() -> ApiError:
    return ApiError(404, ErrorCode.NOT_FOUND, "Google calendar resource not found")


def _provider_unavailable() -> ApiError:
    return ApiError(503, ErrorCode.UNAVAILABLE, "Google Calendar is temporarily unavailable")


async def _calendar_context(
    db: AsyncSession,
    principal: DevicePrincipal,
    calendar_id: UUID,
    *,
    for_action: bool = True,
) -> tuple[GoogleConnectionRow, GoogleCalendarRow]:
    if not for_action:
        calendar = await service.require_calendar_access(db, principal, calendar_id)
        connection = await db.scalar(
            select(GoogleConnectionRow).where(
                GoogleConnectionRow.id == calendar.connection_id,
                GoogleConnectionRow.family_id == principal.family.id,
                GoogleConnectionRow.status == "connected",
            )
        )
        if connection is None:
            raise _not_found()
        return connection, calendar

    pair = (
        await db.execute(
            select(GoogleConnectionRow, GoogleCalendarRow)
            .join(
                GoogleCalendarRow,
                GoogleCalendarRow.connection_id == GoogleConnectionRow.id,
            )
            .where(
                GoogleCalendarRow.id == calendar_id,
                GoogleConnectionRow.owner_id == principal.user.id,
                GoogleConnectionRow.family_id == principal.family.id,
                GoogleConnectionRow.status == "connected",
            )
        )
    ).one_or_none()
    if pair is None:
        raise _not_found()
    connection, calendar = pair
    if not calendar.actions_enabled or not service._can_enable_actions(connection, calendar):
        raise ApiError(
            409,
            ErrorCode.CONFLICT,
            "Google calendar actions are not enabled",
        )
    return connection, calendar


async def _access_token(
    db: AsyncSession,
    settings: Settings,
    provider: service.GoogleProvider,
    connection: GoogleConnectionRow,
) -> str:
    encrypted = connection.refresh_token_encrypted
    if encrypted is None:
        raise ApiError(409, ErrorCode.CONFLICT, "Google access must be reauthorized")
    try:
        refresh_token = crypto.decrypt_refresh_token(settings, encrypted)
    except crypto.TokenDecryptionError:
        await _require_reauthorization(db, connection)
        raise ApiError(409, ErrorCode.CONFLICT, "Google access must be reauthorized") from None
    try:
        grant = await provider.refresh(refresh_token)
    except GoogleProviderError as exc:
        if exc.unauthorized:
            await _require_reauthorization(db, connection)
            raise ApiError(409, ErrorCode.CONFLICT, "Google access must be reauthorized") from None
        raise _provider_unavailable() from None
    if grant.refresh_token is not None:
        connection.refresh_token_encrypted = crypto.encrypt_refresh_token(
            settings, grant.refresh_token
        )
    if grant.scopes:
        connection.granted_scopes = " ".join(sorted(set(grant.scopes)))
    connection.updated_at = utcnow()
    return grant.access_token


async def _require_reauthorization(db: AsyncSession, connection: GoogleConnectionRow) -> None:
    connection.status = "needs_reauth"
    connection.refresh_token_encrypted = None
    connection.updated_at = utcnow()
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
    await db.commit()


def _event_snapshot(event: GoogleEventInfo | None) -> dict[str, Any] | None:
    if event is None:
        return None
    return {
        "event_id": event.event_id,
        "summary": event.summary,
        "start_at": event.start_at.isoformat() if event.start_at else None,
        "end_at": event.end_at.isoformat() if event.end_at else None,
        "timezone": event.timezone,
        "etag": event.etag,
        "recurring_event_id": event.recurring_event_id,
        "all_day": event.all_day,
    }


def _event_view(value: dict[str, Any] | None) -> GoogleCalendarEventView | None:
    if value is None or value.get("start_at") is None or value.get("end_at") is None:
        return None
    return GoogleCalendarEventView.model_validate(value)


def _calendar_view(
    connection: GoogleConnectionRow, calendar: GoogleCalendarRow
) -> GoogleCalendarView:
    return service._calendar_view(connection, calendar)


def _action_digest(
    action_id: UUID,
    family_id: UUID,
    owner_id: UUID,
    snapshot: dict[str, Any],
    expires_at: datetime,
) -> str:
    value = {
        "id": str(action_id),
        "family_id": str(family_id),
        "owner_id": str(owner_id),
        "snapshot": snapshot,
        "expires_at": expires_at.isoformat(),
    }
    return sha256(json.dumps(value, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def _overlaps(event: GoogleEventInfo, start_at: datetime, end_at: datetime) -> bool:
    return (
        event.start_at is not None
        and event.end_at is not None
        and event.start_at < end_at
        and start_at < event.end_at
    )


async def _conflicts(
    provider: service.GoogleProvider,
    access_token: str,
    calendar: GoogleCalendarRow,
    start_at: datetime,
    end_at: datetime,
    excluded_event_ids: set[str],
) -> list[dict[str, Any]]:
    events = await provider.list_events(
        access_token,
        calendar.provider_calendar_id,
        start_at - timedelta(days=1),
        end_at + timedelta(days=1),
    )
    return [
        snapshot
        for event in events
        if event.status == "confirmed"
        and event.event_id not in excluded_event_ids
        and event.recurring_event_id not in excluded_event_ids
        and _overlaps(event, start_at, end_at)
        and (snapshot := _event_snapshot(event)) is not None
    ]


async def list_events(
    db: AsyncSession,
    settings: Settings,
    principal: DevicePrincipal,
    provider: service.GoogleProvider,
    calendar_id: UUID,
    time_min: datetime,
    time_max: datetime,
    query: str | None,
) -> list[GoogleCalendarEventView]:
    if (
        time_min.utcoffset() is None
        or time_max.utcoffset() is None
        or time_min >= time_max
        or time_max - time_min > MAX_EVENT_RANGE
    ):
        raise ApiError(422, ErrorCode.BAD_REQUEST, "Invalid Google Calendar event range")
    connection, calendar = await _calendar_context(db, principal, calendar_id, for_action=False)
    access_token = await _access_token(db, settings, provider, connection)
    try:
        events = await provider.list_events(
            access_token,
            calendar.provider_calendar_id,
            time_min,
            time_max,
            query,
        )
    except GoogleProviderError as exc:
        if exc.unauthorized:
            await _require_reauthorization(db, connection)
            raise ApiError(409, ErrorCode.CONFLICT, "Google access must be reauthorized") from None
        raise _provider_unavailable() from None
    await db.commit()
    return [
        GoogleCalendarEventView(
            event_id=event.event_id,
            summary=event.summary,
            start_at=event.start_at,
            end_at=event.end_at,
            timezone=event.timezone,
            etag=event.etag,
            recurring_event_id=event.recurring_event_id,
            all_day=event.all_day,
        )
        for event in events
        if event.status == "confirmed" and event.start_at is not None and event.end_at is not None
    ]


async def action_view(db: AsyncSession, row: GoogleCalendarActionRow) -> GoogleCalendarActionView:
    connection, calendar = (
        await db.execute(
            select(GoogleConnectionRow, GoogleCalendarRow)
            .join(
                GoogleCalendarRow,
                GoogleCalendarRow.connection_id == GoogleConnectionRow.id,
            )
            .where(GoogleCalendarRow.id == row.calendar_id)
        )
    ).one()
    snapshot = row.snapshot or {}
    return GoogleCalendarActionView(
        id=row.id,
        operation=row.operation,
        status=row.status,
        action_digest=row.action_digest,
        expires_at=row.expires_at,
        calendar=_calendar_view(connection, calendar),
        scope=row.scope,
        before_event=_event_view(snapshot.get("before_event")),
        proposed_summary=snapshot.get("proposed_summary"),
        proposed_start_at=snapshot.get("proposed_start_at"),
        proposed_end_at=snapshot.get("proposed_end_at"),
        proposed_timezone=snapshot.get("proposed_timezone"),
        conflicts=[
            event
            for value in snapshot.get("conflicts", [])
            if (event := _event_view(value)) is not None
        ],
        result_event=_event_view(row.result_event),
        failure_code=row.failure_code,
    )


async def stage_action(
    db: AsyncSession,
    settings: Settings,
    principal: DevicePrincipal,
    provider: service.GoogleProvider,
    request: GoogleCalendarActionCreate,
    idempotency_key: UUID,
) -> tuple[GoogleCalendarActionRow, bool]:
    request_hash = sha256(request.model_dump_json().encode()).hexdigest()
    existing = await db.scalar(
        select(GoogleCalendarActionRow)
        .where(
            GoogleCalendarActionRow.owner_id == principal.user.id,
            GoogleCalendarActionRow.idempotency_key == idempotency_key,
        )
        .with_for_update()
    )
    if existing is not None:
        if existing.request_hash != request_hash:
            raise ApiError(409, ErrorCode.IDEMPOTENCY_KEY_REUSED, "Idempotency key already used")
        return existing, True

    connection, calendar = await _calendar_context(db, principal, request.calendar_id)
    access_token = await _access_token(db, settings, provider, connection)
    before: GoogleEventInfo | None = None
    selected_event: GoogleEventInfo | None = None
    target_event_id: str | None = request.event_id
    if request.event_id is not None:
        try:
            before = await provider.get_event(
                access_token, calendar.provider_calendar_id, request.event_id
            )
        except GoogleProviderError as exc:
            if exc.unauthorized:
                await _require_reauthorization(db, connection)
                raise ApiError(
                    409, ErrorCode.CONFLICT, "Google access must be reauthorized"
                ) from None
            raise _provider_unavailable() from None
        if before is None or before.status != "confirmed":
            raise _not_found()
        if before.etag != request.expected_etag:
            raise ApiError(409, ErrorCode.CONFLICT, "Google Calendar event changed")
        selected_event = before
        if request.scope == "series":
            if before.recurring_event_id is None:
                raise ApiError(
                    409,
                    ErrorCode.CONFLICT,
                    "Choose an occurrence of a recurring event to change the series",
                )
            target_event_id = before.recurring_event_id
            try:
                before = await provider.get_event(
                    access_token, calendar.provider_calendar_id, target_event_id
                )
            except GoogleProviderError:
                raise _provider_unavailable() from None
            if before is None or before.status != "confirmed":
                raise _not_found()

    conflicts: list[dict[str, Any]] = []
    if request.start_at is not None and request.end_at is not None:
        excluded = {target_event_id} if target_event_id else set()
        if before is not None and before.recurring_event_id is not None:
            excluded.add(before.recurring_event_id)
        conflicts = await _conflicts(
            provider,
            access_token,
            calendar,
            request.start_at,
            request.end_at,
            excluded,
        )

    snapshot = {
        "calendar_id": str(calendar.id),
        "calendar_summary": calendar.summary,
        "connection_email": connection.email,
        "target_event_id": target_event_id,
        "before_event": _event_snapshot(before),
        "selected_event": _event_snapshot(selected_event) if request.scope == "series" else None,
        "proposed_summary": request.summary
        if request.summary is not None
        else (before.summary if before else None),
        "proposed_start_at": request.start_at.isoformat() if request.start_at else None,
        "proposed_end_at": request.end_at.isoformat() if request.end_at else None,
        "proposed_timezone": request.timezone,
        "conflicts": conflicts,
    }
    action_id = uuid4()
    expires_at = utcnow() + ACTION_TTL
    digest = _action_digest(action_id, principal.family.id, principal.user.id, snapshot, expires_at)
    row = GoogleCalendarActionRow(
        id=action_id,
        family_id=principal.family.id,
        owner_id=principal.user.id,
        calendar_id=calendar.id,
        operation=request.operation,
        scope=request.scope,
        status="pending",
        request_hash=request_hash,
        idempotency_key=idempotency_key,
        action_digest=digest,
        snapshot=snapshot,
        expires_at=expires_at,
    )
    db.add(row)
    await db.flush()
    await db.commit()
    return row, False


def _to_api_event(event: GoogleEventInfo | None) -> dict[str, Any] | None:
    return _event_snapshot(event)


def _matches_proposed(event: GoogleEventInfo, snapshot: dict[str, Any], action_id: UUID) -> bool:
    return (
        event.status == "confirmed"
        and (
            snapshot.get("proposed_summary") is None
            or event.summary == snapshot["proposed_summary"]
        )
        and event.start_at is not None
        and event.end_at is not None
        and event.start_at.isoformat() == snapshot.get("proposed_start_at")
        and event.end_at.isoformat() == snapshot.get("proposed_end_at")
        and (
            snapshot.get("proposed_summary") is None
            or event.action_marker == str(action_id)
            or event.summary == snapshot["proposed_summary"]
        )
    )


async def _write_reference(
    db: AsyncSession,
    connection: GoogleConnectionRow,
    calendar: GoogleCalendarRow,
    action: GoogleCalendarActionRow,
    event_id: str,
    etag: str,
) -> None:
    reference = await db.scalar(
        select(GoogleCalendarEventRefRow)
        .where(
            GoogleCalendarEventRefRow.calendar_id == calendar.id,
            GoogleCalendarEventRefRow.provider_event_id == event_id,
            GoogleCalendarEventRefRow.scope == action.scope,
        )
        .with_for_update()
    )
    if reference is None:
        reference = GoogleCalendarEventRefRow(
            id=uuid7(),
            family_id=action.family_id,
            owner_id=action.owner_id,
            connection_id=connection.id,
            calendar_id=calendar.id,
            provider_event_id=event_id,
            scope=action.scope,
            status="active",
            etag=etag,
            last_action_id=action.id,
        )
        db.add(reference)
    else:
        reference.status = "active"
        reference.etag = etag
        reference.last_action_id = action.id
        reference.updated_at = utcnow()
    audit.record(
        db,
        family_id=action.family_id,
        actor=audit.Actor("member", action.owner_id, "member"),
        action=f"google_calendar.{action.operation}",
        target_type="google_calendar_event_ref",
        target_id=reference.id,
        metadata={"scope": action.scope, "outcome": "succeeded"},
    )


async def _complete_action(
    db: AsyncSession,
    connection: GoogleConnectionRow,
    calendar: GoogleCalendarRow,
    action: GoogleCalendarActionRow,
    event: GoogleEventInfo | None,
    event_id: str,
) -> None:
    action.status = "succeeded"
    action.completed_at = utcnow()
    action.failure_code = None
    action.snapshot = None
    action.result_event = _to_api_event(event)
    if action.operation == "cancel":
        reference = await db.scalar(
            select(GoogleCalendarEventRefRow)
            .where(
                GoogleCalendarEventRefRow.calendar_id == calendar.id,
                GoogleCalendarEventRefRow.provider_event_id == event_id,
                GoogleCalendarEventRefRow.scope == action.scope,
            )
            .with_for_update()
        )
        if reference is not None:
            reference.status = "cancelled"
            reference.last_action_id = action.id
            reference.updated_at = utcnow()
            audit.record(
                db,
                family_id=action.family_id,
                actor=audit.Actor("member", action.owner_id, "member"),
                action="google_calendar.cancel",
                target_type="google_calendar_event_ref",
                target_id=reference.id,
                metadata={"scope": action.scope, "outcome": "succeeded"},
            )
    elif event is not None:
        await _write_reference(db, connection, calendar, action, event_id, event.etag)


async def _mark_stale(db: AsyncSession, action: GoogleCalendarActionRow, code: str) -> None:
    action.status = "stale"
    action.completed_at = utcnow()
    action.failure_code = code


async def resolve_action(
    db: AsyncSession,
    settings: Settings,
    principal: DevicePrincipal,
    provider: service.GoogleProvider,
    action_id: UUID,
    action_digest: str,
) -> GoogleCalendarActionView:
    action = (
        await db.execute(
            select(GoogleCalendarActionRow)
            .where(
                GoogleCalendarActionRow.id == action_id,
                GoogleCalendarActionRow.owner_id == principal.user.id,
                GoogleCalendarActionRow.family_id == principal.family.id,
            )
            .with_for_update()
        )
    ).scalar_one_or_none()
    if action is None:
        raise _not_found()
    if action.status == "succeeded":
        return await action_view(db, action)
    if action.status not in {"pending", "outcome_unknown"}:
        return await action_view(db, action)
    if action.action_digest != action_digest:
        raise ApiError(409, ErrorCode.INTERACTION_STALE, "Calendar confirmation changed")
    if action.expires_at <= utcnow():
        action.status = "expired"
        action.completed_at = utcnow()
        await db.commit()
        return await action_view(db, action)

    connection, calendar = await _calendar_context(db, principal, action.calendar_id)
    access_token = await _access_token(db, settings, provider, connection)
    snapshot = action.snapshot or {}
    target_event_id = snapshot.get("target_event_id")
    before_snapshot = snapshot.get("before_event")
    before_event = None
    if action.operation != "create":
        if not isinstance(target_event_id, str) or not isinstance(before_snapshot, dict):
            raise ApiError(409, ErrorCode.INTERACTION_STALE, "Calendar confirmation is incomplete")
        try:
            before_event = await provider.get_event(
                access_token, calendar.provider_calendar_id, target_event_id
            )
        except GoogleProviderError as exc:
            if exc.unauthorized:
                await _require_reauthorization(db, connection)
                raise ApiError(
                    409, ErrorCode.CONFLICT, "Google access must be reauthorized"
                ) from None
            raise _provider_unavailable() from None
        if action.status == "outcome_unknown":
            if (
                action.operation == "reschedule"
                and before_event is not None
                and _matches_proposed(before_event, snapshot, action.id)
            ):
                await _complete_action(
                    db, connection, calendar, action, before_event, target_event_id
                )
                await db.commit()
                return await action_view(db, action)
            if action.operation == "cancel" and (
                before_event is None or before_event.status == "cancelled"
            ):
                await _complete_action(db, connection, calendar, action, None, target_event_id)
                await db.commit()
                return await action_view(db, action)
        if (
            before_event is None
            or before_event.status != "confirmed"
            or before_event.etag != before_snapshot["etag"]
        ):
            await _mark_stale(db, action, "google_event_changed")
            await db.commit()
            return await action_view(db, action)
        selected_snapshot = snapshot.get("selected_event")
        if isinstance(selected_snapshot, dict):
            selected_event_id = selected_snapshot.get("event_id")
            selected_etag = selected_snapshot.get("etag")
            if not isinstance(selected_event_id, str) or not isinstance(selected_etag, str):
                raise ApiError(
                    409, ErrorCode.INTERACTION_STALE, "Calendar confirmation is incomplete"
                )
            try:
                selected_event = await provider.get_event(
                    access_token, calendar.provider_calendar_id, selected_event_id
                )
            except GoogleProviderError as exc:
                if exc.unauthorized:
                    await _require_reauthorization(db, connection)
                    raise ApiError(
                        409, ErrorCode.CONFLICT, "Google access must be reauthorized"
                    ) from None
                raise _provider_unavailable() from None
            if (
                selected_event is None
                or selected_event.status != "confirmed"
                or selected_event.etag != selected_etag
            ):
                await _mark_stale(db, action, "google_event_changed")
                await db.commit()
                return await action_view(db, action)

    if action.operation != "cancel":
        proposed_start = datetime.fromisoformat(snapshot["proposed_start_at"])
        proposed_end = datetime.fromisoformat(snapshot["proposed_end_at"])
        excluded = {target_event_id} if target_event_id else set()
        if action.operation == "create":
            excluded.add(action.id.hex)
        if before_event is not None and before_event.recurring_event_id is not None:
            excluded.add(before_event.recurring_event_id)
        try:
            current_conflicts = await _conflicts(
                provider,
                access_token,
                calendar,
                proposed_start,
                proposed_end,
                excluded,
            )
        except GoogleProviderError:
            raise _provider_unavailable() from None
        initial = {(item["event_id"], item["etag"]) for item in snapshot.get("conflicts", [])}
        current = {(item["event_id"], item["etag"]) for item in current_conflicts}
        if current != initial:
            await _mark_stale(db, action, "google_conflicts_changed")
            await db.commit()
            return await action_view(db, action)

    event_id = target_event_id if target_event_id is not None else action.id.hex
    if action.operation == "create":
        try:
            current_event = await provider.get_event(
                access_token, calendar.provider_calendar_id, event_id
            )
        except GoogleProviderError as exc:
            action.status = "outcome_unknown"
            action.failure_code = exc.code
            await db.commit()
            return await action_view(db, action)
        if current_event is not None:
            if current_event.action_marker == str(action.id):
                await _complete_action(db, connection, calendar, action, current_event, event_id)
                await db.commit()
                return await action_view(db, action)
            await _mark_stale(db, action, "google_event_id_conflict")
            await db.commit()
            return await action_view(db, action)

    payload: dict[str, Any] = {}
    if action.operation in {"create", "reschedule"}:
        payload = {
            "start": {
                "dateTime": snapshot["proposed_start_at"],
                "timeZone": snapshot["proposed_timezone"],
            },
            "end": {
                "dateTime": snapshot["proposed_end_at"],
                "timeZone": snapshot["proposed_timezone"],
            },
        }
        if snapshot.get("proposed_summary") is not None:
            payload["summary"] = snapshot["proposed_summary"]
        if action.operation == "create":
            payload["extendedProperties"] = {"private": {"miveralta_action": str(action.id)}}

    try:
        if action.operation == "create":
            result = await provider.create_event(
                access_token, calendar.provider_calendar_id, event_id, payload
            )
        elif action.operation == "reschedule":
            assert before_event is not None
            result = await provider.patch_event(
                access_token,
                calendar.provider_calendar_id,
                event_id,
                before_event.etag,
                payload,
            )
        else:
            assert before_event is not None
            await provider.delete_event(
                access_token,
                calendar.provider_calendar_id,
                event_id,
                before_event.etag,
            )
            result = None
    except GoogleProviderError as exc:
        if exc.code == "google_conflict":
            await _mark_stale(db, action, "google_event_changed")
            await db.commit()
            return await action_view(db, action)
        if exc.code not in {"google_timeout", "google_unavailable"}:
            action.status = "failed"
            action.completed_at = utcnow()
            action.failure_code = exc.code
            await db.commit()
            return await action_view(db, action)
        try:
            current_event = await provider.get_event(
                access_token, calendar.provider_calendar_id, event_id
            )
        except GoogleProviderError:
            action.status = "outcome_unknown"
            action.failure_code = exc.code
            await db.commit()
            return await action_view(db, action)
        if action.operation == "create":
            if current_event is not None and current_event.action_marker == str(action.id):
                result = current_event
            elif current_event is None:
                action.status = "outcome_unknown"
                action.failure_code = exc.code
                await db.commit()
                return await action_view(db, action)
            else:
                await _mark_stale(db, action, "google_event_id_conflict")
                await db.commit()
                return await action_view(db, action)
        elif action.operation == "reschedule":
            if current_event is not None and _matches_proposed(current_event, snapshot, action.id):
                result = current_event
            else:
                await _mark_stale(db, action, "google_event_changed")
                await db.commit()
                return await action_view(db, action)
        else:
            if current_event is None or current_event.status == "cancelled":
                result = None
            else:
                await _mark_stale(db, action, "google_event_changed")
                await db.commit()
                return await action_view(db, action)

    await _complete_action(db, connection, calendar, action, result, event_id)
    await db.commit()
    return await action_view(db, action)
