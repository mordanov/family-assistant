import os
from collections.abc import AsyncIterator
from uuid import UUID

import pytest
from alembic import command
from alembic.config import Config
from httpx import ASGITransport, AsyncClient
from sqlalchemy import text

from app.core.config import Environment, Settings
from app.main import create_app

TEST_DATABASE_URL = os.environ.get(
    "MIVERALTA_TEST_DATABASE_URL",
    "postgresql+asyncpg://assistant:assistant@localhost:55433/assistant_test",
)
PROBE_TOKEN = "test-probe-token"


@pytest.fixture(scope="session", autouse=True)
def migrated_database() -> None:
    config = Config(os.path.join(os.path.dirname(__file__), "..", "alembic.ini"))
    config.attributes["database_url"] = TEST_DATABASE_URL
    command.downgrade(config, "base")
    command.upgrade(config, "head")


def make_settings(**overrides: object) -> Settings:
    values: dict[str, object] = {
        "environment": Environment.TEST,
        "database_url": TEST_DATABASE_URL,
        "probe_token": PROBE_TOKEN,
    }
    values.update(overrides)
    return Settings(_env_file=None, **values)  # type: ignore[arg-type]


async def open_client(settings: Settings) -> AsyncIterator[AsyncClient]:
    app = create_app(settings)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        yield client
    await app.state.db.dispose()


@pytest.fixture
async def client() -> AsyncIterator[AsyncClient]:
    async for c in open_client(make_settings()):
        yield c


async def count_rows(probe_id: str) -> int:
    app = create_app(make_settings())
    async with app.state.db.engine.connect() as conn:
        result = (
            await conn.execute(
                text("SELECT count(*) FROM probe_receipts WHERE probe_id = :id"),
                {"id": UUID(probe_id)},
            )
        ).scalar_one()
    await app.state.db.dispose()
    return int(result)
