from datetime import date
from typing import Any

import httpx

from app.domains.movies.contracts import (
    MovieSafeAddRequest,
    MovieSafeAddResult,
    TMDBCandidate,
    TMDBType,
)

CATALOG_API_PREFIX = "/api/integrations/miveralta/v1"
TMDB_BASE_URL = "https://api.themoviedb.org/3"
TMDB_IMAGE_BASE_URL = "https://image.tmdb.org/t/p/w500"


class MovieProviderError(Exception):
    def __init__(self, code: str) -> None:
        self.code = code
        super().__init__(code)


class TMDBClient:
    def __init__(self, api_key: str, client: httpx.AsyncClient) -> None:
        self.api_key = api_key
        self.client = client

    async def search(self, query: str, language: str = "ru-RU") -> list[TMDBCandidate]:
        response = await self._request(
            "GET",
            f"{TMDB_BASE_URL}/search/multi",
            params={"api_key": self.api_key, "query": query, "language": language},
        )
        try:
            data = response.json()
            results = data["results"]
            if not isinstance(results, list):
                raise ValueError("results must be a list")
            return [candidate for item in results if (candidate := self._candidate(item))]
        except (KeyError, TypeError, ValueError):
            raise MovieProviderError("tmdb_invalid_response") from None

    async def details(self, tmdb_type: TMDBType, tmdb_id: int) -> TMDBCandidate:
        endpoint = "movie" if tmdb_type == "movie" else "tv"
        response = await self._request(
            "GET",
            f"{TMDB_BASE_URL}/{endpoint}/{tmdb_id}",
            params={"api_key": self.api_key, "language": "ru-RU"},
        )
        try:
            data = response.json()
            if not isinstance(data, dict):
                raise ValueError("details must be an object")
            value = dict(data)
            value["media_type"] = tmdb_type
            candidate = self._candidate(value)
            if candidate is None:
                raise ValueError("details did not contain a supported media type")
            return candidate
        except (TypeError, ValueError):
            raise MovieProviderError("tmdb_invalid_response") from None

    async def _request(self, method: str, url: str, **kwargs: Any) -> httpx.Response:
        try:
            response = await self.client.request(method, url, **kwargs)
        except httpx.TimeoutException:
            raise MovieProviderError("tmdb_timeout") from None
        except httpx.RequestError:
            raise MovieProviderError("tmdb_unavailable") from None
        if response.status_code == 429 or response.status_code >= 500:
            raise MovieProviderError("tmdb_unavailable")
        if not response.is_success:
            raise MovieProviderError("tmdb_rejected")
        return response

    @staticmethod
    def _candidate(value: object) -> TMDBCandidate | None:
        if not isinstance(value, dict):
            raise ValueError("result must be an object")
        media_type = value.get("media_type")
        if media_type not in {"movie", "tv"}:
            return None
        tmdb_id = value.get("id")
        title = value.get("title") if media_type == "movie" else value.get("name")
        release_date = (
            value.get("release_date") if media_type == "movie" else value.get("first_air_date")
        )
        if not isinstance(tmdb_id, int) or not isinstance(title, str) or not title.strip():
            raise ValueError("result has no valid identity or title")
        year = None
        if isinstance(release_date, str) and release_date:
            try:
                year = date.fromisoformat(release_date[:10]).year
            except ValueError:
                raise ValueError("result has an invalid release date") from None
        poster_path = value.get("poster_path")
        if poster_path is not None and not isinstance(poster_path, str):
            raise ValueError("result has an invalid poster path")
        poster_url = f"{TMDB_IMAGE_BASE_URL}{poster_path}" if poster_path else None
        overview = value.get("overview")
        if overview is not None and not isinstance(overview, str):
            raise ValueError("result has an invalid overview")
        return TMDBCandidate(
            tmdb_id=tmdb_id,
            tmdb_type=media_type,
            title=title.strip(),
            year=year,
            overview=overview,
            poster_url=poster_url,
        )


class MovieCatalogClient:
    def __init__(self, base_url: str, token: str, client: httpx.AsyncClient) -> None:
        self.base_url = base_url.rstrip("/")
        self.token = token
        self.client = client

    def _headers(self, member_id: str | None = None) -> dict[str, str]:
        headers = {"Authorization": f"Bearer {self.token}"}
        if member_id is not None:
            headers["X-Miveralta-Member-ID"] = member_id
        return headers

    async def lookup(self, tmdb_type: TMDBType, tmdb_id: int) -> MovieSafeAddResult | None:
        try:
            response = await self.client.get(
                f"{self.base_url}{CATALOG_API_PREFIX}/media/tmdb/{tmdb_type}/{tmdb_id}",
                headers=self._headers(),
            )
        except httpx.TimeoutException:
            raise MovieProviderError("movies_timeout") from None
        except httpx.RequestError:
            raise MovieProviderError("movies_unavailable") from None
        if response.status_code == 404:
            return None
        self._raise_for_status(response)
        try:
            return MovieSafeAddResult.model_validate(response.json())
        except (ValueError, TypeError):
            raise MovieProviderError("movies_invalid_response") from None

    async def safe_add(
        self,
        payload: MovieSafeAddRequest,
        idempotency_key: str,
        member_id: str,
    ) -> MovieSafeAddResult:
        headers = self._headers(member_id)
        headers["Idempotency-Key"] = idempotency_key
        try:
            response = await self.client.post(
                f"{self.base_url}{CATALOG_API_PREFIX}/media",
                headers=headers,
                json=payload.model_dump(mode="json"),
            )
        except httpx.TimeoutException:
            raise MovieProviderError("movies_timeout") from None
        except httpx.RequestError:
            raise MovieProviderError("movies_unavailable") from None
        self._raise_for_status(response)
        try:
            return MovieSafeAddResult.model_validate(response.json())
        except (ValueError, TypeError):
            raise MovieProviderError("movies_invalid_response") from None

    @staticmethod
    def _raise_for_status(response: httpx.Response) -> None:
        if response.status_code in {401, 403}:
            raise MovieProviderError("movies_unauthorized")
        if response.status_code == 409:
            raise MovieProviderError("movies_conflict")
        if response.status_code == 429 or response.status_code >= 500:
            raise MovieProviderError("movies_unavailable")
        if not response.is_success:
            raise MovieProviderError("movies_rejected")
