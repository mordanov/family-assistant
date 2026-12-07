from typing import Any, Protocol
from uuid import UUID

import httpx

from app.api.v1.schemas.common import Page
from app.domains.recipes.contracts import (
    KitchenRecipeCreate,
    KitchenRecipeDetails,
    KitchenRecipeRef,
    KitchenRecipeWireRecipe,
)

API_PREFIX = "/api/integrations/miveralta/v1/recipes"


class KitchenClientError(Exception):
    def __init__(self, code: str) -> None:
        self.code = code
        super().__init__(code)


class KitchenClient(Protocol):
    async def create_recipe(
        self,
        family_id: UUID,
        member_id: UUID,
        idempotency_key: UUID,
        payload: KitchenRecipeCreate,
    ) -> KitchenRecipeRef: ...

    async def search_recipes(
        self, family_id: UUID, member_id: UUID, query: str, cursor: str | None
    ) -> Page[KitchenRecipeRef]: ...

    async def edit_recipe(
        self,
        family_id: UUID,
        member_id: UUID,
        recipe_id: int,
        version: int,
        payload: KitchenRecipeCreate,
    ) -> KitchenRecipeRef: ...

    async def get_recipe(
        self, family_id: UUID, member_id: UUID, recipe_id: int
    ) -> KitchenRecipeDetails: ...


class FamilyKitchenClient:
    def __init__(self, base_url: str, token: str, client: httpx.AsyncClient) -> None:
        self.base_url = base_url.rstrip("/")
        self.token = token
        self.client = client

    def _headers(self, family_id: UUID, member_id: UUID) -> dict[str, str]:
        return {
            "Authorization": f"Bearer {self.token}",
            "X-Miveralta-Family-ID": str(family_id),
            "X-Miveralta-Member-ID": str(member_id),
        }

    async def create_recipe(
        self,
        family_id: UUID,
        member_id: UUID,
        idempotency_key: UUID,
        payload: KitchenRecipeCreate,
    ) -> KitchenRecipeRef:
        headers = self._headers(family_id, member_id)
        headers["Idempotency-Key"] = str(idempotency_key)
        response = await self._request(
            "POST",
            f"{self.base_url}{API_PREFIX}",
            headers=headers,
            json=self._recipe_payload(payload),
        )
        return self._recipe_ref(response)

    async def search_recipes(
        self, family_id: UUID, member_id: UUID, query: str, cursor: str | None
    ) -> Page[KitchenRecipeRef]:
        response = await self._request(
            "GET",
            f"{self.base_url}{API_PREFIX}",
            headers=self._headers(family_id, member_id),
            params={"q": query, "cursor": cursor, "limit": 50},
        )
        try:
            return Page[KitchenRecipeRef].model_validate(response.json())
        except (ValueError, TypeError):
            raise KitchenClientError("invalid_response") from None

    async def edit_recipe(
        self,
        family_id: UUID,
        member_id: UUID,
        recipe_id: int,
        version: int,
        payload: KitchenRecipeCreate,
    ) -> KitchenRecipeRef:
        headers = self._headers(family_id, member_id)
        headers["If-Match"] = str(version)
        response = await self._request(
            "PATCH",
            f"{self.base_url}{API_PREFIX}/{recipe_id}",
            headers=headers,
            json=self._recipe_payload(payload),
        )
        return self._recipe_ref(response)

    async def get_recipe(
        self, family_id: UUID, member_id: UUID, recipe_id: int
    ) -> KitchenRecipeDetails:
        response = await self._request(
            "GET",
            f"{self.base_url}{API_PREFIX}/{recipe_id}",
            headers=self._headers(family_id, member_id),
        )
        try:
            data = response.json()
            fields = set(KitchenRecipeRef.model_fields) | set(KitchenRecipeWireRecipe.model_fields)
            if not isinstance(data, dict) or set(data).difference(fields):
                raise ValueError("unknown Kitchen recipe detail fields")
            reference = KitchenRecipeRef.model_validate(
                {field: data[field] for field in KitchenRecipeRef.model_fields if field in data}
            )
            wire_recipe = KitchenRecipeWireRecipe.model_validate(
                {
                    field: data[field]
                    for field in KitchenRecipeWireRecipe.model_fields
                    if field in data
                }
            )
            recipe_data = wire_recipe.model_dump(
                mode="json", exclude={"prep_minutes", "cook_minutes"}
            )
            recipe_data["preparation_minutes"] = wire_recipe.prep_minutes
            recipe_data["cooking_minutes"] = wire_recipe.cook_minutes
            recipe = KitchenRecipeCreate.model_validate(recipe_data)
            return KitchenRecipeDetails(reference=reference, recipe=recipe)
        except (ValueError, TypeError):
            raise KitchenClientError("invalid_response") from None

    @staticmethod
    def _recipe_payload(payload: KitchenRecipeCreate) -> dict[str, Any]:
        data = payload.model_dump(mode="json")
        data["prep_minutes"] = data.pop("preparation_minutes")
        data["cook_minutes"] = data.pop("cooking_minutes")
        return KitchenRecipeWireRecipe.model_validate(data).model_dump(mode="json")

    async def _request(self, method: str, url: str, **kwargs: Any) -> httpx.Response:
        try:
            response = await self.client.request(method, url, **kwargs)
        except httpx.TimeoutException:
            raise KitchenClientError("kitchen_timeout") from None
        except httpx.RequestError:
            raise KitchenClientError("kitchen_unavailable") from None
        if response.status_code == 409:
            raise KitchenClientError("version_conflict")
        if response.status_code in (401, 403):
            raise KitchenClientError("kitchen_unauthorized")
        if response.status_code >= 500 or response.status_code == 429:
            raise KitchenClientError("kitchen_unavailable")
        if not response.is_success:
            raise KitchenClientError("kitchen_rejected")
        return response

    @staticmethod
    def _recipe_ref(response: httpx.Response) -> KitchenRecipeRef:
        try:
            return KitchenRecipeRef.model_validate(response.json())
        except (ValueError, TypeError):
            raise KitchenClientError("invalid_response") from None
