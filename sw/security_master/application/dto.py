"""Immutable Pydantic v2 DTOs and metrics for Security Master application services."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from typing import TYPE_CHECKING
from uuid import UUID

from pydantic import Field, field_validator

from sw.core.audit.enums import RunStatus
from sw.core.audit.models import BaseRunMetrics
from sw.security_master.domain.enums import (
    DelistingReason,
    IssuerStatus,
    LineageDirection,
    ResolutionIdentifierType,
    SecurityType,
    UniverseGrain,
)
from sw.security_master.domain.models.base import DomainModel, NonEmptyStr, UpperCodeStr
from sw.security_master.domain.models.corporate_action import CorporateActionOutcome
from sw.security_master.domain.models.instrument import Instrument
from sw.security_master.domain.models.lineage import InstrumentLineage

if TYPE_CHECKING:
    import polars as pl


# ---------------------------------------------------------------------------
# Directory / Summary DTOs
# ---------------------------------------------------------------------------


class IssuerSummary(DomainModel):
    """Issuer directory summary combining issuer metadata, active/PIT history, and instrument count."""

    issuer_id: UUID
    status: IssuerStatus
    created_at: datetime
    updated_at: datetime
    legal_name: NonEmptyStr | None = None
    cik: NonEmptyStr | None = None
    country: UpperCodeStr | None = None
    history_valid_from: date | None = None
    history_valid_to: date | None = None
    instrument_count: int = Field(default=0, ge=0)


class IssuerSummaryPage(DomainModel):
    """Paginated issuer summary slice paired with a snapshot-consistent total count."""

    items: tuple[IssuerSummary, ...] = ()
    total: int = Field(ge=0)
    limit: int = Field(ge=1)
    offset: int = Field(ge=0)


# ---------------------------------------------------------------------------
# Resolution DTOs
# ---------------------------------------------------------------------------


class ResolvedSecurity(DomainModel):
    """Canonical point-in-time resolution output mapping external codes to internal UUIDs."""

    issuer_id: UUID
    instrument_id: UUID
    listing_id: UUID | None = None

    matched_scheme: str
    matched_value: UpperCodeStr
    valid_from: date | None = None
    valid_to: date | None = None

    # Point-in-time listing context (populated when listing_id is resolved)
    exchange: UpperCodeStr | None = None
    currency: UpperCodeStr | None = None
    ticker: UpperCodeStr | None = None
    listed_date: date | None = None
    delisted_date: date | None = None

    # Instrument & point-in-time issuer context
    security_type: SecurityType
    share_class: NonEmptyStr | None = None
    share_class_figi: UpperCodeStr | None = None
    legal_name: NonEmptyStr | None = None
    cik: NonEmptyStr | None = None
    country: UpperCodeStr | None = None


class ResolvedIssuer(DomainModel):
    """Point-in-time issuer resolution result (e.g., resolved via SEC CIK)."""

    issuer_id: UUID
    legal_name: NonEmptyStr
    cik: NonEmptyStr
    country: UpperCodeStr | None = None
    valid_from: date
    valid_to: date | None = None
    instruments: tuple[Instrument, ...] = ()


class TickerLookupKey(DomainModel):
    """Batch input key for point-in-time ticker resolution."""

    ticker: UpperCodeStr
    as_of_date: date
    exchange: UpperCodeStr | None = None


class IdentifierLookupKey(DomainModel):
    """Batch input key for point-in-time identifier resolution."""

    identifier_type: ResolutionIdentifierType
    identifier_value: UpperCodeStr
    as_of_date: date
    exchange: UpperCodeStr | None = None

    @field_validator("identifier_type", mode="before")
    @classmethod
    def _coerce_identifier_type(cls, value: object) -> object:
        if isinstance(value, str):
            return value.strip().upper()
        return value


# ---------------------------------------------------------------------------
# Lineage DTOs
# ---------------------------------------------------------------------------


class LineageGraph(DomainModel):
    """Deduplicated corporate-action lineage subgraph reachable from a root instrument."""

    root_instrument_id: UUID
    direction: LineageDirection
    as_of_date: date | None = None
    from_date: date | None = None
    nodes: dict[UUID, Instrument] = Field(default_factory=dict)
    edges: tuple[InstrumentLineage, ...] = ()
    truncated: bool = False
    cycle_detected: bool = False


class LineagePath(DomainModel):
    """Ordered sequence of corporate-action edges from a root to a terminal or leaf node."""

    root_instrument_id: UUID
    direction: LineageDirection
    edges: tuple[InstrumentLineage, ...]
    terminal_instrument_id: UUID | None = None
    cumulative_ratio: Decimal | None = None
    is_liquidated: bool = False


class EffectiveInstrumentOutcome(DomainModel):
    """Economic holding outcome of tracing an instrument forward to an as_of_date."""

    instrument_id: UUID | None = None
    cumulative_ratio: Decimal | None = None
    is_liquidated: bool = False
    terminal_event: InstrumentLineage | None = None
    path: tuple[InstrumentLineage, ...] = ()


# ---------------------------------------------------------------------------
# Universe DTOs
# ---------------------------------------------------------------------------


class UniverseFilter(DomainModel):
    """Filter specification for survivorship-bias-free point-in-time universe queries."""

    exchanges: tuple[UpperCodeStr, ...] | None = None
    security_types: tuple[SecurityType, ...] | None = None
    currencies: tuple[UpperCodeStr, ...] | None = None
    countries: tuple[UpperCodeStr, ...] | None = None
    grain: UniverseGrain = UniverseGrain.LISTING
    require_active_ticker: bool = False
    preferred_exchanges: tuple[UpperCodeStr, ...] | None = None


class UniverseMember(DomainModel):
    """Single point-in-time universe constituent (strictly free of future delisting data)."""

    listing_id: UUID
    instrument_id: UUID
    issuer_id: UUID
    exchange: UpperCodeStr
    currency: UpperCodeStr
    ticker: UpperCodeStr | None = None
    security_type: SecurityType
    share_class: NonEmptyStr | None = None
    share_class_figi: UpperCodeStr | None = None
    legal_name: NonEmptyStr | None = None
    cik: NonEmptyStr | None = None
    country: UpperCodeStr | None = None
    listed_date: date


class UniverseSnapshot(DomainModel):
    """Point-in-time active universe snapshot as of a specific historical date."""

    as_of_date: date
    filters: UniverseFilter
    members: tuple[UniverseMember, ...] = ()

    @property
    def count(self) -> int:
        return len(self.members)

    def to_polars(self) -> pl.DataFrame:
        """Convert universe snapshot members into a typed Polars DataFrame."""
        import polars as pl

        schema: dict[str, pl.DataType] = {
            "listing_id": pl.Utf8,
            "instrument_id": pl.Utf8,
            "issuer_id": pl.Utf8,
            "exchange": pl.Utf8,
            "currency": pl.Utf8,
            "ticker": pl.Utf8,
            "security_type": pl.Utf8,
            "share_class": pl.Utf8,
            "share_class_figi": pl.Utf8,
            "legal_name": pl.Utf8,
            "cik": pl.Utf8,
            "country": pl.Utf8,
            "listed_date": pl.Date,
        }
        rows = [
            {
                "listing_id": str(m.listing_id),
                "instrument_id": str(m.instrument_id),
                "issuer_id": str(m.issuer_id),
                "exchange": str(m.exchange),
                "currency": str(m.currency),
                "ticker": str(m.ticker) if m.ticker is not None else None,
                "security_type": str(m.security_type),
                "share_class": m.share_class,
                "share_class_figi": (
                    str(m.share_class_figi) if m.share_class_figi is not None else None
                ),
                "legal_name": m.legal_name,
                "cik": m.cik,
                "country": str(m.country) if m.country is not None else None,
                "listed_date": m.listed_date,
            }
            for m in self.members
        ]
        return pl.DataFrame(rows, schema=schema)


class UniverseRangeMember(DomainModel):
    """Constituent active on at least one day during [start_date, end_date]."""

    listing_id: UUID
    instrument_id: UUID
    issuer_id: UUID
    exchange: UpperCodeStr
    currency: UpperCodeStr
    ticker: UpperCodeStr | None = None
    security_type: SecurityType
    share_class: NonEmptyStr | None = None
    share_class_figi: UpperCodeStr | None = None
    legal_name: NonEmptyStr | None = None
    cik: NonEmptyStr | None = None
    country: UpperCodeStr | None = None
    listed_date: date
    delisted_date: date | None = None
    delisting_reason: DelistingReason | None = None


class UniverseExit(DomainModel):
    """Constituent present on from_date that exited the universe by to_date."""

    member: UniverseMember
    delisted_date: date | None = None
    delisting_reason: DelistingReason | None = None


class UniverseDiff(DomainModel):
    """Universe membership changes between two point-in-time dates."""

    from_date: date
    to_date: date
    filters: UniverseFilter
    added: tuple[UniverseMember, ...] = ()
    removed: tuple[UniverseExit, ...] = ()
    retained_count: int = 0


class UniverseTimelineBucket(DomainModel):
    """Single sampled date bucket with survivorship-bias-free active count."""

    bucket_date: date
    active_count: int = Field(ge=0)


class UniverseTimeline(DomainModel):
    """Bucketed historical listing/instrument density across a point-in-time horizon."""

    start_date: date
    end_date: date
    earliest_listed_date: date | None = None
    max_active_count: int = Field(default=0, ge=0)
    grain: UniverseGrain = UniverseGrain.LISTING
    buckets: tuple[UniverseTimelineBucket, ...] = ()


# ---------------------------------------------------------------------------
# Corporate Actions Replay DTOs
# ---------------------------------------------------------------------------


@dataclass
class CorporateActionRunMetrics(BaseRunMetrics):
    """Mutable counters aggregated across a corporate action replay/apply run."""

    events_seen: int = 0
    events_applied: int = 0
    events_skipped_noop: int = 0
    events_quarantined: int = 0
    events_failed: int = 0
    events_causal_blocked: int = 0
    lineage_edges_created: int = 0
    swap_groups_applied: int = 0


class CorporateActionReplaySummary(DomainModel):
    """Structured summary returned by replay_batch / apply_file / REST replay."""

    run_id: UUID | None = None
    status: RunStatus
    dry_run: bool
    atomic_batch: bool
    metrics: dict[str, int]
    outcomes: tuple[CorporateActionOutcome, ...]
