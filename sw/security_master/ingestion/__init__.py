"""Idempotent reference data & corporate actions ingestion for the Security Master."""

from sw.security_master.ingestion.config import IngestionSettings, get_ingestion_settings

__all__ = ["IngestionSettings", "get_ingestion_settings"]
