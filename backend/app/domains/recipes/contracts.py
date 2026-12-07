from typing import Literal
from uuid import UUID

from pydantic import AnyHttpUrl, Field

from app.api.v1.schemas.common import ApiModel, Page


class Ingredient(ApiModel):
    name: str = Field(min_length=1, max_length=200)
    quantity: str | None = Field(default=None, max_length=80)
    unit: str | None = Field(default=None, max_length=40)


class KitchenRecipeCreate(ApiModel):
    title: str = Field(min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=2_000)
    ingredients: list[Ingredient] = Field(default_factory=list, max_length=100)
    instructions: list[str] = Field(default_factory=list, max_length=100)
    preparation_minutes: int | None = Field(default=None, ge=0, le=1440)
    cooking_minutes: int | None = Field(default=None, ge=0, le=1440)
    categories: list[str] = Field(default_factory=list, max_length=30)
    visibility: Literal["private", "family"]
    source_url: AnyHttpUrl | None = None
    attribution: str | None = Field(default=None, max_length=500)


class KitchenRecipeWireRecipe(ApiModel):
    title: str = Field(min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=2_000)
    ingredients: list[Ingredient] = Field(min_length=1, max_length=100)
    instructions: list[str] = Field(min_length=1, max_length=100)
    prep_minutes: int | None = Field(default=None, ge=0, le=1_440)
    cook_minutes: int | None = Field(default=None, ge=0, le=1_440)
    categories: list[str] = Field(default_factory=list)
    visibility: Literal["private", "family"]
    source_url: AnyHttpUrl | None = None
    attribution: str | None = None


class KitchenRecipeRef(ApiModel):
    recipe_id: int = Field(gt=0)
    version: int = Field(ge=1)
    visibility: Literal["private", "family"]
    canonical_url: AnyHttpUrl


class KitchenRecipeDetails(ApiModel):
    reference: KitchenRecipeRef
    recipe: KitchenRecipeCreate


KitchenRecipePage = Page[KitchenRecipeRef]


class MovieSafeAddRequest(ApiModel):
    tmdb_id: int = Field(gt=0)
    tmdb_type: Literal["movie", "tv"]
    category: str = Field(min_length=1, max_length=80)
    cartoon_subtype: str | None = Field(default=None, max_length=80)


class MovieSafeAddResult(ApiModel):
    media_id: UUID
    created: bool
    canonical_url: AnyHttpUrl
