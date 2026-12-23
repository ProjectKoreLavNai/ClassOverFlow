import re
from pathlib import Path
from typing import Literal

from pydantic import Field, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy.engine import make_url
from dotenv import dotenv_values


_PROJECT_ENV_FILE = Path(__file__).resolve().parents[1] / ".env"
_PLACEHOLDER_JWT_KEYS = {
    "replace-with-a-random-secret-of-at-least-32-bytes",
    "dev-secret-key-change-before-production-32-bytes",
}


class Settings(BaseSettings):
    app_name: str = "ClassOverFlow"
    environment: str = "development"
    storage_backend: Literal["memory", "database"] = "database"
    jwt_secret_key: str = Field(min_length=32)
    jwt_algorithm: Literal["HS256", "HS384", "HS512"] = "HS256"
    access_token_expire_minutes: int = 30
    database_url: str = "postgresql://user:password@localhost:5432/classoverflow"
    db_echo: bool = False
    db_pool_min_size: int = 5
    db_pool_max_size: int = 20
    allow_bypassrls_database: bool = False
    supabase_url: str | None = None
    supabase_service_role_key: str | None = None
    b2_endpoint: str | None = None
    b2_region: str | None = None
    b2_bucket_name: str | None = None
    b2_access_key_id: str | None = None
    b2_secret_access_key: str | None = None
    supabase_storage_threshold_percent: int = Field(default=80, ge=1, le=100)
    brevo_api_key: str | None = None
    brevo_sender_email: str | None = None
    submission_max_file_size_bytes: int = 50 * 1024 * 1024
    assignment_max_upload_files: int = 10
    assignment_max_total_file_size_bytes: int = 200 * 1024 * 1024
    streaming_encryption_key: str | None = None
    streaming_retry_delay_seconds: int = 3
    streaming_max_retries: int = 3
    streaming_circuit_failure_threshold: int = 3
    streaming_circuit_cooldown_seconds: int = 30
    discord_bot_token: str | None = None
    telegram_bot_token: str | None = None
    telegram_bot_username: str | None = None
    telegram_link_ttl_seconds: int = 600
    whatsapp_access_token: str | None = None
    whatsapp_phone_number_id: str | None = None
    whatsapp_app_secret: str | None = None
    whatsapp_verify_token: str | None = None
    whatsapp_template_name: str = "hello_world"
    whatsapp_template_language: str = "en_US"
    # Sends the full text without a template. WhatsApp only delivers it to people who messaged
    # the business number in the last 24 hours, so this is for demos, not a whole class.
    whatsapp_free_text: bool = False
    whatsapp_api_version: str = "v23.0"
    ai_api_key: str | None = None
    ai_base_url: str = "https://api.openai.com/v1/chat/completions"
    ai_model: str = "gpt-4o-mini"
    ai_timeout_seconds: int = Field(default=120, ge=1, le=120)
    # Comma-separated frontend origins allowed to call the API.
    # Set CORS_ALLOWED_ORIGINS in the environment for production deployments.
    cors_allowed_origins: str = "http://localhost:5173,http://127.0.0.1:5173"

    @field_validator("jwt_secret_key")
    @classmethod
    def reject_placeholder_jwt_key(cls, value: str) -> str:
        normalized = value.strip().casefold()
        if normalized in _PLACEHOLDER_JWT_KEYS:
            file_key = dotenv_values(_PROJECT_ENV_FILE).get("JWT_SECRET_KEY")
            if isinstance(file_key, str) and file_key.strip().casefold() not in _PLACEHOLDER_JWT_KEYS:
                value = file_key
                normalized = value.strip().casefold()
        if (
            len(value) < 32
            or re.search(r"(replace|change.?me|dummy|example|placeholder)", normalized)
            or normalized in _PLACEHOLDER_JWT_KEYS
        ):
            raise ValueError(
                "JWT_SECRET_KEY must be a unique random secret of at least 32 characters; "
                "replace the placeholder in the project .env or process environment"
            )
        return value

    @field_validator("database_url")
    @classmethod
    def use_async_postgres_driver(cls, value: str) -> str:
        url = make_url(value)
        if url.drivername in {"postgres", "postgresql"}:
            url = url.set(drivername="postgresql+asyncpg")
        elif url.drivername != "postgresql+asyncpg":
            raise ValueError("DATABASE_URL must use PostgreSQL")
        query = dict(url.query)
        if "sslmode" in query:
            if "ssl" in query:
                raise ValueError("DATABASE_URL cannot specify both ssl and sslmode")
            query["ssl"] = query.pop("sslmode")
            url = url.set(query=query)
        return url.render_as_string(hide_password=False)

    @model_validator(mode="after")
    def validate_database_pool(self) -> "Settings":
        if self.db_pool_min_size < 1:
            raise ValueError("DB_POOL_MIN_SIZE must be at least 1")
        if self.db_pool_max_size < self.db_pool_min_size:
            raise ValueError("DB_POOL_MAX_SIZE must be greater than or equal to DB_POOL_MIN_SIZE")
        return self

    @property
    def whatsapp_configured(self) -> bool:
        """Sending needs the token and number; linking needs the webhook secrets."""
        return all(
            (value or "").strip()
            for value in (
                self.whatsapp_access_token,
                self.whatsapp_phone_number_id,
                self.whatsapp_app_secret,
                self.whatsapp_verify_token,
            )
        )

    model_config = SettingsConfigDict(
        env_file=_PROJECT_ENV_FILE,
        env_file_encoding="utf-8",
        case_sensitive=False,
    )


settings = Settings()
