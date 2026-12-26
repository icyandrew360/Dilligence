"""Application configuration loaded from environment variables and env/.env."""

from functools import lru_cache
from pathlib import Path
from urllib.parse import quote_plus

from pydantic_settings import BaseSettings, SettingsConfigDict

PROJECT_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_ENV_FILE = PROJECT_ROOT / "env" / ".env"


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
