import json

from app.core.config import Environment, Settings
from app.main import create_app


def render_openapi() -> str:
    """The published contract: production routes only, deterministic formatting."""
    settings = Settings(
        _env_file=None,
        environment=Environment.PRODUCTION,
        secret_key="openapi-export-placeholder-not-a-secret",  # noqa: S106
    )
    return json.dumps(create_app(settings).openapi(), indent=2, sort_keys=True) + "\n"
