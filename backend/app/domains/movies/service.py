import json
from datetime import datetime, timedelta
from hashlib import sha256
from typing import Protocol
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import ApiError, ErrorCode
from app.core.ids import uuid7
from app.domains.identity.content_access import ContentAccess, record_or_404
from app.domains.movies.client import MovieCatalogClient, MovieProviderError
from app.domains.movies.contracts import (
    MovieConfirmation,
    MovieSafeAddRequest,
    MovieSafeAddResult,
    MovieSearchResult,
    TMDBCandidate,
)
from app.domains.movies.models import MovieActionRow

CONFIRMATION_TTL = timedelta(minutes=15)
AMBIGUOUS_CATALOG_ERRORS = {"movies_timeout", "movies_unavailable"}


class TMDBSearch(Protocol):
    async def search(self, query: str, language: str) -> list[TMDBCandidate]: ...


async def add_movie_safely(
    client: MovieCatalogClient,
    payload: MovieSafeAddRequest,
    idempotency_key: str,
    member_id: str,
) -> MovieSafeAddResult:
    existing = await client.lookup(payload.tmdb_type, payload.tmdb_id)
    if existing is not None:
        return existing

    try:
        return await client.safe_add(payload, idempotency_key, member_id)
    except MovieProviderError as exc:
        if exc.code not in AMBIGUOUS_CATALOG_ERRORS:
            raise

    reconciled = await client.lookup(payload.tmdb_type, payload.tmdb_id)
    if reconciled is not None:
        return reconciled

    try:
        return await client.safe_add(payload, idempotency_key, member_id)
    except MovieProviderError as exc:
        if exc.code not in AMBIGUOUS_CATALOG_ERRORS:
            raise

    reconciled = await client.lookup(payload.tmdb_type, payload.tmdb_id)
    if reconciled is not None:
        return reconciled
    raise MovieProviderError("movies_outcome_unknown")


async def search_movies(
    tmdb: TMDBSearch,
    catalog: MovieCatalogClient,
    query: str,
    language: str,
) -> list[MovieSearchResult]:
    candidates = await tmdb.search(query, language)
    results: list[MovieSearchResult] = []
    for candidate in candidates[:10]:
        existing = await catalog.lookup(candidate.tmdb_type, candidate.tmdb_id)
        results.append(MovieSearchResult(candidate=candidate, existing=existing))
    return results


def _request_hash(payload: MovieSafeAddRequest) -> str:
    return sha256(payload.model_dump_json().encode()).hexdigest()


def _action_digest(
    action_id: UUID,
    family_id: UUID,
    owner_id: UUID,
    payload: MovieSafeAddRequest,
    expires_at: datetime,
) -> str:
    snapshot = {
        "id": str(action_id),
        "family_id": str(family_id),
        "owner_id": str(owner_id),
        "payload": payload.model_dump(mode="json"),
        "expires_at": expires_at.isoformat(),
    }
    return sha256(json.dumps(snapshot, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def confirmation_view(row: MovieActionRow) -> MovieConfirmation:
    result = (
        MovieSafeAddResult(
            media_id=row.result_media_id,
            created=row.result_created or False,
            canonical_url=row.result_canonical_url,
        )
        if row.result_media_id is not None and row.result_canonical_url is not None
        else None
    )
    return MovieConfirmation(
        id=row.id,
        tmdb_id=row.tmdb_id,
        tmdb_type=row.tmdb_type,
        category=row.category,
        cartoon_subtype=row.cartoon_subtype,
        status=row.status,
        action_digest=row.action_digest,
        expires_at=row.expires_at,
        result=result,
        failure_code=row.failure_code,
    )


async def stage_confirmation(
    db: AsyncSession,
    access: ContentAccess,
    payload: MovieSafeAddRequest,
    idempotency_key: UUID,
    now: datetime,
) -> tuple[MovieActionRow, bool]:
    request_hash = _request_hash(payload)
    existing = await db.scalar(
        select(MovieActionRow)
        .where(
            MovieActionRow.owner_id == access.member_id,
            MovieActionRow.idempotency_key == idempotency_key,
        )
        .with_for_update()
    )
    if existing is not None:
        if existing.request_hash != request_hash:
            raise ApiError(409, ErrorCode.IDEMPOTENCY_KEY_REUSED, "Idempotency key already used")
        return existing, True

    action_id = uuid7()
    expires_at = now + CONFIRMATION_TTL
    row = MovieActionRow(
        id=action_id,
        family_id=access.family_id,
        owner_id=access.member_id,
        tmdb_id=payload.tmdb_id,
        tmdb_type=payload.tmdb_type,
        category=payload.category,
        cartoon_subtype=payload.cartoon_subtype,
        request_hash=request_hash,
        idempotency_key=idempotency_key,
        action_digest=_action_digest(
            action_id, access.family_id, access.member_id, payload, expires_at
        ),
        status="pending",
        expires_at=expires_at,
    )
    db.add(row)
    await db.flush()
    return row, False


async def get_confirmation(
    db: AsyncSession,
    access: ContentAccess,
    action_id: UUID,
    *,
    lock: bool = False,
) -> MovieActionRow:
    query = select(MovieActionRow).where(
        MovieActionRow.id == action_id,
        MovieActionRow.family_id == access.family_id,
        MovieActionRow.owner_id == access.member_id,
    )
    if lock:
        query = query.with_for_update()
    return record_or_404(await db.scalar(query))


async def confirm_movie(
    db: AsyncSession,
    access: ContentAccess,
    row: MovieActionRow,
    action_digest: str,
    client: MovieCatalogClient,
    now: datetime,
) -> MovieConfirmation:
    if row.status == "succeeded":
        return confirmation_view(row)
    if row.status != "pending":
        raise ApiError(409, ErrorCode.INTERACTION_STALE, "Movie confirmation is no longer pending")
    if row.expires_at <= now:
        row.status = "expired"
        row.completed_at = now
        return confirmation_view(row)

    payload = MovieSafeAddRequest(
        tmdb_id=row.tmdb_id,
        tmdb_type=row.tmdb_type,
        category=row.category,
        cartoon_subtype=row.cartoon_subtype,
    )
    expected = _action_digest(row.id, row.family_id, row.owner_id, payload, row.expires_at)
    if action_digest != expected or action_digest != row.action_digest:
        raise ApiError(409, ErrorCode.INTERACTION_STALE, "Movie confirmation changed")
    if row.family_id != access.family_id or row.owner_id != access.member_id:
        raise ApiError(404, ErrorCode.NOT_FOUND, "Not found")

    row.failure_code = None
    try:
        result = await add_movie_safely(
            client, payload, str(row.idempotency_key), str(access.member_id)
        )
    except MovieProviderError as exc:
        row.failure_code = exc.code
        return confirmation_view(row)

    row.status = "succeeded"
    row.result_media_id = result.media_id
    row.result_created = result.created
    row.result_canonical_url = str(result.canonical_url)
    row.completed_at = now
    return confirmation_view(row)


async def cancel_confirmation(
    db: AsyncSession,
    access: ContentAccess,
    row: MovieActionRow,
    now: datetime,
) -> MovieConfirmation:
    if row.status == "pending":
        row.status = "cancelled"
        row.completed_at = now
    return confirmation_view(row)
