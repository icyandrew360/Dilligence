"""Application configuration loaded from environment variables and env/.env."""

from functools import lru_cache
import json
from pathlib import Path
from typing import Annotated
from urllib.parse import quote_plus

from pydantic import field_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

PROJECT_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_ENV_FILE = PROJECT_ROOT / "env" / ".env"

_DEV_DEFAULT_CORS_ORIGINS: tuple[str, ...] = (
    "http://localhost:5173",
    "http://127.0.0.1:5173",
)


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=str(DEFAULT_ENV_FILE),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # Application
    app_env: str = "development"
    api_host: str = "0.0.0.0"
    api_port: int = 8000
    db_connect_fail_fast: bool | None = None
    cors_allow_origins: Annotated[list[str] | None, NoDecode] = None
    cors_allow_credentials: bool = False

    # PostgreSQL
    postgres_host: str = "localhost"
    postgres_port: int = 5432
    postgres_db: str = "dilligence"
    postgres_user: str = "dilligence_user"
    postgres_password: str = ""
    postgres_pool_min_size: int = 1
    postgres_pool_max_size: int = 10
    postgres_statement_timeout_ms: int = 30_000

    # ClickHouse
    clickhouse_host: str = "localhost"
    clickhouse_port: int = 8123
    clickhouse_db: str = "dilligence_ts"
    clickhouse_user: str = "dilligence_user"
    clickhouse_password: str = ""

    @field_validator("cors_allow_origins", mode="before")
    @classmethod
    def _parse_cors_allow_origins(cls, value: object) -> object:
        if value is None:
            return None
        if isinstance(value, str):
            stripped = value.strip()
            if not stripped:
                return []
            if stripped.startswith("["):
                parsed = json.loads(stripped)
                if not isinstance(parsed, list):
                    raise ValueError("cors_allow_origins JSON value must be a list of strings")
                return [str(item).strip() for item in parsed if str(item).strip()]
            return [item.strip() for item in stripped.split(",") if item.strip()]
        if isinstance(value, (list, tuple)):
            return [str(item).strip() for item in value if str(item).strip()]
        return value

    @property
    def effective_cors_origins(self) -> list[str]:
        if self.cors_allow_origins is not None:
            return list(self.cors_allow_origins)
        if self.app_env.strip().lower() == "development":
            return list(_DEV_DEFAULT_CORS_ORIGINS)
        return []

    @property
    def should_fail_fast_on_connect(self) -> bool:
        if self.db_connect_fail_fast is not None:
            return self.db_connect_fail_fast
        return self.app_env.strip().lower() == "production"

    @property
    def postgres_dsn(self) -> str:
        user = quote_plus(self.postgres_user)
        password = quote_plus(self.postgres_password)
        return (
            f"postgresql://{user}:{password}"
            f"@{self.postgres_host}:{self.postgres_port}/{self.postgres_db}"
        )


@lru_cache
def get_settings() -> Settings:
    return Settings()
