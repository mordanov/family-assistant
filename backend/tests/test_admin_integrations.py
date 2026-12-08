from sqlalchemy import select

from app.core.config import Settings
from app.domains.google.models import GoogleConnectionRow
from app.domains.identity.models import User
from tests.test_identity import ADMIN_USER, API, Env, identity_settings
from tests.test_identity import env as env  # noqa: F401


def _configured_settings() -> Settings:
    return identity_settings(
        google_oauth_client_id="client-id",
        google_oauth_client_secret="client-secret",
        google_oauth_redirect_uri="https://assistant.example.test/google/callback",
        tmdb_api_key="tmdb-key",
        movies_base_url="https://movies.example.test",
        movies_token="movies-token",
        family_kitchen_base_url="https://kitchen.example.test",
        family_kitchen_token="kitchen-token",
    )


async def test_admin_integration_status_reflects_provider_configuration(env: Env) -> None:
    env.app.state.settings = _configured_settings()

    response = await env.admin.get(f"{API}/admin/integrations")

    assert response.status_code == 200
    statuses = {item["provider"]: item for item in response.json()}
    assert {provider: item["status"] for provider, item in statuses.items()} == {
        "google": "disconnected",
        "movies": "connected",
        "kitchen": "connected",
    }
    assert {item["scope"] for item in statuses.values()} == {"family"}


async def test_admin_google_integration_status_reflects_family_connection(env: Env) -> None:
    env.app.state.settings = _configured_settings()
    async with env.app.state.db.sessionmaker() as session:
        admin = (
            await session.execute(select(User).where(User.username == ADMIN_USER))
        ).scalar_one()
        session.add(
            GoogleConnectionRow(
                family_id=admin.family_id,
                owner_id=admin.id,
                provider_subject="google-subject",
                email="member@example.test",
                refresh_token_encrypted=None,
                granted_scopes="calendar.readonly",
                status="connected",
            )
        )
        await session.commit()

    response = await env.admin.get(f"{API}/admin/integrations")

    assert response.status_code == 200
    statuses = {item["provider"]: item["status"] for item in response.json()}
    assert statuses["google"] == "connected"
