"""Configuration settings for the Security Master reference data ingestion pipeline."""

from __future__ import annotations

from functools import lru_cache

from pydantic import Field

from sw.core.ingestion.config import CoreIngestionSettings

DEFAULT_CORE_FILING_TYPES: frozenset[str] = frozenset(
    {
        "10-K",
        "10-K/A",
        "10-Q",
        "10-Q/A",
        "8-K",
        "8-K/A",
        "20-F",
        "20-F/A",
        "40-F",
        "40-F/A",
        "6-K",
        "6-K/A",
        "S-1",
        "S-1/A",
        "S-3",
        "S-3/A",
        "S-4",
        "S-4/A",
        "DEF 14A",
        "DEFA14A",
        "25",
        "25-NSE",
        "15",
        "15-12B",
        "15-12G",
        "15-15D",
        "15F-12G",
    }
)


class IngestionSettings(CoreIngestionSettings):
    """Settings controlling SEC EDGAR, OpenFIGI, raw storage, and reconciliation."""

    # SEC EDGAR
    sec_edgar_user_agent: str = "DilligenceResearch contact@example.com"
    sec_edgar_rate_limit_rps: float = Field(default=8.0, gt=0.0, le=10.0)
    sec_edgar_base_url: str = "https://data.sec.gov"
    sec_edgar_files_base_url: str = "https://www.sec.gov"

    # OpenFIGI
    openfigi_api_key: str | None = None
    openfigi_base_url: str = "https://api.openfigi.com/v3"
    # None = never expire cached mappings; 0 = always stale (force refresh); >0 = TTL in days.
    openfigi_cache_ttl_days: int | None = Field(default=30, ge=0)

    # Reference reconciliation
    ingestion_filing_batch_size: int = Field(default=1000, ge=1, le=5000)
    ingestion_parser_version: str = "v1"

    @property
    def has_openfigi_key(self) -> bool:
        return bool(self.openfigi_api_key and self.openfigi_api_key.strip())

    @property
    def openfigi_batch_size(self) -> int:
        return 100 if self.has_openfigi_key else 10

    @property
    def openfigi_rate_limit_rps(self) -> float:
        # Free key: 25 req / 6s (~4.16 rps -> cap at 3.8 rps).
        # No key: 25 req / 60s (~0.416 rps -> cap at 0.38 rps).
        return 3.8 if self.has_openfigi_key else 0.38


@lru_cache
def get_ingestion_settings() -> IngestionSettings:
    return IngestionSettings()
