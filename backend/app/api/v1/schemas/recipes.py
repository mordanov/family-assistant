from typing import Literal
from uuid import UUID

from pydantic import AnyHttpUrl

from app.api.v1.schemas.common import ApiModel
from app.domains.recipes.contracts import KitchenRecipeCreate, KitchenRecipeDetails


class RecipeDraftView(ApiModel):
    id: UUID
    recipe: KitchenRecipeCreate
    title: str
    source_url: AnyHttpUrl | None
    visibility: Literal["private"]
    status: Literal["draft", "not_saved", "saved"]
    missing_fields: list[str]
    partner_recipe_id: int | None
    partner_version: int | None
    partner_canonical_url: AnyHttpUrl | None
    failure_code: str | None


class RecipeRefreshView(ApiModel):
    draft: RecipeDraftView
    current_recipe: KitchenRecipeDetails
