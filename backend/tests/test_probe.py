from uuid import uuid4

import pytest
from httpx import AsyncClient
from pydantic import ValidationError

from app.core.config import Environment, Settings
from tests.conftest import PROBE_TOKEN, count_rows, make_settings, open_client

AUTH = {"Authorization": f"Bearer {PROBE_TOKEN}"}


async def test_repeated_probe_returns_same_receipt_and_single_row(client: AsyncClient) -> None:
    probe_id = str(uuid4())

    first = await client.post("/api/v1/probe", json={"probe_id": probe_id}, headers=AUTH)
    second = await client.post("/api/v1/probe", json={"probe_id": probe_id}, headers=AUTH)

    assert first.status_code == 200
    assert first.json()["probe_id"] == probe_id
    assert second.json() == first.json()
    assert await count_rows(probe_id) == 1


async def test_receipt_survives_api_restart() -> None:
    probe_id = str(uuid4())
    async for client in open_client(make_settings()):
        before = await client.post("/api/v1/probe", json={"probe_id": probe_id}, headers=AUTH)
    async for client in open_client(make_settings()):
        after = await client.post("/api/v1/probe", json={"probe_id": probe_id}, headers=AUTH)

    assert after.json() == before.json()


@pytest.mark.parametrize(
    "headers",
    [{}, {"Authorization": "Bearer wrong"}, {"Authorization": f"Basic {PROBE_TOKEN}"}],
)
async def test_unauthorized_probe_is_rejected_with_error_envelope(
    client: AsyncClient, headers: dict[str, str]
) -> None:
    probe_id = str(uuid4())

    response = await client.post("/api/v1/probe", json={"probe_id": probe_id}, headers=headers)

    assert response.status_code == 401
    assert response.json()["error"]["code"] == "unauthorized"
    assert response.json()["error"]["request_id"] == response.headers["X-Request-ID"]
    assert await count_rows(probe_id) == 0


async def test_invalid_probe_id_returns_validation_envelope(client: AsyncClient) -> None:
    response = await client.post("/api/v1/probe", json={"probe_id": "nope"}, headers=AUTH)

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "validation_error"


@pytest.mark.parametrize("token", [None, "", "  "])
async def test_probe_route_absent_without_token(token: str | None) -> None:
    async for client in open_client(make_settings(probe_token=token)):
        response = await client.post("/api/v1/probe", json={"probe_id": str(uuid4())})
    assert response.status_code == 404


def test_production_rejects_probe_token() -> None:
    with pytest.raises(ValidationError):
        Settings(_env_file=None, environment=Environment.PRODUCTION, probe_token="x")


def test_production_accepts_blank_probe_token() -> None:
    settings = Settings(
        _env_file=None,
        environment=Environment.PRODUCTION,
        probe_token="",
        secret_key="x" * 32,
    )
    assert not settings.probe_enabled


@pytest.mark.parametrize("secret", [None, "", "short"])
def test_staging_requires_strong_secret_key(secret: str | None) -> None:
    with pytest.raises(ValidationError):
        Settings(_env_file=None, environment=Environment.STAGING, secret_key=secret)
