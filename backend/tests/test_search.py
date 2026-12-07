from typing import Any, cast
from uuid import UUID, uuid4

from pydantic import SecretStr

from app.api.v1.schemas.assistant import SearchRequest
from app.domains.capture.assistant import Assistant
from app.domains.capture.assistant_types import (
    Extraction,
    ReferenceCandidate,
    TurnInput,
)
from app.domains.identity.content_access import ContentAccess
from app.domains.knowledge import embeddings as knowledge_embeddings
from app.domains.knowledge import search as knowledge_search
from tests.test_identity import API, Env, bearer, enrolled_device
from tests.test_identity import env as env  # noqa: F401


async def _create_capture(
    env: Env, token: str, text: str, *, visibility: str | None = None
) -> dict[str, Any]:
    body: dict[str, Any] = {
        "source": "chat_text",
        "text": text,
        "client_created_at": "2026-12-06T17:00:00Z",
    }
    if visibility is not None:
        body["visibility"] = visibility
    response = await env.member.post(
        f"{API}/captures",
        json=body,
        headers={**bearer(token), "Idempotency-Key": str(uuid4())},
    )
    assert response.status_code == 202
    return cast(dict[str, Any], response.json())


async def test_search_filters_private_captures_before_returning_hits(env: Env) -> None:
    owner = await enrolled_device(env, "Owner")
    peer = await enrolled_device(env, "Peer")
    private = await _create_capture(
        env, owner["access_token"], "Autumn expedition private packing list"
    )
    shared = await _create_capture(
        env,
        owner["access_token"],
        "Autumn expedition family map",
        visibility="family",
    )

    owner_results = await env.member.get(
        f"{API}/search",
        params={"q": "autumn expedition"},
        headers=bearer(owner["access_token"]),
    )
    assert owner_results.status_code == 200
    assert {hit["capture_id"] for hit in owner_results.json()["items"]} == {
        private["id"],
        shared["id"],
    }

    peer_results = await env.member.get(
        f"{API}/search",
        params={"q": "autumn expedition"},
        headers=bearer(peer["access_token"]),
    )
    assert peer_results.status_code == 200
    peer_body = peer_results.text
    assert [hit["capture_id"] for hit in peer_results.json()["items"]] == [shared["id"]]
    assert private["id"] not in peer_body
    assert "private packing list" not in peer_body


async def test_search_quoted_phrase_prioritizes_adjacent_terms(env: Env) -> None:
    owner = await enrolled_device(env)
    exact = await _create_capture(
        env, owner["access_token"], "Bring warm clothes for autumn expedition"
    )
    reversed_terms = await _create_capture(
        env, owner["access_token"], "Bring warm clothes for expedition before autumn"
    )

    response = await env.member.get(
        f"{API}/search",
        params={"q": '"autumn expedition"'},
        headers=bearer(owner["access_token"]),
    )

    assert response.status_code == 200
    assert [hit["capture_id"] for hit in response.json()["items"]] == [exact["id"]]
    assert reversed_terms["id"] not in response.text


async def test_search_rejects_blank_query(env: Env) -> None:
    owner = await enrolled_device(env)
    response = await env.member.get(
        f"{API}/search", params={"q": "   "}, headers=bearer(owner["access_token"])
    )
    assert response.status_code == 422


async def test_search_requires_an_enrolled_member(env: Env) -> None:
    admin_cookie = {"Cookie": f"miveralta_admin={env.admin.cookies['miveralta_admin']}"}
    for headers in ({}, admin_cookie):
        response = await env.member.get(f"{API}/search", params={"q": "picnic"}, headers=headers)
        assert response.status_code == 401

    response = await env.member.get(
        f"{API}/search",
        params={"q": "picnic"},
        headers={"Authorization": "Bearer invalid"},
    )
    assert response.status_code == 401


async def test_search_validates_limits_and_filters_status(env: Env) -> None:
    owner = await enrolled_device(env)
    await _create_capture(env, owner["access_token"], "Family picnic list")
    headers = bearer(owner["access_token"])

    for limit in (0, 101):
        invalid = await env.member.get(
            f"{API}/search", params={"q": "picnic", "limit": limit}, headers=headers
        )
        assert invalid.status_code == 422

    received = await env.member.get(
        f"{API}/search",
        params={"q": "picnic", "status": "received"},
        headers=headers,
    )
    processed = await env.member.get(
        f"{API}/search",
        params={"q": "picnic", "status": "processed"},
        headers=headers,
    )
    after = await env.member.get(
        f"{API}/search",
        params={"q": "picnic", "created_after": "2099-01-01T00:00:00Z"},
        headers=headers,
    )
    before = await env.member.get(
        f"{API}/search",
        params={"q": "picnic", "created_before": "2000-01-01T00:00:00Z"},
        headers=headers,
    )
    assert len(received.json()["items"]) == 1
    assert processed.json()["items"] == []
    assert after.json()["items"] == []
    assert before.json()["items"] == []


async def test_search_cursor_paginates_ranked_results_without_duplicates(env: Env) -> None:
    owner = await enrolled_device(env)
    captures = [
        await _create_capture(env, owner["access_token"], f"Family picnic list item {index}")
        for index in range(3)
    ]
    headers = bearer(owner["access_token"])

    first = await env.member.get(
        f"{API}/search", params={"q": "picnic", "limit": 2}, headers=headers
    )
    assert first.status_code == 200
    assert len(first.json()["items"]) == 2
    assert first.json()["next_cursor"] is not None

    second = await env.member.get(
        f"{API}/search",
        params={"q": "picnic", "limit": 2, "cursor": first.json()["next_cursor"]},
        headers=headers,
    )
    first_ids = [hit["capture_id"] for hit in first.json()["items"]]
    second_ids = [hit["capture_id"] for hit in second.json()["items"]]
    assert second.status_code == 200
    assert len(second_ids) == 1
    assert set(first_ids).isdisjoint(second_ids)
    assert set(first_ids + second_ids) == {capture["id"] for capture in captures}
    assert second.json()["next_cursor"] is None


async def test_search_rejects_malformed_cursor(env: Env) -> None:
    owner = await enrolled_device(env)
    response = await env.member.get(
        f"{API}/search",
        params={"q": "picnic", "cursor": "not-a-valid-cursor"},
        headers=bearer(owner["access_token"]),
    )
    assert response.status_code == 400


async def test_search_augments_lexical_results_with_authorized_semantic_matches(
    env: Env,
) -> None:
    await env.sql("DELETE FROM jobs WHERE job_type = 'knowledge.embed'")
    member = await enrolled_device(env)
    env.app.state.settings = env.app.state.settings.model_copy(
        update={
            "embeddings_enabled": True,
            "openai_api_key": SecretStr("test-key"),
            "openai_embedding_model": "text-embedding-3-small",
        }
    )
    semantic = await _create_capture(env, member["access_token"], "A vector-related private note")
    lexical = await _create_capture(env, member["access_token"], "The query phrase appears here")

    class SyntheticProvider:
        async def embed(self, text: str) -> list[float]:
            if text == "query phrase":
                return [1.0, *([0.0] * 1535)]
            if text == "A vector-related private note":
                return [1.0, *([0.0] * 1535)]
            return [0.0, 1.0, *([0.0] * 1534)]

    provider = SyntheticProvider()
    assert await knowledge_embeddings.process_once(
        env.app.state.db, provider, "text-embedding-3-small"
    )
    assert await knowledge_embeddings.process_once(
        env.app.state.db, provider, "text-embedding-3-small"
    )
    me = (await env.member.get("/api/v1/auth/me", headers=bearer(member["access_token"]))).json()
    access = ContentAccess(UUID(me["family"]["id"]), UUID(me["user"]["id"]))
    async with env.app.state.db.sessionmaker() as db:
        results = await knowledge_search.search_captures(
            db,
            access,
            SearchRequest(q="query phrase", limit=1),
            provider,
            "text-embedding-3-small",
        )
    assert [hit.capture_id for hit in results.items] == [UUID(semantic["id"])]
    assert results.next_cursor is not None
    async with env.app.state.db.sessionmaker() as db:
        next_page = await knowledge_search.search_captures(
            db,
            access,
            SearchRequest(q="query phrase", limit=1, cursor=results.next_cursor),
            provider,
            "text-embedding-3-small",
        )
    assert [hit.capture_id for hit in next_page.items] == [UUID(lexical["id"])]

    peer = await enrolled_device(env, "Peer")
    peer_me = (await env.member.get("/api/v1/auth/me", headers=bearer(peer["access_token"]))).json()
    async with env.app.state.db.sessionmaker() as db:
        peer_results = await knowledge_search.search_captures(
            db,
            ContentAccess(UUID(peer_me["family"]["id"]), UUID(peer_me["user"]["id"])),
            SearchRequest(q="query phrase"),
            provider,
            "text-embedding-3-small",
        )
    assert semantic["id"] not in {str(hit.capture_id) for hit in peer_results.items}
    assert lexical["id"] not in {str(hit.capture_id) for hit in peer_results.items}


async def test_search_falls_back_to_lexical_when_semantic_provider_fails(env: Env) -> None:
    from app.infrastructure.openai_capture import EmbeddingFailure

    member = await enrolled_device(env)
    capture = await _create_capture(
        env, member["access_token"], "The query phrase is in this capture"
    )
    me = (await env.member.get("/api/v1/auth/me", headers=bearer(member["access_token"]))).json()

    class FailingProvider:
        async def embed(self, _: str) -> list[float]:
            raise EmbeddingFailure("embedding_unavailable")

    async with env.app.state.db.sessionmaker() as db:
        results = await knowledge_search.search_captures(
            db,
            ContentAccess(UUID(me["family"]["id"]), UUID(me["user"]["id"])),
            SearchRequest(q="query phrase"),
            FailingProvider(),
            "text-embedding-3-small",
        )

    assert [hit.capture_id for hit in results.items] == [UUID(capture["id"])]


async def test_topics_and_relationship_suggestions_are_reviewable_and_undoable(
    env: Env, tmp_path: Any
) -> None:
    await env.sql("DELETE FROM jobs")
    owner = await enrolled_device(env)
    target = await _create_capture(
        env, owner["access_token"], "Weekend trip to Madrid", visibility="family"
    )
    from app.domains.capture.processing import process_once

    assert await process_once(env.app.state.db)
    source = await _create_capture(
        env, owner["access_token"], "Add a museum to that trip", visibility="family"
    )

    class Provider:
        async def transcribe(self, file: Any) -> str:
            raise AssertionError("unexpected audio")

        async def extract(self, turn: TurnInput) -> Extraction:
            return Extraction(
                mode="discussion",
                reply="I linked this to the trip.",
                options=[],
                intents=[],
                target_seq=None,
                topics=["family travel"],
                references=[
                    ReferenceCandidate(
                        target_seq=1,
                        relation_type="related_to",
                        rationale="Both messages discuss the same trip.",
                        confidence=0.8,
                    ),
                    ReferenceCandidate(
                        target_seq=1,
                        relation_type="part_of",
                        rationale="The museum is an explicit addition to the trip.",
                        confidence=0.96,
                    ),
                    ReferenceCandidate(
                        target_seq=1,
                        relation_type="follows",
                        rationale="The museum plan follows the trip planning note.",
                        confidence=0.7,
                    ),
                ],
            )

    assistant = Assistant(
        Provider(), tmp_path, extraction_model="test-model", transcription_model="test-audio"
    )
    assert await process_once(env.app.state.db, assistant)
    topic_rows = await env.sql(
        "SELECT label FROM capture_topics WHERE capture_id = :capture_id",
        capture_id=source["id"],
    )
    assert topic_rows == [("family travel",)]
    suggestion_rows = await env.sql(
        "SELECT relation_type, status, provenance, confidence, rationale, model, prompt_version "
        "FROM capture_relationships WHERE source_capture_id = :capture_id",
        capture_id=source["id"],
    )
    assert {row[:2] for row in suggestion_rows} == {
        ("related_to", "pending"),
        ("part_of", "accepted"),
        ("follows", "pending"),
    }

    owner_headers = bearer(owner["access_token"])
    first_page = await env.member.get(
        f"{API}/knowledge/relationships",
        headers=owner_headers,
        params={"status": "pending", "limit": 1},
    )
    assert first_page.status_code == 200
    assert len(first_page.json()["items"]) == 1
    assert first_page.json()["next_cursor"] is not None
    second_page = await env.member.get(
        f"{API}/knowledge/relationships",
        headers=owner_headers,
        params={
            "status": "pending",
            "limit": 1,
            "cursor": first_page.json()["next_cursor"],
        },
    )
    assert second_page.status_code == 200
    assert len(second_page.json()["items"]) == 1
    assert second_page.json()["items"][0]["id"] != first_page.json()["items"][0]["id"]
    assert second_page.json()["next_cursor"] is None

    pending = await env.member.get(
        f"{API}/knowledge/relationships", headers=owner_headers, params={"status": "pending"}
    )
    assert pending.status_code == 200
    suggestion = next(
        item for item in pending.json()["items"] if item["relation_type"] == "related_to"
    )
    assert suggestion["source"]["id"] == source["id"]
    assert suggestion["target"]["id"] == target["id"]
    assert suggestion["provenance"] == "ai_inferred"
    suggestion_url = f"{API}/knowledge/relationships/{suggestion['id']}"
    accepted = await env.member.post(
        f"{suggestion_url}/resolve", json={"decision": "accept"}, headers=owner_headers
    )
    assert accepted.status_code == 200
    repeated = await env.member.post(
        f"{suggestion_url}/resolve", json={"decision": "reject"}, headers=owner_headers
    )
    assert repeated.status_code == 409
    undone = await env.member.post(f"{suggestion_url}/undo", headers=owner_headers)
    assert undone.status_code == 200
    rejected = await env.member.post(
        f"{suggestion_url}/resolve", json={"decision": "reject"}, headers=owner_headers
    )
    assert rejected.status_code == 200
    provenance_after = await env.sql(
        "SELECT provenance, confidence, rationale, model, prompt_version "
        "FROM capture_relationships WHERE id = :id",
        id=suggestion["id"],
    )
    assert provenance_after == [
        (
            "ai_inferred",
            0.8,
            "Both messages discuss the same trip.",
            "test-model",
            "assistant-extraction-v6",
        )
    ]
    target_search = await env.member.get(
        f"{API}/search",
        params={"q": "weekend trip"},
        headers=owner_headers,
    )
    target_hit = next(
        hit for hit in target_search.json()["items"] if hit["capture_id"] == target["id"]
    )
    assert [record["id"] for record in target_hit["related"]] == [source["id"]]
    topic_search = await env.member.get(
        f"{API}/search",
        params={"q": "family travel"},
        headers=owner_headers,
    )
    topic_hit = next(
        hit for hit in topic_search.json()["items"] if hit["capture_id"] == source["id"]
    )
    assert topic_hit["snippet"] == "Add a museum to that trip"

    updated_target = await env.member.patch(
        f"{API}/captures/{target['id']}",
        json={"visibility": "private"},
        headers=owner_headers,
    )
    assert updated_target.status_code == 200
    peer = await enrolled_device(env, "Relationship peer")
    peer_headers = bearer(peer["access_token"])
    peer_relations = await env.member.get(
        f"{API}/knowledge/relationships",
        headers=peer_headers,
        params={"status": "rejected"},
    )
    assert peer_relations.status_code == 200
    assert peer_relations.json()["items"] == []
    peer_search = await env.member.get(
        f"{API}/search",
        params={"q": "museum"},
        headers=peer_headers,
    )
    source_hit = peer_search.json()["items"][0]
    assert source_hit["capture_id"] == source["id"]
    assert source_hit["related"] == []
    denied_resolution = await env.member.post(
        f"{API}/knowledge/relationships/{suggestion['id']}/resolve",
        json={"decision": "accept"},
        headers=peer_headers,
    )
    assert denied_resolution.status_code == 404


async def test_stale_relationship_target_cannot_be_accepted(env: Env, tmp_path: Any) -> None:
    await env.sql("DELETE FROM jobs")
    owner = await enrolled_device(env)
    owner_headers = bearer(owner["access_token"])
    target = await _create_capture(env, owner["access_token"], "Weekend trip to Madrid")
    from app.domains.capture.processing import process_once

    assert await process_once(env.app.state.db)
    await _create_capture(env, owner["access_token"], "Add a museum to that trip")

    class ReferenceProvider:
        async def transcribe(self, file: Any) -> str:
            raise AssertionError("unexpected audio")

        async def extract(self, turn: TurnInput) -> Extraction:
            return Extraction(
                mode="discussion",
                reply="This relates to the earlier trip.",
                options=[],
                intents=[],
                target_seq=None,
                references=[
                    ReferenceCandidate(
                        target_seq=1,
                        relation_type="related_to",
                        rationale="Both messages discuss the same trip.",
                        confidence=0.8,
                    )
                ],
            )

    assistant = Assistant(
        ReferenceProvider(), tmp_path, extraction_model="test", transcription_model="test"
    )
    assert await process_once(env.app.state.db, assistant)
    pending = await env.member.get(
        f"{API}/knowledge/relationships", headers=owner_headers, params={"status": "pending"}
    )
    relation_id = pending.json()["items"][0]["id"]

    class CorrectionProvider:
        async def transcribe(self, file: Any) -> str:
            raise AssertionError("unexpected audio")

        async def extract(self, turn: TurnInput) -> Extraction:
            return Extraction(
                mode="correct",
                reply="I corrected the earlier message.",
                options=[],
                intents=[],
                target_seq=1,
            )

    correction = await _create_capture(env, owner["access_token"], "Correct the earlier trip")
    assert correction["id"] != target["id"]
    assert await process_once(
        env.app.state.db,
        Assistant(
            CorrectionProvider(), tmp_path, extraction_model="test", transcription_model="test"
        ),
    )
    assert await env.sql(
        "SELECT status FROM capture_relationships WHERE id = :id",
        id=relation_id,
    ) == [("expired",)]
    expired = await env.member.get(
        f"{API}/knowledge/relationships",
        headers=owner_headers,
        params={"status": "expired"},
    )
    assert expired.json()["items"][0]["id"] == relation_id
    stale = await env.member.post(
        f"{API}/knowledge/relationships/{relation_id}/resolve",
        json={"decision": "accept"},
        headers=owner_headers,
    )
    assert stale.status_code == 409
    assert stale.json()["error"]["code"] == "interaction_stale"
