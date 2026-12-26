"""Shared base configuration for domain-agnostic ingestion execution and raw storage."""

from __future__ import annotations

from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

from sw.core.config import DEFAULT_ENV_FILE, PROJECT_ROOT


class CoreIngestionSettings(BaseSettings):
    """Domain-agnostic ingestion runtime, raw artifact storage, and HTTP retry settings."""

    model_config = SettingsConfigDict(
        env_file=str(DEFAULT_ENV_FILE),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    ingestion_raw_store_dir: Path = PROJECT_ROOT / ".data" / "raw_artifacts"
    ingestion_batch_size: int = Field(default=100, ge=1, le=2000)
    ingestion_max_concurrency: int = Field(default=4, ge=1, le=32)
    ingestion_http_timeout_seconds: float = Field(default=60.0, gt=0.0)
    ingestion_max_retries: int = Field(default=5, ge=0, le=10)
