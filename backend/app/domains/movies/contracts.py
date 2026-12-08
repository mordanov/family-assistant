from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import AnyHttpUrl, Field

from app.api.v1.schemas.common import ApiModel

TMDBType = Literal["movie", "tv"]
MovieCategory = Literal[
    "kids_series",
    "adult_series",
    "family_movie",
    "adult_movie",
    "cartoon",
]
CartoonSubtype = Literal["disney", "pixar", "soviet", "russian", "other"]


class MovieSafeAddRequest(ApiModel):
    tmdb_id: int = Field(gt=0)
    tmdb_type: TMDBType
    category: MovieCategory
    cartoon_subtype: CartoonSubtype | None = None


class MovieSafeAddResult(ApiModel):
    media_id: UUID
    created: bool
    canonical_url: AnyHttpUrl


class TMDBCandidate(ApiModel):
    tmdb_id: int = Field(gt=0)
    tmdb_type: TMDBType
    title: str = Field(min_length=1, max_length=500)
    year: int | None = Field(default=None, ge=1870, le=2200)
    overview: str | None = Field(default=None, max_length=5_000)
    poster_url: AnyHttpUrl | None = None


class MovieSearchResult(ApiModel):
    candidate: TMDBCandidate
    existing: MovieSafeAddResult | None = None


class MovieConfirmationCreate(MovieSafeAddRequest):
    pass


class MovieConfirmationResolve(ApiModel):
    action_digest: str = Field(min_length=64, max_length=64)


class MovieConfirmation(ApiModel):
    id: UUID
    tmdb_id: int
    tmdb_type: TMDBType
    category: MovieCategory
    cartoon_subtype: CartoonSubtype | None
    status: Literal["pending", "succeeded", "cancelled", "expired"]
    action_digest: str
    expires_at: datetime
    result: MovieSafeAddResult | None = None
    failure_code: str | None = None
