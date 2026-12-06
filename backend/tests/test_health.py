from httpx import AsyncClient

from tests.conftest import make_settings, open_client


async def test_live(client: AsyncClient) -> None:
    response = await client.get("/health/live")
    assert response.json() == {"status": "ok"}


async def test_ready_when_database_reachable(client: AsyncClient) -> None:
    response = await client.get("/health/ready")
    assert response.status_code == 200


async def test_not_ready_when_database_unreachable() -> None:
    settings = make_settings(
        database_url="postgresql+asyncpg://assistant:assistant@127.0.0.1:1/none"
    )
    async for client in open_client(settings):
        response = await client.get("/health/ready")
    assert response.status_code == 503
    assert response.json()["error"]["code"] == "unavailable"
