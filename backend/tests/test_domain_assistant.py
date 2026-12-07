import json
from datetime import datetime
from decimal import Decimal
from pathlib import Path
from uuid import UUID, uuid4

import httpx
import pytest
from pydantic import ValidationError

from app.api.v1.schemas.common import Page
from app.core.clock import utcnow
from app.domains.capture.assistant_types import ProviderFailure, TurnInput
from app.domains.capture.processing import process_once
from app.domains.recipes.contracts import KitchenRecipeCreate, KitchenRecipeRef
from tests.test_captures import PAYLOAD
from tests.test_identity import API, Env, bearer, enrolled_device
from tests.test_identity import env as env  # noqa: F401


@pytest.fixture(autouse=True)
async def clean_queue(env: Env) -> None:
    await env.sql("TRUNCATE jobs, outbox_events")


def test_intent_contract_accepts_relevant_fields_and_rejects_irrelevant_fields() -> None:
    from app.domains.capture.assistant_types import ProposedIntent

    item = ProposedIntent.model_validate(
        {
            "intent": "shopping.add",
            "subject": "fennel seeds",
            "source_phrase": "Add 2 kg fennel seeds",
            "detail": None,
            "confidence": 0.9,
            "referenced_seq": None,
            "temporal_phrase": None,
            "quantity": "2",
            "unit": "kg",
        }
    )
    assert str(item.quantity) == "2"
    assert item.unit == "kg"
    missing_source_phrase = item.model_dump()
    del missing_source_phrase["source_phrase"]
    with pytest.raises(ValidationError):
        ProposedIntent.model_validate(missing_source_phrase)
    blank_source_phrase = item.model_dump()
    blank_source_phrase["source_phrase"] = " "
    with pytest.raises(ValidationError):
        ProposedIntent.model_validate(blank_source_phrase)
    with pytest.raises(ValidationError):
        ProposedIntent.model_validate(
            {
                "intent": "shopping.add",
                "subject": "fennel seeds",
                "source_phrase": "Add fennel seeds",
                "detail": None,
                "confidence": 0.9,
                "referenced_seq": None,
                "temporal_phrase": None,
                "assignee_name": "Alex",
            }
        )
    with pytest.raises(ValidationError):
        ProposedIntent(
            intent="reminder.create",
            subject="Take vitamins",
            source_phrase="Remind me tomorrow",
            detail=None,
            confidence=0.9,
            referenced_seq=None,
            temporal_phrase="tomorrow at 9:00",
            recurrence_frequency="weekly",
        )
    with pytest.raises(ValidationError):
        ProposedIntent(
            intent="reminder.create",
            subject="Take vitamins",
            source_phrase="Remind me every day tomorrow at 9:00",
            detail=None,
            confidence=0.9,
            referenced_seq=None,
            temporal_phrase="tomorrow at 9:00",
            recurrence_frequency="daily",
            recurrence_weekdays=[1],
        )


def test_recipe_save_intent_carries_only_explicit_recipe_facts() -> None:
    from app.domains.capture.assistant_types import ProposedIntent
    from app.domains.recipes.contracts import Ingredient

    intent = ProposedIntent(
        intent="recipe.save",
        subject="Lentil soup",
        source_phrase="Save this lentil soup recipe",
        detail="A simple soup",
        confidence=0.99,
        referenced_seq=None,
        temporal_phrase=None,
        visibility="private",
        recipe_ingredients=[Ingredient(name="lentils", quantity="1", unit="cup")],
        recipe_instructions=["Simmer until tender"],
        recipe_prep_minutes=10,
        recipe_cook_minutes=30,
        recipe_categories=["soup"],
        recipe_attribution="Family recipe",
        recipe_source_url="https://recipes.example/lentils",
    )
    assert intent.recipe_ingredients == [Ingredient(name="lentils", quantity="1", unit="cup")]
    assert intent.recipe_instructions == ["Simmer until tender"]
    assert str(intent.recipe_source_url) == "https://recipes.example/lentils"

    with pytest.raises(ValidationError):
        ProposedIntent(
            intent="task.create",
            subject="Pack",
            source_phrase="Pack the bag",
            detail=None,
            confidence=0.9,
            referenced_seq=None,
            temporal_phrase=None,
            recipe_ingredients=[Ingredient(name="salt")],
        )


async def test_recipe_url_capture_uses_safe_metadata_before_confirmation(
    env: Env, tmp_path: Path
) -> None:
    from app.domains.capture.assistant import Assistant
    from app.domains.capture.assistant_types import Extraction, ProposedIntent, TurnInput
    from app.domains.recipes.fetch import FetchedRecipePage

    session = await enrolled_device(env, "Recipe URL owner")
    owner = bearer(session["access_token"])
    peer_session = await enrolled_device(env, "Recipe URL peer")
    peer = bearer(peer_session["access_token"])
    fetched_urls: list[str] = []

    class Kitchen:
        calls = 0

        async def create_recipe(
            self,
            family_id: UUID,
            member_id: UUID,
            idempotency_key: UUID,
            payload: KitchenRecipeCreate,
        ) -> KitchenRecipeRef:
            self.calls += 1
            return KitchenRecipeRef(
                recipe_id=92,
                version=1,
                visibility="private",
                canonical_url="https://kitchen.example/recipes/92",
            )

        async def search_recipes(
            self, family_id: UUID, member_id: UUID, query: str, cursor: str | None
        ) -> Page[KitchenRecipeRef]:
            return Page(items=[], next_cursor=None)

        async def edit_recipe(
            self,
            family_id: UUID,
            member_id: UUID,
            recipe_id: int,
            version: int,
            payload: KitchenRecipeCreate,
        ) -> KitchenRecipeRef:
            raise AssertionError("unexpected edit")

    kitchen = Kitchen()
    env.app.state.kitchen_client = kitchen

    async def fetch(url: str) -> FetchedRecipePage:
        fetched_urls.append(url)
        return FetchedRecipePage(
            url="https://recipes.example/lentils",
            content_type="application/ld+json",
            body=(
                b'{"@type":"Recipe","name":"Lentil soup","recipeIngredient":["lentils"],'
                b'"recipeInstructions":["Simmer"]}'
            ),
        )

    class Provider:
        async def transcribe(self, file: Path) -> str:
            raise AssertionError("unexpected audio")

        async def extract(self, turn: TurnInput) -> Extraction:
            return Extraction(
                mode="propose",
                reply="I can save that recipe.",
                options=[],
                intents=[
                    ProposedIntent(
                        intent="recipe.save",
                        subject="Save the linked recipe",
                        source_phrase=turn.text,
                        detail=None,
                        confidence=0.99,
                        referenced_seq=None,
                        temporal_phrase=None,
                    )
                ],
                target_seq=None,
            )

    capture = await env.member.post(
        f"{API}/captures",
        json={
            **PAYLOAD,
            "source": "share_url",
            "text": "Save this recipe",
            "url": "https://recipes.example/lentils",
        },
        headers={**owner, "Idempotency-Key": str(uuid4())},
    )
    assert capture.status_code == 202
    worker = Assistant(
        Provider(),
        tmp_path,
        extraction_model="test",
        transcription_model="test",
        recipe_fetcher=fetch,
    )
    assert await process_once(env.app.state.db, worker)
    assert fetched_urls == ["https://recipes.example/lentils"]
    action = (await env.member.get(f"{API}/actions", headers=owner)).json()["items"][0]
    assert action["intent"] == "recipe.save"
    interaction = (
        await env.member.get(f"{API}/interactions/{action['interaction_id']}", headers=owner)
    ).json()
    assert interaction["proposed_action"]["intent"] == "recipe.save"
    assert kitchen.calls == 0
    assert any(
        detail["value"] == "Lentil soup" for detail in interaction["proposed_action"]["details"]
    )
    owner_drafts = (await env.member.get(f"{API}/recipe-drafts", headers=owner)).json()["items"]
    peer_drafts = (await env.member.get(f"{API}/recipe-drafts", headers=peer)).json()["items"]
    assert len(owner_drafts) == 1
    assert owner_drafts[0]["status"] == "draft"
    assert peer_drafts == []
    assert any(detail["value"] == "lentils" for detail in interaction["proposed_action"]["details"])
    confirmed = await env.member.post(
        f"{API}/interactions/{action['interaction_id']}/resolve",
        json={
            "type": "confirm",
            "action_digest": interaction["proposed_action"]["action_digest"],
        },
        headers={**owner, "Idempotency-Key": str(uuid4())},
    )
    assert confirmed.status_code == 200
    assert confirmed.json()["resolution"]["action_result"]["type"] == "done"
    assert kitchen.calls == 1
    drafts = (await env.member.get(f"{API}/recipe-drafts", headers=owner)).json()["items"]
    assert drafts[0]["status"] == "saved"
    assert drafts[0]["partner_recipe_id"] == 92


async def test_incomplete_recipe_draft_can_be_completed_and_confirmed(
    env: Env, tmp_path: Path
) -> None:
    from app.domains.capture.assistant import Assistant
    from app.domains.capture.assistant_types import Extraction, ProposedIntent, TurnInput

    session = await enrolled_device(env, "Incomplete recipe owner")
    owner = bearer(session["access_token"])

    class Provider:
        async def transcribe(self, file: Path) -> str:
            raise AssertionError("unexpected audio")

        async def extract(self, turn: TurnInput) -> Extraction:
            return Extraction(
                mode="propose",
                reply="I can help with that recipe.",
                options=[],
                intents=[
                    ProposedIntent(
                        intent="recipe.save",
                        subject="Toast",
                        source_phrase=turn.text,
                        detail=None,
                        confidence=0.99,
                        referenced_seq=None,
                        temporal_phrase=None,
                    )
                ],
                target_seq=None,
            )

    capture = await env.member.post(
        f"{API}/captures",
        json={**PAYLOAD, "text": "Save my toast recipe"},
        headers={**owner, "Idempotency-Key": str(uuid4())},
    )
    assert capture.status_code == 202
    worker = Assistant(Provider(), tmp_path, extraction_model="test", transcription_model="test")
    assert await process_once(env.app.state.db, worker)
    drafts = (await env.member.get(f"{API}/recipe-drafts", headers=owner)).json()["items"]
    assert len(drafts) == 1
    assert drafts[0]["status"] == "draft"
    assert drafts[0]["missing_fields"] == ["ingredients", "instructions"]
    assert (await env.member.get(f"{API}/actions", headers=owner)).json()["items"] == []

    completed = await env.member.patch(
        f"{API}/recipe-drafts/{drafts[0]['id']}",
        json={
            "title": "Toast",
            "ingredients": [{"name": "bread"}],
            "instructions": ["Toast the bread"],
            "visibility": "private",
        },
        headers=owner,
    )
    assert completed.status_code == 200
    assert completed.json()["missing_fields"] == []
    confirmation = await env.member.post(
        f"{API}/recipe-drafts/{drafts[0]['id']}/confirm", headers=owner
    )
    assert confirmation.status_code == 200
    proposal = confirmation.json()["proposed_action"]
    assert proposal["intent"] == "recipe.save"
    assert any(detail["value"] == "bread" for detail in proposal["details"])

    class Kitchen:
        calls = 0

        async def create_recipe(
            self,
            family_id: UUID,
            member_id: UUID,
            idempotency_key: UUID,
            payload: KitchenRecipeCreate,
        ) -> KitchenRecipeRef:
            self.calls += 1
            return KitchenRecipeRef(
                recipe_id=93,
                version=1,
                visibility="private",
                canonical_url="https://kitchen.example/recipes/93",
            )

        async def search_recipes(
            self, family_id: UUID, member_id: UUID, query: str, cursor: str | None
        ) -> Page[KitchenRecipeRef]:
            return Page(items=[], next_cursor=None)

        async def edit_recipe(
            self,
            family_id: UUID,
            member_id: UUID,
            recipe_id: int,
            version: int,
            payload: KitchenRecipeCreate,
        ) -> KitchenRecipeRef:
            raise AssertionError("unexpected edit")

    kitchen = Kitchen()
    env.app.state.kitchen_client = kitchen
    assert kitchen.calls == 0
    saved = await env.member.post(
        f"{API}/interactions/{confirmation.json()['id']}/resolve",
        json={"type": "confirm", "action_digest": proposal["action_digest"]},
        headers={**owner, "Idempotency-Key": str(uuid4())},
    )
    assert saved.status_code == 200
    assert saved.json()["resolution"]["action_result"]["type"] == "done"
    assert kitchen.calls == 1


async def test_reminder_intent_saves_only_after_exact_family_confirmation(
    env: Env, tmp_path: Path
) -> None:
    from app.domains.capture.assistant import Assistant
    from app.domains.capture.assistant_types import Extraction, ProposedIntent, TurnInput

    session = await enrolled_device(env, "Reminder owner")
    owner = bearer(session["access_token"])

    class Provider:
        async def transcribe(self, file: Path) -> str:
            raise AssertionError("unexpected audio")

        async def extract(self, turn: TurnInput) -> Extraction:
            return Extraction(
                mode="propose",
                reply="I can remind you.",
                options=[],
                intents=[
                    ProposedIntent(
                        intent="reminder.create",
                        subject="Take vitamins",
                        source_phrase=turn.text,
                        detail=None,
                        confidence=0.99,
                        referenced_seq=None,
                        temporal_phrase="tomorrow at 9:00",
                    )
                ],
                target_seq=None,
            )

    capture = await env.member.post(
        f"{API}/captures",
        json={**PAYLOAD, "text": "Remind me tomorrow at 9:00 to take vitamins"},
        headers={**owner, "Idempotency-Key": str(uuid4())},
    )
    assert capture.status_code == 202
    worker = Assistant(Provider(), tmp_path, extraction_model="test", transcription_model="test")
    assert await process_once(env.app.state.db, worker)
    assert (await env.member.get(f"{API}/reminders", headers=owner)).json()["items"] == []

    actions_response = await env.member.get(f"{API}/actions", headers=owner)
    action = actions_response.json()["items"][0]
    assert action["status"] == "awaiting_confirmation"
    interaction_path = f"{API}/interactions/{action['interaction_id']}"
    interaction = (await env.member.get(interaction_path, headers=owner)).json()
    proposal = interaction["proposed_action"]
    assert proposal["intent"] == "reminder.create"
    assert any(detail["value"] == "Family" for detail in proposal["details"])

    confirmed = await env.member.post(
        f"{interaction_path}/resolve",
        json={"type": "confirm", "action_digest": proposal["action_digest"]},
        headers={**owner, "Idempotency-Key": str(uuid4())},
    )
    assert confirmed.status_code == 200
    reminders = (await env.member.get(f"{API}/reminders", headers=owner)).json()["items"]
    assert len(reminders) == 1
    assert reminders[0]["title"] == "Take vitamins"
    assert reminders[0]["recipient_type"] == "family"


async def test_reminder_just_me_confirmation_keeps_weekly_reminder_private(
    env: Env, tmp_path: Path
) -> None:
    from app.domains.capture.assistant import Assistant
    from app.domains.capture.assistant_types import Extraction, ProposedIntent, TurnInput

    session = await enrolled_device(env, "Private reminder owner")
    owner = bearer(session["access_token"])
    peer_session = await enrolled_device(env, "Private reminder peer")
    peer = bearer(peer_session["access_token"])

    class Provider:
        async def transcribe(self, file: Path) -> str:
            raise AssertionError("unexpected audio")

        async def extract(self, turn: TurnInput) -> Extraction:
            return Extraction(
                mode="propose",
                reply="I can remind you.",
                options=[],
                intents=[
                    ProposedIntent(
                        intent="reminder.create",
                        subject="Take vitamins",
                        source_phrase=turn.text,
                        detail=None,
                        confidence=0.99,
                        referenced_seq=None,
                        temporal_phrase="tomorrow at 9:00",
                        recipient_type="member",
                        recurrence_frequency="weekly",
                        recurrence_weekdays=[1, 3],
                    )
                ],
                target_seq=None,
            )

    capture = await env.member.post(
        f"{API}/captures",
        json={
            **PAYLOAD,
            "text": (
                "Remind me just me every Monday and Wednesday starting tomorrow at 9:00 "
                "to take vitamins"
            ),
        },
        headers={**owner, "Idempotency-Key": str(uuid4())},
    )
    assert capture.status_code == 202
    worker = Assistant(Provider(), tmp_path, extraction_model="test", transcription_model="test")
    assert await process_once(env.app.state.db, worker)

    action = (await env.member.get(f"{API}/actions", headers=owner)).json()["items"][0]
    interaction_path = f"{API}/interactions/{action['interaction_id']}"
    interaction = (await env.member.get(interaction_path, headers=owner)).json()
    proposal = interaction["proposed_action"]
    assert any(detail["value"] == "Just me" for detail in proposal["details"])
    assert any(detail["value"] == "weekly on ISO weekdays 1, 3" for detail in proposal["details"])

    confirmed = await env.member.post(
        f"{interaction_path}/resolve",
        json={"type": "confirm", "action_digest": proposal["action_digest"]},
        headers={**owner, "Idempotency-Key": str(uuid4())},
    )
    assert confirmed.status_code == 200
    owner_reminders = (await env.member.get(f"{API}/reminders", headers=owner)).json()["items"]
    peer_reminders = (await env.member.get(f"{API}/reminders", headers=peer)).json()["items"]
    assert len(owner_reminders) == 1
    assert owner_reminders[0]["recipient_type"] == "member"
    assert peer_reminders == []


async def test_provider_rejects_intent_fields_that_do_not_match_the_action() -> None:
    from app.infrastructure.openai_capture import OpenAICapture

    output = {
        "mode": "propose",
        "reply": "Adding the item.",
        "options": [],
        "target_seq": None,
        "intents": [
            {
                "intent": "shopping.add",
                "subject": "fennel seeds",
                "source_phrase": "Add two kg fennel seeds",
                "detail": None,
                "confidence": 0.9,
                "referenced_seq": None,
                "temporal_phrase": None,
                "quantity": "2",
                "unit": "kg",
                "assignee_name": "Alex",
            }
        ],
    }

    def answer(_: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "status": "completed",
                "output": [
                    {
                        "type": "message",
                        "content": [{"type": "output_text", "text": json.dumps(output)}],
                    }
                ],
            },
        )

    async with httpx.AsyncClient(
        base_url="https://api.openai.com/v1/", transport=httpx.MockTransport(answer)
    ) as client:
        provider = OpenAICapture(client, "synthetic-key", "synthetic-model", "synthetic-audio")
        with pytest.raises(ProviderFailure, match="^extraction_invalid$"):
            await provider.extract(TurnInput("Add two kg fennel seeds", (), None, utcnow(), "UTC"))


async def test_private_capture_creates_private_idea_and_reprocessing_is_idempotent(
    env: Env, tmp_path: Path
) -> None:
    from app.domains.capture.assistant import Assistant
    from app.domains.capture.assistant_types import Extraction, ProposedIntent, TurnInput
    from app.domains.capture.service import reprocess
    from app.domains.identity.content_access import ContentAccess

    owner_session = await enrolled_device(
        env, "Idea owner", decision={"type": "create_member", "display_name": "Idea owner"}
    )
    owner = bearer(owner_session["access_token"])
    peer = bearer(
        (
            await enrolled_device(
                env, "Idea peer", decision={"type": "create_member", "display_name": "Idea peer"}
            )
        )["access_token"]
    )
    created = await env.member.post(
        f"{API}/captures",
        json={**PAYLOAD, "text": "Bring fennel seeds from Russia", "visibility": "private"},
        headers={**owner, "Idempotency-Key": str(uuid4())},
    )
    assert created.status_code == 202
    capture_id = UUID(created.json()["id"])

    class Provider:
        async def transcribe(self, file: Path) -> str:
            raise AssertionError("unexpected audio")

        async def extract(self, turn: TurnInput) -> Extraction:
            return Extraction(
                mode="propose",
                reply="I found an idea to save.",
                options=[],
                intents=[
                    ProposedIntent(
                        intent="idea.create",
                        subject="Bring fennel seeds from Russia",
                        source_phrase="Bring fennel seeds from Russia",
                        detail=None,
                        confidence=0.98,
                        referenced_seq=None,
                        temporal_phrase=None,
                        visibility="family",
                    )
                ],
                target_seq=None,
            )

    provider = Provider()
    worker = Assistant(provider, tmp_path, extraction_model="test", transcription_model="test")
    assert await process_once(env.app.state.db, worker)
    ideas = await env.member.get(f"{API}/ideas", headers=owner)
    assert ideas.status_code == 200
    assert len(ideas.json()["items"]) == 1
    idea = ideas.json()["items"][0]
    assert idea["visibility"] == "private"
    assert idea["source_captures"][0]["id"] == str(capture_id)
    assert (await env.member.get(f"{API}/ideas/{idea['id']}", headers=peer)).status_code == 404
    assert (await env.member.get(f"{API}/captures/{capture_id}", headers=peer)).status_code == 404

    me = (await env.member.get(f"{API}/auth/me", headers=owner)).json()
    access = ContentAccess(UUID(me["family"]["id"]), UUID(me["user"]["id"]))
    async with env.app.state.db.sessionmaker() as db:
        await reprocess(db, access, capture_id, uuid4(), version="assistant-replay")
        await db.commit()
    assert await process_once(env.app.state.db, worker)
    ideas = await env.member.get(f"{API}/ideas", headers=owner)
    assert len(ideas.json()["items"]) == 1


async def test_reprocessing_reordered_intents_keeps_one_record_per_action(
    env: Env, tmp_path: Path
) -> None:
    from app.core.errors import ApiError, ErrorCode
    from app.domains.capture.assistant import Assistant
    from app.domains.capture.assistant_types import Extraction, ProposedIntent, TurnInput
    from app.domains.capture.service import reprocess
    from app.domains.identity.content_access import ContentAccess

    owner_session = await enrolled_device(
        env, "Reorder owner", decision={"type": "create_member", "display_name": "Reorder owner"}
    )
    owner = bearer(owner_session["access_token"])
    capture = await env.member.post(
        f"{API}/captures",
        json={
            **PAYLOAD,
            "text": ("Plant fennel in the garden; plant fennel for cooking; buy 2 kg fennel seeds"),
        },
        headers={**owner, "Idempotency-Key": str(uuid4())},
    )
    assert capture.status_code == 202
    capture_id = UUID(capture.json()["id"])

    class Provider:
        reversed = False
        shopping_quantity = "2"

        async def transcribe(self, file: Path) -> str:
            raise AssertionError("unexpected audio")

        async def extract(self, turn: TurnInput) -> Extraction:
            ideas = [
                ProposedIntent(
                    intent="idea.create",
                    subject="Fennel",
                    source_phrase="Plant fennel in the garden",
                    detail="Grow in the garden",
                    confidence=0.99 if not self.reversed else 0.87,
                    referenced_seq=None,
                    temporal_phrase=None,
                ),
                ProposedIntent(
                    intent="idea.create",
                    subject="Fennel",
                    source_phrase="plant fennel for cooking",
                    detail="Use as a herb",
                    confidence=0.98 if not self.reversed else 0.86,
                    referenced_seq=None,
                    temporal_phrase=None,
                ),
            ]
            shopping = ProposedIntent(
                intent="shopping.add",
                subject="fennel seeds",
                source_phrase="buy 2 kg fennel seeds",
                detail=None,
                confidence=0.97 if not self.reversed else 0.85,
                referenced_seq=None,
                temporal_phrase=None,
                quantity=self.shopping_quantity,
                unit="kg",
            )
            intents = [shopping, *ideas]
            if self.reversed:
                intents.reverse()
            return Extraction(
                mode="propose",
                reply="I found three actions.",
                options=[],
                intents=intents,
                target_seq=None,
            )

    provider = Provider()
    worker = Assistant(provider, tmp_path, extraction_model="test", transcription_model="test")
    assert await process_once(env.app.state.db, worker)
    provider.reversed = True
    me = (await env.member.get(f"{API}/auth/me", headers=owner)).json()
    access = ContentAccess(UUID(me["family"]["id"]), UUID(me["user"]["id"]))
    async with env.app.state.db.sessionmaker() as db:
        await reprocess(db, access, capture_id, uuid4(), version="assistant-reordered")
        await db.commit()
    assert await process_once(env.app.state.db, worker)

    ideas = (await env.member.get(f"{API}/ideas", headers=owner)).json()["items"]
    assert len(ideas) == 2
    assert {idea["title"] for idea in ideas} == {"Fennel"}
    assert {idea["description"] for idea in ideas} == {"Grow in the garden", "Use as a herb"}
    items = (await env.member.get(f"{API}/shopping", headers=owner)).json()["items"]
    assert len(items) == 1
    assert items[0]["name"] == "fennel seeds"
    assert Decimal(items[0]["quantity"]) == Decimal("2")

    provider.shopping_quantity = "3"
    async with env.app.state.db.sessionmaker() as db:
        await reprocess(db, access, capture_id, uuid4(), version="assistant-changed-action")
        await db.commit()
    with pytest.raises(ApiError) as error:
        await process_once(env.app.state.db, worker)
    assert error.value.code == ErrorCode.IDEMPOTENCY_KEY_REUSED
    items = (await env.member.get(f"{API}/shopping", headers=owner)).json()["items"]
    assert len(items) == 1
    assert Decimal(items[0]["quantity"]) == Decimal("2")


async def test_unquoted_source_phrase_does_not_create_domain_record(
    env: Env, tmp_path: Path
) -> None:
    from app.domains.capture.assistant import Assistant
    from app.domains.capture.assistant_types import Extraction, ProposedIntent, TurnInput

    owner = bearer((await enrolled_device(env, "Unquoted owner"))["access_token"])
    capture = await env.member.post(
        f"{API}/captures",
        json={**PAYLOAD, "text": "Save an idea about fennel"},
        headers={**owner, "Idempotency-Key": str(uuid4())},
    )
    assert capture.status_code == 202

    class Provider:
        async def transcribe(self, file: Path) -> str:
            raise AssertionError("unexpected audio")

        async def extract(self, turn: TurnInput) -> Extraction:
            return Extraction(
                mode="propose",
                reply="I found an idea.",
                options=[],
                intents=[
                    ProposedIntent(
                        intent="idea.create",
                        subject="Fennel",
                        source_phrase="Cook fennel tomorrow",
                        detail=None,
                        confidence=0.99,
                        referenced_seq=None,
                        temporal_phrase=None,
                    )
                ],
                target_seq=None,
            )

    worker = Assistant(Provider(), tmp_path, extraction_model="test", transcription_model="test")
    assert await process_once(env.app.state.db, worker)
    assert (await env.member.get(f"{API}/ideas", headers=owner)).json()["items"] == []
    interactions = (await env.member.get(f"{API}/interactions", headers=owner)).json()["items"]
    assert len(interactions) == 1
    assert interactions[0]["type"] == "clarification"


async def test_reprocessing_task_completion_does_not_complete_new_same_title_task(
    env: Env, tmp_path: Path
) -> None:
    from app.core.errors import ApiError, ErrorCode
    from app.domains.capture.assistant import Assistant
    from app.domains.capture.assistant_types import Extraction, ProposedIntent, TurnInput
    from app.domains.capture.service import reprocess
    from app.domains.identity.content_access import ContentAccess

    owner = bearer((await enrolled_device(env, "Task replay owner"))["access_token"])
    original = await env.member.post(
        f"{API}/tasks",
        json={"title": "Water plants"},
        headers={**owner, "Idempotency-Key": str(uuid4())},
    )
    assert original.status_code == 201
    original_id = original.json()["id"]
    capture = await env.member.post(
        f"{API}/captures",
        json={**PAYLOAD, "text": "Complete Water plants"},
        headers={**owner, "Idempotency-Key": str(uuid4())},
    )
    assert capture.status_code == 202
    capture_id = UUID(capture.json()["id"])

    class Provider:
        confidence = 0.99
        target = "Water plants"

        async def transcribe(self, file: Path) -> str:
            raise AssertionError("unexpected audio")

        async def extract(self, turn: TurnInput) -> Extraction:
            return Extraction(
                mode="propose",
                reply="I found the task to complete.",
                options=[],
                intents=[
                    ProposedIntent(
                        intent="task.complete",
                        subject="Water plants",
                        source_phrase="Complete Water plants",
                        detail=None,
                        confidence=self.confidence,
                        referenced_seq=None,
                        temporal_phrase=None,
                        target=self.target,
                    )
                ],
                target_seq=None,
            )

    provider = Provider()
    worker = Assistant(provider, tmp_path, extraction_model="test", transcription_model="test")
    assert await process_once(env.app.state.db, worker)
    tasks = (await env.member.get(f"{API}/tasks", headers=owner)).json()["items"]
    assert next(task for task in tasks if task["id"] == original_id)["status"] == "completed"

    replacement = await env.member.post(
        f"{API}/tasks",
        json={"title": "Water plants"},
        headers={**owner, "Idempotency-Key": str(uuid4())},
    )
    assert replacement.status_code == 201
    replacement_id = replacement.json()["id"]
    provider.confidence = 0.4
    provider.target = "water   plants"
    me = (await env.member.get(f"{API}/auth/me", headers=owner)).json()
    access = ContentAccess(UUID(me["family"]["id"]), UUID(me["user"]["id"]))
    async with env.app.state.db.sessionmaker() as db:
        await reprocess(db, access, capture_id, uuid4(), version="assistant-task-completion-replay")
        await db.commit()
    assert await process_once(env.app.state.db, worker)
    tasks = (await env.member.get(f"{API}/tasks", headers=owner)).json()["items"]
    assert next(task for task in tasks if task["id"] == original_id)["status"] == "completed"
    assert next(task for task in tasks if task["id"] == replacement_id)["status"] == "open"

    provider.target = "Water plants with fertilizer"
    async with env.app.state.db.sessionmaker() as db:
        await reprocess(
            db, access, capture_id, uuid4(), version="assistant-task-completion-target-change"
        )
        await db.commit()
    with pytest.raises(ApiError) as error:
        await process_once(env.app.state.db, worker)
    assert error.value.code == ErrorCode.IDEMPOTENCY_KEY_REUSED

    tasks = (await env.member.get(f"{API}/tasks", headers=owner)).json()["items"]
    assert next(task for task in tasks if task["id"] == original_id)["status"] == "completed"
    assert next(task for task in tasks if task["id"] == replacement_id)["status"] == "open"
    assert (await env.member.get(f"{API}/interactions", headers=owner)).json()["items"] == []


async def test_reprocessing_shopping_completion_does_not_purchase_new_same_name_item(
    env: Env, tmp_path: Path
) -> None:
    from app.core.errors import ApiError, ErrorCode
    from app.domains.capture.assistant import Assistant
    from app.domains.capture.assistant_types import Extraction, ProposedIntent, TurnInput
    from app.domains.capture.service import reprocess
    from app.domains.identity.content_access import ContentAccess

    owner = bearer((await enrolled_device(env, "Shopping replay owner"))["access_token"])
    original = await env.member.post(
        f"{API}/shopping/items",
        json={"name": "fennel seeds", "quantity": "1", "unit": "kg"},
        headers={**owner, "Idempotency-Key": str(uuid4())},
    )
    assert original.status_code == 201
    original_id = original.json()["id"]
    capture = await env.member.post(
        f"{API}/captures",
        json={**PAYLOAD, "text": "Mark fennel seeds as purchased"},
        headers={**owner, "Idempotency-Key": str(uuid4())},
    )
    assert capture.status_code == 202
    capture_id = UUID(capture.json()["id"])

    class Provider:
        target = "fennel seeds"

        async def transcribe(self, file: Path) -> str:
            raise AssertionError("unexpected audio")

        async def extract(self, turn: TurnInput) -> Extraction:
            return Extraction(
                mode="propose",
                reply="I found the shopping item.",
                options=[],
                intents=[
                    ProposedIntent(
                        intent="shopping.complete",
                        subject="fennel seeds",
                        source_phrase="Mark fennel seeds as purchased",
                        detail=None,
                        confidence=0.99,
                        referenced_seq=None,
                        temporal_phrase=None,
                        target=self.target,
                    )
                ],
                target_seq=None,
            )

    provider = Provider()
    worker = Assistant(provider, tmp_path, extraction_model="test", transcription_model="test")
    assert await process_once(env.app.state.db, worker)
    items = (await env.member.get(f"{API}/shopping", headers=owner)).json()["items"]
    assert next(item for item in items if item["id"] == original_id)["status"] == "purchased"

    replacement = await env.member.post(
        f"{API}/shopping/items",
        json={"name": "fennel seeds", "quantity": "1", "unit": "kg"},
        headers={**owner, "Idempotency-Key": str(uuid4())},
    )
    assert replacement.status_code == 201
    replacement_id = replacement.json()["id"]
    provider.target = "FENNEL   seeds"
    me = (await env.member.get(f"{API}/auth/me", headers=owner)).json()
    access = ContentAccess(UUID(me["family"]["id"]), UUID(me["user"]["id"]))
    async with env.app.state.db.sessionmaker() as db:
        await reprocess(
            db, access, capture_id, uuid4(), version="assistant-shopping-completion-replay"
        )
        await db.commit()
    assert await process_once(env.app.state.db, worker)
    items = (await env.member.get(f"{API}/shopping", headers=owner)).json()["items"]
    assert next(item for item in items if item["id"] == original_id)["status"] == "purchased"
    assert next(item for item in items if item["id"] == replacement_id)["status"] == "active"

    provider.target = "fennel seeds with dill"
    async with env.app.state.db.sessionmaker() as db:
        await reprocess(
            db,
            access,
            capture_id,
            uuid4(),
            version="assistant-shopping-completion-target-change",
        )
        await db.commit()
    with pytest.raises(ApiError) as error:
        await process_once(env.app.state.db, worker)
    assert error.value.code == ErrorCode.IDEMPOTENCY_KEY_REUSED

    items = (await env.member.get(f"{API}/shopping", headers=owner)).json()["items"]
    assert next(item for item in items if item["id"] == original_id)["status"] == "purchased"
    assert next(item for item in items if item["id"] == replacement_id)["status"] == "active"


async def test_duplicate_assistant_shopping_adds_do_not_increase_quantity(
    env: Env, tmp_path: Path
) -> None:
    from app.domains.capture.assistant import Assistant
    from app.domains.capture.assistant_types import Extraction, ProposedIntent, TurnInput

    owner = bearer((await enrolled_device(env, "Shopping owner"))["access_token"])

    class Provider:
        async def transcribe(self, file: Path) -> str:
            raise AssertionError("unexpected audio")

        async def extract(self, turn: TurnInput) -> Extraction:
            return Extraction(
                mode="propose",
                reply="I found the shopping item.",
                options=[],
                intents=[
                    ProposedIntent(
                        intent="shopping.add",
                        subject="fennel seeds",
                        source_phrase=turn.text,
                        detail=None,
                        confidence=0.99,
                        referenced_seq=None,
                        temporal_phrase=None,
                        quantity="2",
                        unit="kg",
                    )
                ],
                target_seq=None,
            )

    worker = Assistant(Provider(), tmp_path, extraction_model="test", transcription_model="test")
    for text in ("Add two kilograms of fennel seeds", "Get fennel seeds"):
        created = await env.member.post(
            f"{API}/captures",
            json={**PAYLOAD, "text": text},
            headers={**owner, "Idempotency-Key": str(uuid4())},
        )
        assert created.status_code == 202
        assert await process_once(env.app.state.db, worker)
    items = (await env.member.get(f"{API}/shopping", headers=owner)).json()["items"]
    assert len(items) == 1
    assert items[0]["name"] == "fennel seeds"
    assert Decimal(items[0]["quantity"]) == Decimal("2")
    assert items[0]["unit"] == "kg"
    assert items[0]["source_capture"] is None


async def test_other_member_assignment_requires_exact_owner_confirmation_and_is_single_use(
    env: Env, tmp_path: Path
) -> None:
    from app.domains.capture.assistant import Assistant
    from app.domains.capture.assistant_types import Extraction, ProposedIntent, TurnInput

    owner_session = await enrolled_device(
        env, "Task owner", decision={"type": "create_member", "display_name": "Task owner"}
    )
    owner = bearer(owner_session["access_token"])
    assignee_session = await enrolled_device(
        env, "Task assignee", decision={"type": "create_member", "display_name": "Task assignee"}
    )
    assignee = bearer(assignee_session["access_token"])
    family_members = await env.sql(
        "SELECT display_name, family_id FROM users "
        "WHERE display_name IN ('Task owner', 'Task assignee')"
    )
    assert len(family_members) == 2 and family_members[0][1] == family_members[1][1]

    class Provider:
        async def transcribe(self, file: Path) -> str:
            raise AssertionError("unexpected audio")

        async def extract(self, turn: TurnInput) -> Extraction:
            return Extraction(
                mode="propose",
                reply="I can assign that task.",
                options=[],
                intents=[
                    ProposedIntent(
                        intent="task.create",
                        subject="Pack fennel seeds",
                        source_phrase=turn.text,
                        detail="For the trip",
                        confidence=0.99,
                        referenced_seq=None,
                        temporal_phrase=None,
                        assignee_name="Task assignee",
                    )
                ],
                target_seq=None,
            )

    capture = await env.member.post(
        f"{API}/captures",
        json={**PAYLOAD, "text": "Ask Task assignee to pack fennel seeds"},
        headers={**owner, "Idempotency-Key": str(uuid4())},
    )
    assert capture.status_code == 202
    worker = Assistant(Provider(), tmp_path, extraction_model="test", transcription_model="test")
    assert await process_once(env.app.state.db, worker)
    assert (await env.member.get(f"{API}/tasks", headers=owner)).json()["items"] == []

    actions_response = await env.member.get(f"{API}/actions", headers=owner)
    actions = actions_response.json()["items"]
    interactions = (await env.member.get(f"{API}/interactions", headers=owner)).json()["items"]
    assert len(actions) == 1, (interactions[0]["prompt"], family_members)
    action = actions[0]
    assert action["status"] == "awaiting_confirmation"
    interaction_path = f"{API}/interactions/{action['interaction_id']}"
    interaction = (await env.member.get(interaction_path, headers=owner)).json()
    proposal = interaction["proposed_action"]
    assert proposal["intent"] == "task.create"
    assert any("Pack fennel seeds" in detail["value"] for detail in proposal["details"])
    assert any("For the trip" in detail["value"] for detail in proposal["details"])
    assert any(detail["value"] == "normal" for detail in proposal["details"])
    assert any(detail["value"] == "private" for detail in proposal["details"])
    unauthorized = await env.member.post(
        f"{interaction_path}/resolve",
        json={"type": "confirm", "action_digest": proposal["action_digest"]},
        headers={**assignee, "Idempotency-Key": str(uuid4())},
    )
    assert unauthorized.status_code == 404
    stale = await env.member.post(
        f"{interaction_path}/resolve",
        json={"type": "confirm", "action_digest": "0" * 64},
        headers={**owner, "Idempotency-Key": str(uuid4())},
    )
    assert stale.status_code == 409

    key = str(uuid4())
    confirmed = await env.member.post(
        f"{interaction_path}/resolve",
        json={"type": "confirm", "action_digest": proposal["action_digest"]},
        headers={**owner, "Idempotency-Key": key},
    )
    assert confirmed.status_code == 200
    replay = await env.member.post(
        f"{interaction_path}/resolve",
        json={"type": "confirm", "action_digest": proposal["action_digest"]},
        headers={**owner, "Idempotency-Key": key},
    )
    assert replay.status_code == 200
    assert replay.json() == confirmed.json()
    task_list = (await env.member.get(f"{API}/tasks", headers=assignee)).json()["items"]
    assert len(task_list) == 1
    assert task_list[0]["title"] == "Pack fennel seeds"
    assignee_id = assignee_session["me"]["user"]["id"]
    assert task_list[0]["assignee_id"] == assignee_id
    replay_with_new_key = await env.member.post(
        f"{interaction_path}/resolve",
        json={"type": "confirm", "action_digest": proposal["action_digest"]},
        headers={**owner, "Idempotency-Key": str(uuid4())},
    )
    assert replay_with_new_key.status_code == 409


async def test_ambiguous_completion_target_creates_one_clarification_not_a_write(
    env: Env, tmp_path: Path
) -> None:
    from app.domains.capture.assistant import Assistant
    from app.domains.capture.assistant_types import Extraction, ProposedIntent, TurnInput

    owner = bearer((await enrolled_device(env, "Target owner"))["access_token"])
    for key in (uuid4(), uuid4()):
        created = await env.member.post(
            f"{API}/tasks",
            json={"title": "Water plants"},
            headers={**owner, "Idempotency-Key": str(key)},
        )
        assert created.status_code == 201

    class Provider:
        async def transcribe(self, file: Path) -> str:
            raise AssertionError("unexpected audio")

        async def extract(self, turn: TurnInput) -> Extraction:
            return Extraction(
                mode="propose",
                reply="I found the task to complete.",
                options=[],
                intents=[
                    ProposedIntent(
                        intent="task.complete",
                        subject="Water plants",
                        source_phrase=turn.text,
                        detail=None,
                        confidence=0.99,
                        referenced_seq=None,
                        temporal_phrase=None,
                        target="Water plants",
                    )
                ],
                target_seq=None,
            )

    capture = await env.member.post(
        f"{API}/captures",
        json={**PAYLOAD, "text": "Complete Water plants"},
        headers={**owner, "Idempotency-Key": str(uuid4())},
    )
    assert capture.status_code == 202
    worker = Assistant(Provider(), tmp_path, extraction_model="test", transcription_model="test")
    assert await process_once(env.app.state.db, worker)
    tasks = (await env.member.get(f"{API}/tasks", headers=owner)).json()["items"]
    assert len(tasks) == 2
    assert {task["status"] for task in tasks} == {"open"}
    interactions = (await env.member.get(f"{API}/interactions", headers=owner)).json()["items"]
    assert len(interactions) == 1
    assert interactions[0]["type"] == "clarification"
    assert interactions[0]["options"] == []
    assert "which" in interactions[0]["prompt"].casefold()


async def test_fennel_idea_links_only_to_a_unique_family_trip(env: Env, tmp_path: Path) -> None:
    from app.domains.capture.assistant import Assistant
    from app.domains.capture.assistant_types import Extraction, ProposedIntent, TurnInput

    owner_decision = {"type": "create_member", "display_name": "Trip idea owner"}
    owner_session = await enrolled_device(env, "Trip idea owner", decision=owner_decision)
    owner = bearer(owner_session["access_token"])
    trip_response = await env.member.post(
        f"{API}/trips",
        json={"destination": "Russia", "visibility": "family"},
        headers={**owner, "Idempotency-Key": str(uuid4())},
    )
    assert trip_response.status_code == 201
    trip_id = trip_response.json()["id"]

    class Provider:
        async def transcribe(self, file: Path) -> str:
            raise AssertionError("unexpected audio")

        async def extract(self, turn: TurnInput) -> Extraction:
            return Extraction(
                mode="propose",
                reply="I found an idea for the trip.",
                options=[],
                intents=[
                    ProposedIntent(
                        intent="idea.create",
                        subject="Bring fennel seeds",
                        source_phrase=turn.text,
                        detail=None,
                        confidence=0.99,
                        referenced_seq=None,
                        temporal_phrase=None,
                        visibility="family",
                        trip_reference="Russia",
                    )
                ],
                target_seq=None,
            )

    worker = Assistant(Provider(), tmp_path, extraction_model="test", transcription_model="test")
    capture = await env.member.post(
        f"{API}/captures",
        json={
            **PAYLOAD,
            "text": "Bring fennel seeds from Russia",
            "visibility": "family",
        },
        headers={**owner, "Idempotency-Key": str(uuid4())},
    )
    assert capture.status_code == 202
    assert await process_once(env.app.state.db, worker)
    ideas = (await env.member.get(f"{API}/ideas", headers=owner)).json()["items"]
    assert len(ideas) == 1
    assert ideas[0]["title"] == "Bring fennel seeds"
    assert [trip["id"] for trip in ideas[0]["trips"]] == [trip_id]
    assert ideas[0]["source_captures"][0]["id"] == capture.json()["id"]

    duplicate = await env.member.post(
        f"{API}/trips",
        json={"destination": "Russia", "visibility": "family"},
        headers={**owner, "Idempotency-Key": str(uuid4())},
    )
    assert duplicate.status_code == 201
    capture = await env.member.post(
        f"{API}/captures",
        json={
            **PAYLOAD,
            "text": "Bring more fennel seeds from Russia",
            "visibility": "family",
        },
        headers={**owner, "Idempotency-Key": str(uuid4())},
    )
    assert capture.status_code == 202
    assert await process_once(env.app.state.db, worker)
    ideas = (await env.member.get(f"{API}/ideas", headers=owner)).json()["items"]
    assert len(ideas) == 1
    assert ideas[0]["source_captures"][0]["id"] != capture.json()["id"]
    interactions = (await env.member.get(f"{API}/interactions", headers=owner)).json()["items"]
    assert len(interactions) == 1
    assert interactions[0]["type"] == "clarification"
    assert "which trip" in interactions[0]["prompt"].casefold()


async def test_trip_create_uses_resolved_date_and_private_source_visibility(
    env: Env, tmp_path: Path
) -> None:
    from app.domains.capture.assistant import Assistant
    from app.domains.capture.assistant_types import Extraction, ProposedIntent, TurnInput
    from app.domains.temporal import resolve

    owner = bearer((await enrolled_device(env, "Trip creator"))["access_token"])
    phrase = "tomorrow"
    expected_date = None

    class Provider:
        async def transcribe(self, file: Path) -> str:
            raise AssertionError("unexpected audio")

        async def extract(self, turn: TurnInput) -> Extraction:
            nonlocal expected_date
            expected_date = resolve(phrase, now=turn.now, timezone=turn.timezone).local_date
            return Extraction(
                mode="propose",
                reply="I found a trip.",
                options=[],
                intents=[
                    ProposedIntent(
                        intent="trip.create",
                        subject="Russia",
                        source_phrase=turn.text,
                        detail=None,
                        confidence=0.99,
                        referenced_seq=None,
                        temporal_phrase=phrase,
                    )
                ],
                target_seq=None,
            )

    capture = await env.member.post(
        f"{API}/captures",
        json={**PAYLOAD, "text": "Plan a trip to Russia tomorrow"},
        headers={**owner, "Idempotency-Key": str(uuid4())},
    )
    assert capture.status_code == 202
    worker = Assistant(Provider(), tmp_path, extraction_model="test", transcription_model="test")
    assert await process_once(env.app.state.db, worker)
    trips = (await env.member.get(f"{API}/trips", headers=owner)).json()["items"]
    assert len(trips) == 1
    assert expected_date is not None
    assert trips[0]["destination"] == "Russia"
    assert trips[0]["start_date"] == expected_date.isoformat()
    assert trips[0]["end_date"] == expected_date.isoformat()
    assert trips[0]["visibility"] == "private"
    assert trips[0]["source_captures"][0]["id"] == capture.json()["id"]


async def test_task_due_time_keeps_temporal_resolver_provenance(env: Env, tmp_path: Path) -> None:
    from app.domains.capture.assistant import Assistant
    from app.domains.capture.assistant_types import Extraction, ProposedIntent, TurnInput
    from app.domains.temporal import resolve

    owner = bearer((await enrolled_device(env, "Temporal owner"))["access_token"])
    phrase = "tomorrow at 09:00 UTC+01:00"
    expected = None

    class Provider:
        async def transcribe(self, file: Path) -> str:
            raise AssertionError("unexpected audio")

        async def extract(self, turn: TurnInput) -> Extraction:
            nonlocal expected
            expected = resolve(phrase, now=turn.now, timezone=turn.timezone)
            return Extraction(
                mode="propose",
                reply="I found a task with a due time.",
                options=[],
                intents=[
                    ProposedIntent(
                        intent="task.create",
                        subject="Pack fennel seeds",
                        source_phrase=turn.text,
                        detail=None,
                        confidence=0.99,
                        referenced_seq=None,
                        temporal_phrase=phrase,
                    )
                ],
                target_seq=None,
            )

    capture = await env.member.post(
        f"{API}/captures",
        json={**PAYLOAD, "text": f"Pack fennel seeds {phrase}"},
        headers={**owner, "Idempotency-Key": str(uuid4())},
    )
    assert capture.status_code == 202
    worker = Assistant(Provider(), tmp_path, extraction_model="test", transcription_model="test")
    assert await process_once(env.app.state.db, worker)
    tasks = (await env.member.get(f"{API}/tasks", headers=owner)).json()["items"]
    assert len(tasks) == 1
    assert expected is not None
    assert datetime.fromisoformat(tasks[0]["due_at"].replace("Z", "+00:00")) == expected.instant
    assert tasks[0]["temporal_phrase"] == phrase
    assert tasks[0]["temporal_resolution_version"] == "temporal-v1"


async def test_ambiguous_shopping_unit_requests_clarification_without_adding_duplicate(
    env: Env, tmp_path: Path
) -> None:
    from app.domains.capture.assistant import Assistant
    from app.domains.capture.assistant_types import Extraction, ProposedIntent, TurnInput

    owner = bearer((await enrolled_device(env, "Unit owner"))["access_token"])
    existing = await env.member.post(
        f"{API}/shopping/items",
        json={"name": "fennel seeds", "quantity": "1", "unit": "kg"},
        headers={**owner, "Idempotency-Key": str(uuid4())},
    )
    assert existing.status_code == 201

    class Provider:
        async def transcribe(self, file: Path) -> str:
            raise AssertionError("unexpected audio")

        async def extract(self, turn: TurnInput) -> Extraction:
            return Extraction(
                mode="propose",
                reply="I found a different unit.",
                options=[],
                intents=[
                    ProposedIntent(
                        intent="shopping.add",
                        subject="fennel seeds",
                        source_phrase=turn.text,
                        detail=None,
                        confidence=0.99,
                        referenced_seq=None,
                        temporal_phrase=None,
                        quantity="2",
                        unit="lb",
                    )
                ],
                target_seq=None,
            )

    capture = await env.member.post(
        f"{API}/captures",
        json={**PAYLOAD, "text": "Add two pounds of fennel seeds"},
        headers={**owner, "Idempotency-Key": str(uuid4())},
    )
    assert capture.status_code == 202
    worker = Assistant(Provider(), tmp_path, extraction_model="test", transcription_model="test")
    assert await process_once(env.app.state.db, worker)
    items = (await env.member.get(f"{API}/shopping", headers=owner)).json()["items"]
    assert len(items) == 1
    assert items[0]["unit"] == "kg"
    interactions = (await env.member.get(f"{API}/interactions", headers=owner)).json()["items"]
    assert len(interactions) == 1
    assert interactions[0]["type"] == "clarification"
    assert "different unit" in interactions[0]["prompt"].casefold()


async def test_trip_reference_from_another_family_is_not_linked_or_exposed(
    env: Env, tmp_path: Path
) -> None:
    from app.domains.capture.assistant import Assistant
    from app.domains.capture.assistant_types import Extraction, ProposedIntent, TurnInput
    from app.domains.identity.models import Family, User
    from app.domains.trips.models import TripRow

    owner_decision = {"type": "create_member", "display_name": "Reference owner"}
    owner_session = await enrolled_device(env, "Reference owner", decision=owner_decision)
    owner = bearer(owner_session["access_token"])
    async with env.app.state.db.sessionmaker() as db:
        family = Family(name="Foreign family", timezone="UTC")
        db.add(family)
        await db.flush()
        foreign_member = User(family_id=family.id, display_name="Foreign", role="member")
        db.add(foreign_member)
        await db.flush()
        foreign_trip = TripRow(
            family_id=family.id,
            owner_id=foreign_member.id,
            created_by=foreign_member.id,
            destination="Private family destination",
            start_date=None,
            end_date=None,
            visibility="family",
            idempotency_key=uuid4(),
            request_hash="0" * 64,
        )
        db.add(foreign_trip)
        await db.commit()
        foreign_destination = foreign_trip.destination

    class Provider:
        async def transcribe(self, file: Path) -> str:
            raise AssertionError("unexpected audio")

        async def extract(self, turn: TurnInput) -> Extraction:
            return Extraction(
                mode="propose",
                reply="I found an idea.",
                options=[],
                intents=[
                    ProposedIntent(
                        intent="idea.create",
                        subject="Bring fennel seeds",
                        source_phrase=turn.text,
                        detail=None,
                        confidence=0.99,
                        referenced_seq=None,
                        temporal_phrase=None,
                        trip_reference=foreign_destination,
                    )
                ],
                target_seq=None,
            )

    capture = await env.member.post(
        f"{API}/captures",
        json={**PAYLOAD, "text": "Bring fennel seeds from that trip"},
        headers={**owner, "Idempotency-Key": str(uuid4())},
    )
    assert capture.status_code == 202
    worker = Assistant(Provider(), tmp_path, extraction_model="test", transcription_model="test")
    assert await process_once(env.app.state.db, worker)
    ideas = (await env.member.get(f"{API}/ideas", headers=owner)).json()["items"]
    assert len(ideas) == 1
    assert ideas[0]["trips"] == []
    assert ideas[0]["source_captures"][0]["id"] == capture.json()["id"]
    assert foreign_destination not in str(ideas[0])


async def test_ambiguous_trip_participant_does_not_create_trip(env: Env, tmp_path: Path) -> None:
    from app.domains.capture.assistant import Assistant
    from app.domains.capture.assistant_types import Extraction, ProposedIntent, TurnInput

    owner = bearer((await enrolled_device(env, "Trip owner"))["access_token"])
    for _ in range(2):
        decision = {"type": "create_member", "display_name": "Alex"}
        created = await enrolled_device(env, decision=decision)
        assert created["me"]["user"]["display_name"] == "Alex"

    class Provider:
        async def transcribe(self, file: Path) -> str:
            raise AssertionError("unexpected audio")

        async def extract(self, turn: TurnInput) -> Extraction:
            return Extraction(
                mode="propose",
                reply="I found a trip.",
                options=[],
                intents=[
                    ProposedIntent(
                        intent="trip.create",
                        subject="Russia",
                        source_phrase=turn.text,
                        detail=None,
                        confidence=0.99,
                        referenced_seq=None,
                        temporal_phrase=None,
                        participant_names=["Alex"],
                    )
                ],
                target_seq=None,
            )

    capture = await env.member.post(
        f"{API}/captures",
        json={**PAYLOAD, "text": "Plan a trip to Russia with Alex"},
        headers={**owner, "Idempotency-Key": str(uuid4())},
    )
    assert capture.status_code == 202
    worker = Assistant(Provider(), tmp_path, extraction_model="test", transcription_model="test")
    assert await process_once(env.app.state.db, worker)
    trips = (await env.member.get(f"{API}/trips", headers=owner)).json()["items"]
    assert trips == []
    interactions = (await env.member.get(f"{API}/interactions", headers=owner)).json()["items"]
    assert len(interactions) == 1
    assert interactions[0]["type"] == "clarification"
    assert "alex" in interactions[0]["prompt"].casefold()


async def test_ambiguous_trip_date_requests_a_date_clarification(env: Env, tmp_path: Path) -> None:
    from app.domains.capture.assistant import Assistant
    from app.domains.capture.assistant_types import Extraction, ProposedIntent, TurnInput

    owner = bearer((await enrolled_device(env, "Date owner"))["access_token"])

    class Provider:
        async def transcribe(self, file: Path) -> str:
            raise AssertionError("unexpected audio")

        async def extract(self, turn: TurnInput) -> Extraction:
            return Extraction(
                mode="propose",
                reply="I found a trip.",
                options=[],
                intents=[
                    ProposedIntent(
                        intent="trip.create",
                        subject="Russia",
                        source_phrase=turn.text,
                        detail=None,
                        confidence=0.99,
                        referenced_seq=None,
                        temporal_phrase="03/04/2027",
                    )
                ],
                target_seq=None,
            )

    capture = await env.member.post(
        f"{API}/captures",
        json={**PAYLOAD, "text": "Plan a trip to Russia on 03/04/2027"},
        headers={**owner, "Idempotency-Key": str(uuid4())},
    )
    assert capture.status_code == 202
    worker = Assistant(Provider(), tmp_path, extraction_model="test", transcription_model="test")
    assert await process_once(env.app.state.db, worker)
    assert (await env.member.get(f"{API}/trips", headers=owner)).json()["items"] == []
    interactions = (await env.member.get(f"{API}/interactions", headers=owner)).json()["items"]
    assert len(interactions) == 1
    assert interactions[0]["type"] == "clarification"
    assert "clarify the date" in interactions[0]["prompt"].casefold()
