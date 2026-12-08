from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Annotated, Literal
from uuid import UUID

import httpx
from fastapi import APIRouter, Query, Request, Response, status

from app.api.v1.deps import AppSettings, DbSession, MemberContent
from app.api.v1.schemas.common import ERROR_RESPONSES
from app.api.v1.security import IdempotencyKey
from app.core.clock import utcnow
from app.core.config import Settings
from app.core.errors import ApiError, ErrorCode
from app.domains.movies import service
from app.domains.movies.client import MovieCatalogClient, MovieProviderError, TMDBClient
from app.domains.movies.contracts import (
    MovieConfirmation,
    MovieConfirmationResolve,
    MovieSafeAddRequest,
    MovieSearchResult,
)
from app.domains.movies.models import MovieActionRow

router = APIRouter(prefix="/api/v1/movies", tags=["movies"], responses=ERROR_RESPONSES)


@asynccontextmanager
async def _movie_clients(
    request: Request,
    settings: Settings,
) -> AsyncIterator[tuple[TMDBClient, MovieCatalogClient]]:
    injected_tmdb = getattr(request.app.state, "tmdb_client", None)
    injected_catalog = getattr(request.app.state, "movie_catalog_client", None)
    if injected_tmdb is not None and injected_catalog is not None:
        yield injected_tmdb, injected_catalog
        return
    if settings.tmdb_api_key is None:
        raise ApiError(503, ErrorCode.UNAVAILABLE, "TMDB is not configured")
    if settings.movies_base_url is None or settings.movies_token is None:
        raise ApiError(503, ErrorCode.UNAVAILABLE, "Movie Catalog is not configured")
    async with (
        httpx.AsyncClient(timeout=10, trust_env=False) as tmdb_http,
        httpx.AsyncClient(timeout=10, trust_env=False) as catalog_http,
    ):
        yield (
            TMDBClient(settings.tmdb_api_key.get_secret_value(), tmdb_http),
            MovieCatalogClient(
                str(settings.movies_base_url),
                settings.movies_token.get_secret_value(),
                catalog_http,
            ),
        )


def _provider_error(error: MovieProviderError) -> ApiError:
    if error.code == "tmdb_rejected":
        return ApiError(502, ErrorCode.UNAVAILABLE, "TMDB rejected the request")
    if error.code in {"movies_unauthorized", "movies_rejected"}:
        return ApiError(502, ErrorCode.UNAVAILABLE, "Movie Catalog rejected the request")
    return ApiError(503, ErrorCode.UNAVAILABLE, "Movie provider is unavailable")


@router.get("/search", response_model=list[MovieSearchResult])
async def search(
    query: Annotated[str, Query(alias="q", min_length=1, max_length=160)],
    access: MemberContent,
    request: Request,
    settings: AppSettings,
    language: Literal["ru-RU", "en-US"] = "ru-RU",
) -> list[MovieSearchResult]:
    async with _movie_clients(request, settings) as (tmdb, catalog):
        try:
            return await service.search_movies(tmdb, catalog, query.strip(), language)
        except MovieProviderError as exc:
            raise _provider_error(exc) from None


@router.post(
    "/confirmations",
    status_code=status.HTTP_201_CREATED,
    response_model=MovieConfirmation,
)
async def create_confirmation(
    body: MovieSafeAddRequest,
    access: MemberContent,
    idempotency_key: IdempotencyKey,
    db: DbSession,
    request: Request,
    settings: AppSettings,
    response: Response,
) -> MovieConfirmation:
    now = utcnow()
    async with _movie_clients(request, settings) as (tmdb, _):
        try:
            candidate = await tmdb.details(body.tmdb_type, body.tmdb_id)
        except MovieProviderError as exc:
            raise _provider_error(exc) from None
    if candidate.tmdb_id != body.tmdb_id or candidate.tmdb_type != body.tmdb_type:
        raise ApiError(502, ErrorCode.UNAVAILABLE, "TMDB returned a different movie identity")
    row, replay = await service.stage_confirmation(db, access, body, idempotency_key, now)
    if replay:
        response.status_code = status.HTTP_200_OK
    await db.commit()
    return service.confirmation_view(row)


@router.post(
    "/confirmations/{action_id}/resolve",
    response_model=MovieConfirmation,
)
async def resolve_confirmation(
    action_id: UUID,
    body: MovieConfirmationResolve,
    access: MemberContent,
    db: DbSession,
    request: Request,
    settings: AppSettings,
) -> MovieConfirmation:
    row = await service.get_confirmation(db, access, action_id, lock=True)
    async with _movie_clients(request, settings) as (_, catalog):
        result = await service.confirm_movie(db, access, row, body.action_digest, catalog, utcnow())
    await db.commit()
    return result


@router.delete(
    "/confirmations/{action_id}",
    response_model=MovieConfirmation,
)
async def cancel_confirmation(
    action_id: UUID,
    access: MemberContent,
    db: DbSession,
) -> MovieConfirmation:
    row: MovieActionRow = await service.get_confirmation(db, access, action_id, lock=True)
    result = await service.cancel_confirmation(db, access, row, utcnow())
    await db.commit()
    return result
