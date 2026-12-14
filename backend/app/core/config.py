from enum import StrEnum
from functools import lru_cache
from pathlib import Path

from pydantic import AnyHttpUrl, Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

SUPPORTED_EMBEDDING_MODEL = "text-embedding-3-small"


class Environment(StrEnum):
    LOCAL = "local"
    TEST = "test"
    STAGING = "staging"
    PRODUCTION = "production"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="MIVERALTA_", env_file=".env", extra="ignore", hide_input_in_errors=True
    )

    environment: Environment = Environment.LOCAL
    database_url: str = "postgresql+asyncpg://assistant:assistant@localhost:55433/assistant"
    log_level: str = "INFO"
    probe_token: SecretStr | None = None

    # HMAC key for enrollment codes, opaque tokens and CSRF tokens. Required outside local/test.
    secret_key: SecretStr | None = None
    admin_username: str | None = None
    admin_bootstrap_password: SecretStr | None = None
    family_name: str = "Miveralta"
    family_timezone: str = "Europe/Madrid"
    # Built admin Web UI (admin-web/dist); served at /admin when set.
    admin_static_dir: Path | None = None
    attachment_dir: Path = Path("data/attachments")
    attachment_max_bytes: int = Field(default=25 * 1024 * 1024, ge=1, le=100 * 1024 * 1024)
    attachment_user_budget_bytes: int = Field(default=1024**3, ge=1, le=100 * 1024**3)
    attachment_family_budget_bytes: int = Field(default=5 * 1024**3, ge=1, le=500 * 1024**3)
    raw_audio_retention_days: int = Field(default=30, ge=1, le=3650)
    privacy_export_retention_days: int = Field(default=7, ge=1, le=30)
    audit_retention_days: int = Field(default=365, ge=1, le=3650)
    local_rules_enabled: bool = False
    ai_enabled: bool = False
    openai_api_key: SecretStr | None = None
    openai_extraction_model: str | None = None
    openai_transcription_model: str | None = None
    embeddings_enabled: bool = False
    openai_embedding_model: str | None = None
    fcm_project_id: str | None = None
    fcm_access_token: SecretStr | None = None
    family_kitchen_base_url: AnyHttpUrl | None = None
    family_kitchen_token: SecretStr | None = None
    tmdb_api_key: SecretStr | None = None
    movies_base_url: AnyHttpUrl | None = None
    movies_token: SecretStr | None = None
    google_oauth_client_id: str | None = None
    google_oauth_client_secret: SecretStr | None = None
    google_oauth_redirect_uri: AnyHttpUrl | None = None

    enrollment_ttl_seconds: int = 600
    enrollment_poll_interval_seconds: int = 3
    access_token_ttl_seconds: int = 900
    refresh_token_ttl_days: int = 90
    admin_session_ttl_seconds: int = 8 * 3600
    google_oauth_state_ttl_seconds: int = 600
    google_oauth_completion_ttl_seconds: int = 300

    @field_validator(
        "probe_token",
        "secret_key",
        "admin_username",
        "admin_bootstrap_password",
        "openai_api_key",
        "openai_extraction_model",
        "openai_transcription_model",
        "openai_embedding_model",
        "fcm_project_id",
        "fcm_access_token",
        "family_kitchen_base_url",
        "family_kitchen_token",
        "tmdb_api_key",
        "movies_base_url",
        "movies_token",
        "google_oauth_client_id",
        "google_oauth_client_secret",
        "google_oauth_redirect_uri",
        mode="before",
    )
    @classmethod
    def _blank_token_is_unset(cls, value: object) -> object:
        return None if isinstance(value, str) and not value.strip() else value

    @model_validator(mode="after")
    def _validate_secrets(self) -> "Settings":
        if self.local_rules_enabled and (self.ai_enabled or self.embeddings_enabled):
            raise ValueError("Local rules cannot be combined with AI or external embeddings")
        if self.ai_enabled and not (
            self.openai_api_key and self.openai_extraction_model and self.openai_transcription_model
        ):
            raise ValueError(
                "AI requires an OpenAI key and explicit extraction and transcription models"
            )
        if self.embeddings_enabled:
            if self.openai_api_key is None:
                raise ValueError("Embeddings require an OpenAI key")
            if self.openai_embedding_model != SUPPORTED_EMBEDDING_MODEL:
                raise ValueError(
                    f"Embeddings require the supported model {SUPPORTED_EMBEDDING_MODEL}"
                )
        if (self.fcm_project_id is None) != (self.fcm_access_token is None):
            raise ValueError("FCM project ID and access token must be configured together")
        if (self.family_kitchen_base_url is None) != (self.family_kitchen_token is None):
            raise ValueError("Kitchen base URL and service token must be configured together")
        if (self.movies_base_url is None) != (self.movies_token is None):
            raise ValueError("Movies base URL and service token must be configured together")
        if len(
            [
                value
                for value in (
                    self.google_oauth_client_id,
                    self.google_oauth_client_secret,
                    self.google_oauth_redirect_uri,
                )
                if value is not None
            ]
        ) not in (0, 3):
            raise ValueError(
                "Google OAuth client ID, client secret and redirect URI must be configured together"
            )
        if self.google_oauth_client_id is not None:
            encryption_key = self.secret_key.get_secret_value() if self.secret_key else ""
            if len(encryption_key) < 32:
                raise ValueError(
                    "Google OAuth requires MIVERALTA_SECRET_KEY (32+ characters) for token "
                    "encryption"
                )
        if (
            self.environment in (Environment.STAGING, Environment.PRODUCTION)
            and self.family_kitchen_base_url is not None
            and self.family_kitchen_base_url.scheme != "https"
        ):
            raise ValueError("Kitchen integration must use HTTPS outside local/test")
        if (
            self.environment in (Environment.STAGING, Environment.PRODUCTION)
            and self.movies_base_url is not None
            and self.movies_base_url.scheme != "https"
        ):
            raise ValueError("Movies integration must use HTTPS outside local/test")
        if (
            self.environment in (Environment.STAGING, Environment.PRODUCTION)
            and self.google_oauth_redirect_uri is not None
            and self.google_oauth_redirect_uri.scheme != "https"
        ):
            raise ValueError("Google OAuth redirect URI must use HTTPS outside local/test")
        if self.environment is Environment.PRODUCTION and self.probe_token is not None:
            raise ValueError("MIVERALTA_PROBE_TOKEN must not be set in production")
        if self.environment in (Environment.STAGING, Environment.PRODUCTION):
            key = self.secret_key.get_secret_value() if self.secret_key else ""
            if len(key) < 32:
                raise ValueError("MIVERALTA_SECRET_KEY must be set (32+ characters)")
        if self.admin_bootstrap_password is not None:
            if len(self.admin_bootstrap_password.get_secret_value()) < 12:
                raise ValueError("MIVERALTA_ADMIN_BOOTSTRAP_PASSWORD must have 12+ characters")
        return self

    @property
    def signing_key(self) -> bytes:
        if self.secret_key is not None:
            return self.secret_key.get_secret_value().encode()
        return b"miveralta-local-development-key-not-for-deployment"

    @property
    def probe_enabled(self) -> bool:
        return self.environment is not Environment.PRODUCTION and self.probe_token is not None

    @property
    def google_oauth_configured(self) -> bool:
        return (
            self.google_oauth_client_id is not None
            and self.google_oauth_client_secret is not None
            and self.google_oauth_redirect_uri is not None
            and self.secret_key is not None
            and len(self.secret_key.get_secret_value()) >= 32
        )


@lru_cache
def get_settings() -> Settings:
    return Settings()
