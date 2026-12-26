"""Mutable pipeline run metrics and per-issuer reconciliation outcome aggregation."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from uuid import UUID

from sw.core.ingestion.enums import QuarantineSeverity
from sw.core.ingestion.models import QuarantineEvent


@dataclass
class IssuerReconcileOutcome:
    """Per-issuer reconciliation result + buffered quarantine events for independent persistence."""

    cik: str
    issuer_id: UUID | None = None
    skipped_unchanged: bool = False
    issuer_created: bool = False
    issuer_updated: bool = False
    issuer_history_backfilled: int = 0
    issuer_history_transitioned: int = 0
    instruments_created: int = 0
    instruments_adopted: int = 0
    listings_created: int = 0
    tickers_transitioned: int = 0
    identifiers_added: int = 0
    filings_inserted: int = 0
    filings_updated: int = 0
    filings_noop: int = 0
    filings_immutable_mismatches: int = 0
    quarantine_events: list[QuarantineEvent] = field(default_factory=list)


@dataclass
class RunMetrics:
    """Mutable counters aggregated over a pipeline execution and serialized into ingestion_run."""

    issuers_seen: int = 0
    issuers_skipped_unchanged: int = 0
    issuers_created: int = 0
    issuers_updated: int = 0
    issuers_failed: int = 0
    issuer_history_backfilled: int = 0
    issuer_history_transitioned: int = 0
    instruments_created: int = 0
    instruments_adopted: int = 0
    listings_created: int = 0
    tickers_transitioned: int = 0
    identifiers_added: int = 0
    filings_inserted: int = 0
    filings_updated: int = 0
    filings_noop: int = 0
    filings_synthesized_accepted_at: int = 0
    filings_immutable_mismatches: int = 0
    quarantine_errors: int = 0
    quarantine_warnings: int = 0
    quarantine_infos: int = 0
    openfigi_cache_hits: int = 0
    openfigi_api_requests: int = 0
    snapshot_absence_candidates: int = 0

    def record_quarantine(self, severity: QuarantineSeverity) -> None:
        if severity == QuarantineSeverity.ERROR:
            self.quarantine_errors += 1
        elif severity == QuarantineSeverity.WARNING:
            self.quarantine_warnings += 1
        else:
            self.quarantine_infos += 1

    def apply_outcome(
        self,
        outcome: IssuerReconcileOutcome,
        *,
        synthesized_accepted_at: int = 0,
    ) -> None:
        """Merge a completed IssuerReconcileOutcome into aggregate run counters."""
        self.issuers_seen += 1
        if outcome.skipped_unchanged:
            self.issuers_skipped_unchanged += 1
            return
        if outcome.issuer_created:
            self.issuers_created += 1
        if outcome.issuer_updated:
            self.issuers_updated += 1
        self.issuer_history_backfilled += outcome.issuer_history_backfilled
        self.issuer_history_transitioned += outcome.issuer_history_transitioned
        self.instruments_created += outcome.instruments_created
        self.instruments_adopted += outcome.instruments_adopted
        self.listings_created += outcome.listings_created
        self.tickers_transitioned += outcome.tickers_transitioned
        self.identifiers_added += outcome.identifiers_added
        self.filings_inserted += outcome.filings_inserted
        self.filings_updated += outcome.filings_updated
        self.filings_noop += outcome.filings_noop
        self.filings_synthesized_accepted_at += synthesized_accepted_at
        self.filings_immutable_mismatches += outcome.filings_immutable_mismatches

    def to_dict(self) -> dict[str, int]:
        return asdict(self)
