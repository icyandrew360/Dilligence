"""Staging DTOs for Security Master reference data normalization and reconciliation."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime

from sw.core.ingestion.models import IngestionModel
from sw.security_master.domain.enums import SecurityType


class SecTickerEntry(IngestionModel):
    """Single row normalized from SEC company_tickers_exchange.json."""

    cik: str
    name: str
    ticker: str
    exchange: str | None = None


class FormerNameSegment(IngestionModel):
    """Normalized half-open [valid_from, valid_to) historical legal-name interval."""

    legal_name: str
    valid_from: date
    valid_to: date


class NormalizedFiling(IngestionModel):
    """Parsed SEC filing ready for bulk_upsert_filings."""

    accession_number: str
    filing_type: str
    period_end_date: date | None = None
    filing_date: date
    accepted_at: datetime
    source_url: str | None = None
    synthesized_accepted_at: bool = False


class NormalizedListing(IngestionModel):
    """Normalized venue listing with operating MIC, currency, ticker, and optional venue FIGI."""

    ticker: str
    exchange: str
    currency: str
    figi_exchange: str | None = None
    sec_exchange_raw: str | None = None


class NormalizedInstrument(IngestionModel):
    """Normalized instrument grouping one or more venue listings."""

    security_type: SecurityType
    share_class: str | None = None
    share_class_figi: str | None = None
    figi_composite: str | None = None
    listings: tuple[NormalizedListing, ...] = ()
    sec_fallback_key: str | None = None
    from_openfigi: bool = False


class NormalizedIssuer(IngestionModel):
    """Complete normalized payload for a single SEC CIK issuer ready for reconciliation."""

    cik: str
    legal_name: str
    country: str | None = None
    former_names: tuple[FormerNameSegment, ...] = ()
    earliest_filing_date: date | None = None
    instruments: tuple[NormalizedInstrument, ...] = ()
    filings: tuple[NormalizedFiling, ...] = ()
    filings_synthesized_accepted_at: int = 0
    filings_backfilled: bool = False


@dataclass(frozen=True)
class IssuerRawBundle:
    """Self-contained raw payloads for a single SEC CIK (used by live, ZIP, and replay paths)."""

    cik: str
    submissions_bytes: bytes
    submissions_sha256: str
    paginated_pages: tuple[tuple[str, bytes, str], ...] = ()
    ticker_entries: tuple[SecTickerEntry, ...] = ()
    filings_backfilled: bool = False
