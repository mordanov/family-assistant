import json
from uuid import UUID, uuid4

import httpx
import pytest

from app.api.v1.schemas.common import Page
from app.domains.recipes.contracts import Ingredient, KitchenRecipeCreate, KitchenRecipeRef
from app.domains.recipes.fetch import (
    MAX_RECIPE_RESPONSE_BYTES,
    RecipeFetchError,
    extract_recipe_facts,
    fetch_recipe_page,
)
from tests.test_identity import API, Env, bearer, enrolled_device
from tests.test_identity import env as env  # noqa: F401

PUBLIC_IP = "93.184.216.34"


async def test_public_recipe_url_follows_redirect_and_extracts_only_structured_facts() -> None:
    requests: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(str(request.url))
        if request.url.path == "/start":
            return httpx.Response(302, headers={"Location": "/recipe"})
        return httpx.Response(
            200,
            headers={"Content-Type": "application/ld+json"},
            json={
                "@type": "Recipe",
                "name": "Lentil soup",
                "recipeIngredient": ["1 cup lentils", "salt"],
                "recipeInstructions": ["Rinse lentils", {"text": "Simmer until tender"}],
                "cookTime": "PT30M",
            },
        )

    page = await fetch_recipe_page(
        "https://recipes.example/start",
        resolver=lambda host: [PUBLIC_IP],
        transport=httpx.MockTransport(handler),
    )
    facts = extract_recipe_facts(page)
    assert page.url == "https://recipes.example/recipe"
    assert [ingredient.name for ingredient in facts.ingredients] == ["1 cup lentils", "salt"]
    assert facts.instructions == ["Rinse lentils", "Simmer until tender"]
    assert facts.cooking_minutes == 30
    assert facts.missing_fields == ()
    assert len(requests) == 2


async def test_recipe_fetch_rejects_private_initial_address_and_private_redirect() -> None:
    called: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        called.append(request.url.host)
        return httpx.Response(302, headers={"Location": "http://internal.example/secret"})

    async def resolver(host: str) -> list[str]:
        return ["127.0.0.1"] if host == "internal.example" else [PUBLIC_IP]

    with pytest.raises(RecipeFetchError, match="unsafe_address"):
        await fetch_recipe_page(
            "https://recipes.example/start",
            resolver=resolver,
            transport=httpx.MockTransport(handler),
        )
    assert called == ["recipes.example"]

    with pytest.raises(RecipeFetchError, match="unsafe_address"):
        await fetch_recipe_page(
            "http://internal.example/secret",
            resolver=resolver,
            transport=httpx.MockTransport(handler),
        )


async def test_recipe_fetch_rejects_credentials_unsupported_types_and_oversized_body() -> None:
    with pytest.raises(RecipeFetchError, match="credentials_in_url"):
        await fetch_recipe_page(
            "https://user:password@recipes.example/recipe",
            resolver=lambda host: [PUBLIC_IP],
            transport=httpx.MockTransport(lambda request: httpx.Response(200)),
        )

    with pytest.raises(RecipeFetchError, match="unsupported_content_type"):
        await fetch_recipe_page(
            "https://recipes.example/recipe",
            resolver=lambda host: [PUBLIC_IP],
            transport=httpx.MockTransport(
                lambda request: httpx.Response(
                    200,
                    headers={"Content-Type": "application/pdf"},
                    content=b"%PDF",
                )
            ),
        )

    with pytest.raises(RecipeFetchError, match="response_too_large"):
        await fetch_recipe_page(
            "https://recipes.example/recipe",
            resolver=lambda host: [PUBLIC_IP],
            transport=httpx.MockTransport(
                lambda request: httpx.Response(
                    200,
                    headers={"Content-Type": "text/html"},
                    content=b"x" * (MAX_RECIPE_RESPONSE_BYTES + 1),
                )
            ),
        )


async def test_recipe_fetch_has_a_bounded_timeout() -> None:
    def timeout(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("fixture timeout")

    with pytest.raises(RecipeFetchError, match="timeout"):
        await fetch_recipe_page(
            "https://recipes.example/recipe",
            resolver=lambda host: [PUBLIC_IP],
            transport=httpx.MockTransport(timeout),
        )


def test_incomplete_recipe_metadata_is_reported_without_filling_missing_fields() -> None:
    facts = extract_recipe_facts(
        type(
            "Page",
            (),
            {
                "body": (
                    b'<script type="application/ld+json">{"@type":"Recipe","name":"Toast"}</script>'
                ),
                "content_type": "text/html",
                "url": "https://recipes.example/toast",
            },
        )()
    )
    assert facts.title == "Toast"
    assert facts.ingredients == []
    assert facts.instructions == []
    assert facts.missing_fields == ("ingredients", "instructions")


async def test_unavailable_kitchen_keeps_private_draft_for_exact_retry(env: Env) -> None:
    from app.core.errors import ApiError
    from app.domains.identity.content_access import ContentAccess
    from app.domains.recipes.service import create_draft, get_draft, save_draft

    owner_session = await enrolled_device(env, "Recipe owner")
    peer_session = await enrolled_device(env, "Recipe peer")
    owner = ContentAccess(
        family_id=owner_session["me"]["family"]["id"],
        member_id=owner_session["me"]["user"]["id"],
    )
    peer = ContentAccess(
        family_id=peer_session["me"]["family"]["id"],
        member_id=peer_session["me"]["user"]["id"],
    )
    payload = KitchenRecipeCreate(
        title="Lentil soup",
        ingredients=[Ingredient(name="lentils")],
        instructions=["Simmer until tender"],
        visibility="private",
        source_url="https://recipes.example/lentils",
    )
    async with env.app.state.db.sessionmaker.begin() as db:
        draft = await create_draft(
            db, owner, payload, source_capture_id=None, source_url=str(payload.source_url)
        )
        draft_id = draft.id
        key = draft.idempotency_key
        not_saved = await save_draft(db, owner, draft_id, payload, client=None)
        assert not_saved.status == "not_saved"
        assert not_saved.failure_code == "kitchen_not_configured"
        with pytest.raises(ApiError) as error:
            await get_draft(db, peer, draft_id)
        assert error.value.status_code == 404

    class Kitchen:
        calls = 0

        async def create_recipe(
            self,
            family_id: UUID,
            member_id: UUID,
            idempotency_key: UUID,
            request: KitchenRecipeCreate,
        ) -> KitchenRecipeRef:
            self.calls += 1
            assert idempotency_key == key
            return KitchenRecipeRef(
                recipe_id=91,
                version=1,
                visibility="private",
                canonical_url="https://kitchen.example/recipes/91",
            )

        async def search_recipes(
            self, family_id: UUID, member_id: UUID, query: str, cursor: str | None
        ) -> Page[KitchenRecipeRef]:
            return Page(items=[], next_cursor=None)

    kitchen = Kitchen()
    async with env.app.state.db.sessionmaker.begin() as db:
        saved = await save_draft(db, owner, draft_id, payload, client=kitchen)
        replay = await save_draft(db, owner, draft_id, payload, client=kitchen)
        with pytest.raises(ApiError) as error:
            await save_draft(
                db,
                owner,
                draft_id,
                payload.model_copy(update={"title": "Changed recipe"}),
                client=kitchen,
            )
    assert saved.status == "saved"
    assert saved.partner_recipe_id == 91
    assert replay.partner_recipe_id == 91
    assert error.value.status_code == 409
    assert kitchen.calls == 1


async def test_recipe_draft_creation_is_idempotent_for_the_same_capture_action(env: Env) -> None:
    from app.core.errors import ApiError
    from app.domains.identity.content_access import ContentAccess
    from app.domains.recipes.service import create_draft

    session = await enrolled_device(env, "Idempotent recipe owner")
    access = ContentAccess(
        family_id=session["me"]["family"]["id"],
        member_id=session["me"]["user"]["id"],
    )
    key = uuid4()
    payload = KitchenRecipeCreate(
        title="Toast",
        ingredients=[Ingredient(name="bread")],
        instructions=["Toast the bread"],
        visibility="private",
    )
    async with env.app.state.db.sessionmaker.begin() as db:
        first = await create_draft(
            db, access, payload, source_capture_id=None, source_url=None, idempotency_key=key
        )
        replay = await create_draft(
            db, access, payload, source_capture_id=None, source_url=None, idempotency_key=key
        )
        with pytest.raises(ApiError) as error:
            await create_draft(
                db,
                access,
                payload.model_copy(update={"title": "Changed"}),
                source_capture_id=None,
                source_url=None,
                idempotency_key=key,
            )

    assert replay.id == first.id
    assert error.value.status_code == 409


async def test_kitchen_v1_client_uses_scoped_headers_and_stable_idempotency() -> None:
    from app.domains.recipes.client import FamilyKitchenClient

    requests: list[httpx.Request] = []
    recipe_id = 91

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(
            201,
            json={
                "recipe_id": recipe_id,
                "version": 1,
                "visibility": "private",
                "canonical_url": f"https://kitchen.example/recipes/{recipe_id}",
            },
        )

    family_id, member_id, key = uuid4(), uuid4(), uuid4()
    payload = KitchenRecipeCreate(
        title="Lentil soup",
        ingredients=[Ingredient(name="1 cup lentils")],
        instructions=["Simmer"],
        visibility="private",
        source_url="https://recipes.example/lentils",
    )
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        client = FamilyKitchenClient("https://kitchen.example", "fixture-token", http)
        first = await client.create_recipe(family_id, member_id, key, payload)
        second = await client.create_recipe(family_id, member_id, key, payload)

    assert (
        first
        == second
        == KitchenRecipeRef(
            recipe_id=recipe_id,
            version=1,
            visibility="private",
            canonical_url="https://kitchen.example/recipes/91",
        )
    )
    assert len(requests) == 2
    for request in requests:
        assert request.url.path == "/api/integrations/miveralta/v1/recipes"
        assert request.headers["Authorization"] == "Bearer fixture-token"
        assert request.headers["X-Miveralta-Family-ID"] == str(family_id)
        assert request.headers["X-Miveralta-Member-ID"] == str(member_id)
        assert request.headers["Idempotency-Key"] == str(key)
        assert request.read() == payload.model_dump_json().encode()


async def test_kitchen_v1_edit_uses_patch_and_the_stored_version() -> None:
    from app.domains.recipes.client import FamilyKitchenClient

    requests: list[httpx.Request] = []
    recipe_id, version = 91, 4
    payload = KitchenRecipeCreate(
        title="Spiced lentil soup",
        ingredients=[Ingredient(name="lentils")],
        instructions=["Simmer"],
        visibility="family",
    )

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(
            200,
            json={
                "recipe_id": recipe_id,
                "version": version + 1,
                "visibility": "family",
                "canonical_url": "https://kitchen.example/recipes/91",
            },
        )

    family_id, member_id = uuid4(), uuid4()
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        client = FamilyKitchenClient("https://kitchen.example", "fixture-token", http)
        updated = await client.edit_recipe(family_id, member_id, recipe_id, version, payload)

    request = requests[0]
    assert request.method == "PATCH"
    assert request.url.path == "/api/integrations/miveralta/v1/recipes/91"
    assert request.headers["If-Match"] == "4"
    assert request.headers["X-Miveralta-Family-ID"] == str(family_id)
    assert request.headers["X-Miveralta-Member-ID"] == str(member_id)
    assert json.loads(request.read()) == payload.model_dump(mode="json")
    assert updated.recipe_id == recipe_id
    assert updated.version == 5


async def test_kitchen_search_is_scoped_to_the_authenticated_member(env: Env) -> None:
    session = await enrolled_device(env, "Recipe search member")
    access = bearer(session["access_token"])
    calls: list[tuple[UUID, UUID, str, str | None]] = []

    class Kitchen:
        async def create_recipe(
            self,
            family_id: UUID,
            member_id: UUID,
            idempotency_key: UUID,
            payload: KitchenRecipeCreate,
        ) -> KitchenRecipeRef:
            raise AssertionError("search must not save recipes")

        async def search_recipes(
            self, family_id: UUID, member_id: UUID, query: str, cursor: str | None
        ) -> Page[KitchenRecipeRef]:
            calls.append((family_id, member_id, query, cursor))
            return Page(
                items=[
                    KitchenRecipeRef(
                        recipe_id=91,
                        version=2,
                        visibility="private",
                        canonical_url="https://kitchen.example/recipes/91",
                    )
                ],
                next_cursor=None,
            )

    env.app.state.kitchen_client = Kitchen()
    response = await env.member.get(
        f"{API}/recipes/search", params={"q": "lentil soup"}, headers=access
    )

    assert response.status_code == 200
    result = response.json()["items"][0]
    assert result["recipe_id"] == 91
    assert result["version"] == 2
    assert calls == [
        (
            UUID(session["me"]["family"]["id"]),
            UUID(session["me"]["user"]["id"]),
            "lentil soup",
            None,
        )
    ]


async def test_saved_recipe_edit_requires_owner_confirmation_and_uses_stored_version(
    env: Env,
) -> None:
    from app.domains.identity.content_access import ContentAccess
    from app.domains.recipes.service import create_draft
    from tests.test_captures import PAYLOAD

    owner_session = await enrolled_device(env, "Saved recipe owner")
    peer_session = await enrolled_device(env, "Saved recipe peer")
    owner = bearer(owner_session["access_token"])
    peer = bearer(peer_session["access_token"])
    source = await env.member.post(
        f"{API}/captures",
        json={**PAYLOAD, "source": "chat_text", "text": "Original recipe capture"},
        headers={**owner, "Idempotency-Key": str(uuid4())},
    )
    assert source.status_code == 202
    source_capture_id = UUID(source.json()["id"])
    access = ContentAccess(
        family_id=UUID(owner_session["me"]["family"]["id"]),
        member_id=UUID(owner_session["me"]["user"]["id"]),
    )
    original = KitchenRecipeCreate(
        title="Lentil soup",
        ingredients=[Ingredient(name="lentils")],
        instructions=["Simmer"],
        visibility="private",
    )
    async with env.app.state.db.sessionmaker.begin() as db:
        row = await create_draft(
            db,
            access,
            original,
            source_capture_id=source_capture_id,
            source_url=None,
        )
        row.status = "saved"
        row.confirmed_payload = original.model_dump(mode="json")
        row.partner_recipe_id = 91
        row.partner_version = 4
        row.partner_canonical_url = "https://kitchen.example/recipes/91"
        draft_id = row.id

    changed = original.model_copy(update={"title": "Spiced lentil soup"})
    path = f"{API}/recipe-drafts/{draft_id}"
    denied = await env.member.patch(path, headers=peer, json=changed.model_dump(mode="json"))
    assert denied.status_code == 404
    updated = await env.member.patch(path, headers=owner, json=changed.model_dump(mode="json"))
    assert updated.status_code == 200
    assert updated.json()["status"] == "draft"
    assert updated.json()["partner_recipe_id"] == 91
    assert updated.json()["partner_version"] == 4

    staged = await env.member.post(f"{path}/confirm", headers=owner)
    assert staged.status_code == 200
    interaction_id = staged.json()["id"]
    action = staged.json()["proposed_action"]
    assert action["intent"] == "recipe.edit"
    assert any(detail["value"] == "Spiced lentil soup" for detail in action["details"])

    edits: list[tuple[int, int, KitchenRecipeCreate]] = []

    class Kitchen:
        async def edit_recipe(
            self,
            family_id: UUID,
            member_id: UUID,
            recipe_id: int,
            version: int,
            payload: KitchenRecipeCreate,
        ) -> KitchenRecipeRef:
            edits.append((recipe_id, version, payload))
            return KitchenRecipeRef(
                recipe_id=recipe_id,
                version=version + 1,
                visibility=payload.visibility,
                canonical_url="https://kitchen.example/recipes/91",
            )

    env.app.state.kitchen_client = Kitchen()
    resolved = await env.member.post(
        f"{API}/interactions/{interaction_id}/resolve",
        headers={**owner, "Idempotency-Key": str(uuid4())},
        json={"type": "confirm", "action_digest": action["action_digest"]},
    )
    assert resolved.status_code == 200
    assert resolved.json()["resolution"]["action_result"]["type"] == "done"
    assert edits == [(91, 4, changed)]
    saved = (await env.member.get(f"{API}/recipe-drafts", headers=owner)).json()["items"][0]
    assert saved["status"] == "saved"
    assert saved["partner_version"] == 5
    assert saved["recipe"]["title"] == "Spiced lentil soup"


@pytest.mark.parametrize("failure_code", ["version_conflict", "kitchen_unavailable"])
async def test_saved_recipe_failure_keeps_the_private_edit_for_retry(
    env: Env, failure_code: str
) -> None:
    from app.domains.identity.content_access import ContentAccess
    from app.domains.recipes.client import KitchenClientError
    from app.domains.recipes.service import create_draft, edit_saved_draft, update_draft

    session = await enrolled_device(env, "Conflicted recipe owner")
    access = ContentAccess(
        family_id=UUID(session["me"]["family"]["id"]),
        member_id=UUID(session["me"]["user"]["id"]),
    )
    saved_payload = KitchenRecipeCreate(
        title="Lentil soup",
        ingredients=[Ingredient(name="lentils")],
        instructions=["Simmer"],
        visibility="family",
    )
    changed = saved_payload.model_copy(update={"title": "Spiced lentil soup"})

    class Kitchen:
        async def edit_recipe(
            self,
            family_id: UUID,
            member_id: UUID,
            recipe_id: int,
            version: int,
            payload: KitchenRecipeCreate,
        ) -> KitchenRecipeRef:
            raise KitchenClientError(failure_code)

    async with env.app.state.db.sessionmaker.begin() as db:
        row = await create_draft(db, access, saved_payload, source_capture_id=None, source_url=None)
        row.status = "saved"
        row.confirmed_payload = saved_payload.model_dump(mode="json")
        row.partner_recipe_id = 91
        row.partner_version = 4
        row.partner_canonical_url = "https://kitchen.example/recipes/91"
        draft_id = row.id
        await update_draft(db, access, draft_id, changed)
        result = await edit_saved_draft(
            db,
            access,
            draft_id,
            changed,
            partner_recipe_id=91,
            partner_version=4,
            client=Kitchen(),
        )

    assert result.status == "not_saved"
    assert result.failure_code == failure_code
    assert result.visibility == "private"
    assert result.recipe.title == "Spiced lentil soup"
    assert result.recipe.visibility == "family"
    assert result.partner_recipe_id == 91
    assert result.partner_version == 4
