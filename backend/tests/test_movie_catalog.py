from uuid import UUID

import httpx
import pytest

from app.domains.movies.client import (
    MovieCatalogClient,
    MovieProviderError,
    TMDBClient,
)
from app.domains.movies.contracts import MovieSafeAddRequest, MovieSafeAddResult
from app.domains.movies.service import add_movie_safely


@pytest.mark.asyncio
async def test_tmdb_search_keeps_movie_and_tv_identities_separate() -> None:
    async def respond(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/3/search/multi"
        assert request.url.params["query"] == "Dune"
        return httpx.Response(
            200,
            json={
                "results": [
                    {"id": 1, "media_type": "movie", "title": "Dune", "release_date": "2021-10-22"},
                    {"id": 1, "media_type": "tv", "name": "Dune", "first_air_date": "2000-12-03"},
                    {"id": 2, "media_type": "person", "name": "Dune"},
                ]
            },
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as http:
        results = await TMDBClient("tmdb-key", http).search("Dune", "en-US")

    assert [(item.tmdb_type, item.tmdb_id, item.year) for item in results] == [
        ("movie", 1, 2021),
        ("tv", 1, 2000),
    ]


@pytest.mark.asyncio
async def test_movie_catalog_lookup_and_add_use_published_headers_and_contract() -> None:
    media_id = UUID("018f3f53-c8f4-7a41-a24c-fde4c8dd10f7")
    calls: list[httpx.Request] = []

    async def respond(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        if request.method == "GET":
            return httpx.Response(404)
        assert request.headers["Authorization"] == "Bearer service-token"
        assert request.headers["Idempotency-Key"] == "request-1"
        assert request.headers["X-Miveralta-Member-ID"] == "member-1"
        assert request.read() == (
            b'{"tmdb_id":550,"tmdb_type":"movie","category":"family_movie","cartoon_subtype":null}'
        )
        return httpx.Response(
            201,
            json={
                "media_id": str(media_id),
                "created": True,
                "canonical_url": f"https://movies.example.test/media/{media_id}",
            },
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as http:
        client = MovieCatalogClient("https://movies.example.test", "service-token", http)
        existing = await client.lookup("movie", 550)
        added = await client.safe_add(
            MovieSafeAddRequest(
                tmdb_id=550,
                tmdb_type="movie",
                category="family_movie",
            ),
            "request-1",
            "member-1",
        )

    assert existing is None
    assert isinstance(added, MovieSafeAddResult)
    assert added.media_id == media_id
    assert len(calls) == 2
    assert calls[0].url.path.endswith("/media/tmdb/movie/550")
    assert calls[1].url.path.endswith("/media")


@pytest.mark.asyncio
async def test_movie_catalog_client_surfaces_timeout_without_success_fallback() -> None:
    async def timeout(_: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("upstream timeout")

    async with httpx.AsyncClient(transport=httpx.MockTransport(timeout)) as http:
        client = MovieCatalogClient("https://movies.example.test", "service-token", http)
        with pytest.raises(MovieProviderError, match="timeout"):
            await client.lookup("tv", 550)


@pytest.mark.asyncio
async def test_safe_add_reconciles_timeout_before_retrying() -> None:
    media_id = UUID("018f3f53-c8f4-7a41-a24c-fde4c8dd10f7")
    post_count = 0
    lookup_count = 0

    async def respond(request: httpx.Request) -> httpx.Response:
        nonlocal lookup_count, post_count
        if request.method == "GET":
            lookup_count += 1
            if lookup_count == 1:
                return httpx.Response(404)
            return httpx.Response(
                200,
                json={
                    "media_id": str(media_id),
                    "created": False,
                    "canonical_url": f"https://movies.example.test/media/{media_id}",
                },
            )
        post_count += 1
        raise httpx.ReadTimeout("response lost after creation")

    async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as http:
        client = MovieCatalogClient("https://movies.example.test", "service-token", http)
        result = await add_movie_safely(
            client,
            MovieSafeAddRequest(
                tmdb_id=550,
                tmdb_type="movie",
                category="family_movie",
            ),
            "request-2",
            "member-2",
        )

    assert result.media_id == media_id
    assert post_count == 1
    assert lookup_count == 2
