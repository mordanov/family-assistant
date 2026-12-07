from uuid import uuid4

import httpx
import pytest
from pydantic import SecretStr, ValidationError

from app.core.config import Settings
from app.domains.capture.processing import process_once as process_capture_once
from app.domains.knowledge import embeddings as knowledge_embeddings
from app.infrastructure import openai_capture
from app.infrastructure.openai_capture import EmbeddingFailure
from tests.test_identity import API, Env, bearer, enrolled_device
from tests.test_identity import env as env  # noqa: F401


def test_embeddings_are_disabled_by_default() -> None:
    settings = Settings(_env_file=None)
    assert settings.embeddings_enabled is False


@pytest.mark.parametrize(
    "values",
    [
        {},
        {"openai_api_key": "test-key"},
        {"openai_embedding_model": "text-embedding-3-small"},
        {"openai_api_key": "test-key", "openai_embedding_model": "other-model"},
    ],
)
def test_enabled_embeddings_require_key_and_supported_explicit_model(
    values: dict[str, str],
) -> None:
    with pytest.raises(ValidationError):
        Settings(
            _env_file=None,
            embeddings_enabled=True,
            openai_api_key=values.get("openai_api_key"),
            openai_embedding_model=values.get("openai_embedding_model"),
        )


def test_embeddings_enable_with_supported_model_and_key() -> None:
    settings = Settings(
        _env_file=None,
        embeddings_enabled=True,
        openai_api_key="test-key",
        openai_embedding_model="text-embedding-3-small",
    )
    assert settings.embeddings_enabled is True
    assert settings.openai_embedding_model == "text-embedding-3-small"


async def test_pgvector_storage_is_installed_with_fixed_dimensions(env: Env) -> None:
    extensions = await env.sql("SELECT extname FROM pg_extension WHERE extname = 'vector'")
    assert extensions == [("vector",)]

    columns = await env.sql(
        """
        SELECT attname, format_type(atttypid, atttypmod)
        FROM pg_attribute
        WHERE attrelid = to_regclass('capture_embeddings') AND attnum > 0 AND NOT attisdropped
        """
    )
    column_types = dict(columns)
    assert column_types["embedding"] == "vector(1536)"
    assert {"capture_id", "model", "dimensions", "indexed_at"} <= column_types.keys()


@pytest.mark.asyncio
async def test_openai_embedding_uses_explicit_model_and_validates_dimensions() -> None:
    provider_type = getattr(openai_capture, "OpenAIEmbedding", None)
    assert provider_type is not None
    requests: list[httpx.Request] = []

    async def handle(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(200, json={"data": [{"embedding": [0.25] * 1536}]})

    async with httpx.AsyncClient(
        base_url="https://api.openai.com/v1/",
        transport=httpx.MockTransport(handle),
    ) as client:
        provider = provider_type(client, "test-key", "text-embedding-3-small")
        vector = await provider.embed("synthetic capture")

    assert len(vector) == 1536
    assert all(value == 0.25 for value in vector)
    assert len(requests) == 1
    assert requests[0].url.path == "/v1/embeddings"
    assert requests[0].headers["Authorization"] == "Bearer test-key"
    assert requests[0].read() == (b'{"model":"text-embedding-3-small","input":"synthetic capture"}')


@pytest.mark.asyncio
async def test_openai_embedding_rejects_wrong_vector_dimensions() -> None:
    provider_type = getattr(openai_capture, "OpenAIEmbedding", None)
    assert provider_type is not None

    async def handle(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"data": [{"embedding": [0.1, 0.2]}]})

    async with httpx.AsyncClient(
        base_url="https://api.openai.com/v1/",
        transport=httpx.MockTransport(handle),
    ) as client:
        provider = provider_type(client, "test-key", "text-embedding-3-small")
        with pytest.raises(openai_capture.EmbeddingFailure):
            await provider.embed("synthetic capture")


async def test_capture_creation_enqueues_embedding_only_when_opted_in(env: Env) -> None:
    await env.sql("DELETE FROM jobs WHERE job_type = 'knowledge.embed'")
    member = await enrolled_device(env)
    env.app.state.settings = env.app.state.settings.model_copy(
        update={
            "embeddings_enabled": True,
            "openai_api_key": SecretStr("test-key"),
            "openai_embedding_model": "text-embedding-3-small",
        }
    )
    body = {
        "source": "chat_text",
        "text": "Synthetic note for embedding",
        "client_created_at": "2026-12-06T17:00:00Z",
    }
    headers = {**bearer(member["access_token"]), "Idempotency-Key": str(uuid4())}
    first = await env.member.post(f"{API}/captures", json=body, headers=headers)
    replay = await env.member.post(f"{API}/captures", json=body, headers=headers)
    assert first.status_code == 202
    assert replay.status_code == 200
    jobs = await env.sql(
        "SELECT payload->>'capture_id' FROM jobs WHERE job_type = 'knowledge.embed'"
    )
    assert jobs == [(first.json()["id"],)]

    env.app.state.settings = env.app.state.settings.model_copy(update={"embeddings_enabled": False})
    disabled = await env.member.post(
        f"{API}/captures",
        json={**body, "text": "Another synthetic note"},
        headers={**bearer(member["access_token"]), "Idempotency-Key": str(uuid4())},
    )
    assert disabled.status_code == 202
    assert (await env.sql("SELECT count(*) FROM jobs WHERE job_type = 'knowledge.embed'"))[0][
        0
    ] == 1


async def test_embedding_worker_persists_one_versioned_vector(env: Env) -> None:
    await env.sql("DELETE FROM jobs WHERE job_type = 'knowledge.embed'")
    process_once = getattr(knowledge_embeddings, "process_once", None)
    assert process_once is not None
    member = await enrolled_device(env)
    env.app.state.settings = env.app.state.settings.model_copy(
        update={
            "embeddings_enabled": True,
            "openai_api_key": SecretStr("test-key"),
            "openai_embedding_model": "text-embedding-3-small",
        }
    )
    body = {
        "source": "chat_text",
        "text": "Synthetic semantic search note",
        "client_created_at": "2026-12-06T17:00:00Z",
    }
    response = await env.member.post(
        f"{API}/captures",
        json=body,
        headers={**bearer(member["access_token"]), "Idempotency-Key": str(uuid4())},
    )
    assert response.status_code == 202
    capture_id = response.json()["id"]

    class SyntheticProvider:
        async def embed(self, text: str) -> list[float]:
            assert text == body["text"]
            return [0.125] * 1536

    assert await process_once(env.app.state.db, SyntheticProvider(), "text-embedding-3-small")
    vectors = await env.sql(
        """
        SELECT model, dimensions, vector_dims(embedding)
        FROM capture_embeddings WHERE capture_id = :capture_id
        """,
        capture_id=capture_id,
    )
    assert vectors == [("text-embedding-3-small", 1536, 1536)]
    assert not await process_once(env.app.state.db, SyntheticProvider(), "text-embedding-3-small")


async def test_embedding_failure_retries_then_completes(env: Env) -> None:
    await env.sql("DELETE FROM jobs WHERE job_type = 'knowledge.embed'")
    process_once = getattr(knowledge_embeddings, "process_once", None)
    assert process_once is not None
    member = await enrolled_device(env)
    env.app.state.settings = env.app.state.settings.model_copy(
        update={
            "embeddings_enabled": True,
            "openai_api_key": SecretStr("test-key"),
            "openai_embedding_model": "text-embedding-3-small",
        }
    )
    body = {
        "source": "chat_text",
        "text": "Retryable synthetic embedding",
        "client_created_at": "2026-12-06T17:00:00Z",
    }
    response = await env.member.post(
        f"{API}/captures",
        json=body,
        headers={**bearer(member["access_token"]), "Idempotency-Key": str(uuid4())},
    )
    capture_id = response.json()["id"]

    class TemporarilyUnavailable:
        async def embed(self, text: str) -> list[float]:
            raise EmbeddingFailure("embedding_unavailable")

    assert await process_once(env.app.state.db, TemporarilyUnavailable(), "text-embedding-3-small")
    job = await env.sql(
        "SELECT status, attempts FROM jobs WHERE payload->>'capture_id' = :capture_id "
        "AND job_type = 'knowledge.embed'",
        capture_id=capture_id,
    )
    assert job == [("pending", 1)]
    await env.sql(
        "UPDATE jobs SET available_at = '2000-01-01T00:00:00+00:00' "
        "WHERE payload->>'capture_id' = :capture_id "
        "AND job_type = 'knowledge.embed'",
        capture_id=capture_id,
    )

    class SyntheticProvider:
        async def embed(self, text: str) -> list[float]:
            return [0.5] * 1536

    assert await process_once(env.app.state.db, SyntheticProvider(), "text-embedding-3-small")
    assert (
        await env.sql(
            "SELECT count(*) FROM capture_embeddings WHERE capture_id = :capture_id",
            capture_id=capture_id,
        )
    )[0][0] == 1


async def test_visibility_change_removes_derived_embedding(env: Env) -> None:
    await env.sql("DELETE FROM jobs WHERE job_type = 'knowledge.embed'")
    process_once = getattr(knowledge_embeddings, "process_once", None)
    assert process_once is not None
    member = await enrolled_device(env)
    env.app.state.settings = env.app.state.settings.model_copy(
        update={
            "embeddings_enabled": True,
            "openai_api_key": SecretStr("test-key"),
            "openai_embedding_model": "text-embedding-3-small",
        }
    )
    created = await env.member.post(
        f"{API}/captures",
        json={
            "source": "chat_text",
            "text": "Synthetic private text",
            "client_created_at": "2026-12-06T17:00:00Z",
        },
        headers={**bearer(member["access_token"]), "Idempotency-Key": str(uuid4())},
    )
    capture_id = created.json()["id"]

    class SyntheticProvider:
        async def embed(self, text: str) -> list[float]:
            return [0.75] * 1536

    assert await process_once(env.app.state.db, SyntheticProvider(), "text-embedding-3-small")
    assert (
        await env.sql(
            "SELECT count(*) FROM capture_embeddings WHERE capture_id = :capture_id",
            capture_id=capture_id,
        )
    )[0][0] == 1
    updated = await env.member.patch(
        f"{API}/captures/{capture_id}",
        json={"visibility": "family"},
        headers=bearer(member["access_token"]),
    )
    assert updated.status_code == 200
    assert (
        await env.sql(
            "SELECT count(*) FROM capture_embeddings WHERE capture_id = :capture_id",
            capture_id=capture_id,
        )
    )[0][0] == 0


async def test_scheduler_reindexes_after_capture_processing_updates_content_state(
    env: Env,
) -> None:
    await env.sql("DELETE FROM jobs WHERE job_type IN ('knowledge.embed', 'capture.process')")
    process_embedding = getattr(knowledge_embeddings, "process_once", None)
    schedule_index = getattr(knowledge_embeddings, "schedule_index_once", None)
    assert process_embedding is not None and schedule_index is not None
    member = await enrolled_device(env)
    env.app.state.settings = env.app.state.settings.model_copy(
        update={
            "embeddings_enabled": True,
            "openai_api_key": SecretStr("test-key"),
            "openai_embedding_model": "text-embedding-3-small",
        }
    )
    created = await env.member.post(
        f"{API}/captures",
        json={
            "source": "chat_text",
            "text": "Synthetic reindex note",
            "client_created_at": "2026-12-06T17:00:00Z",
        },
        headers={**bearer(member["access_token"]), "Idempotency-Key": str(uuid4())},
    )
    capture_id = created.json()["id"]

    class SyntheticProvider:
        async def embed(self, text: str) -> list[float]:
            return [0.25] * 1536

    provider = SyntheticProvider()
    assert await process_embedding(env.app.state.db, provider, "text-embedding-3-small")
    assert await process_capture_once(env.app.state.db)
    async with env.app.state.db.sessionmaker.begin() as db:
        assert await schedule_index(db, "text-embedding-3-small") == 1
        assert await schedule_index(db, "text-embedding-3-small") == 1
    assert await process_embedding(env.app.state.db, provider, "text-embedding-3-small")

    versions = await env.sql(
        "SELECT count(*), max(indexed_at) FROM capture_embeddings WHERE capture_id = :capture_id",
        capture_id=capture_id,
    )
    timestamps = await env.sql(
        "SELECT c.updated_at, e.indexed_at FROM captures c "
        "JOIN capture_embeddings e ON e.capture_id = c.id WHERE c.id = :capture_id",
        capture_id=capture_id,
    )
    assert versions[0][0] == 1
    assert timestamps[0][1] >= timestamps[0][0]
    async with env.app.state.db.sessionmaker.begin() as db:
        assert await schedule_index(db, "text-embedding-3-large") == 1
    assert await process_embedding(env.app.state.db, provider, "text-embedding-3-large")
    assert (
        await env.sql(
            "SELECT count(*) FROM capture_embeddings WHERE capture_id = :capture_id",
            capture_id=capture_id,
        )
    )[0][0] == 2
    jobs = await env.sql(
        "SELECT count(*) FROM jobs WHERE job_type = 'knowledge.embed' "
        "AND payload->>'capture_id' = :capture_id",
        capture_id=capture_id,
    )
    assert jobs[0][0] == 3
