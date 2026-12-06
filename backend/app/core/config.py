from enum import StrEnum
from functools import lru_cache

from pydantic import SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Environment(StrEnum):
    LOCAL = "local"
    TEST = "test"
    STAGING = "staging"
    PRODUCTION = "production"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="MIVERALTA_", env_file=".env", extra="ignore")

    environment: Environment = Environment.LOCAL
    database_url: str = "postgresql+asyncpg://assistant:assistant@localhost:55433/assistant"
    log_level: str = "INFO"
    probe_token: SecretStr | None = None

    @field_validator("probe_token", mode="before")
    @classmethod
    def _blank_token_is_unset(cls, value: object) -> object:
        return None if isinstance(value, str) and not value.strip() else value

    @model_validator(mode="after")
    def _probe_never_in_production(self) -> "Settings":
        if self.environment is Environment.PRODUCTION and self.probe_token is not None:
            raise ValueError("MIVERALTA_PROBE_TOKEN must not be set in production")
        return self

    @property
    def probe_enabled(self) -> bool:
        return self.environment is not Environment.PRODUCTION and self.probe_token is not None


@lru_cache
def get_settings() -> Settings:
    return Settings()
