"""Per-issuer idempotent reconciliation coordinator (advisory lock + fingerprint + aggregates)."""

from __future__ import annotations

from datetime import date
from uuid import UUID

from sw.core.ingestion.enums import QuarantineSeverity
from sw.security_master.domain.repositories.unit_of_work import SecurityMasterUnitOfWork
from sw.security_master.ingestion.metrics import IssuerReconcileOutcome
from sw.security_master.ingestion.models import NormalizedIssuer
from sw.security_master.ingestion.persistence.crosswalk_repo import CrosswalkRepository
from sw.security_master.ingestion.persistence.reconciler.filing import reconcile_filings
from sw.security_master.ingestion.persistence.reconciler.instrument import (
    reconcile_single_instrument,
    select_primary_instrument_index,
)
from sw.security_master.ingestion.persistence.reconciler.issuer import reconcile_issuer_core
from sw.security_master.ingestion.persistence.reconciler.listing import (
    reconcile_listings_for_instrument,
)


class IdempotentReconciler:
    """Reconciles a NormalizedIssuer atomically inside one SecurityMasterUnitOfWork."""

    def __init__(self, *, filing_batch_size: int = 1000) -> None:
        self._filing_batch_size = filing_batch_size

    async def reconcile_issuer(
        self,
        uow: SecurityMasterUnitOfWork,
        issuer: NormalizedIssuer,
        *,
        run_id: UUID,
        as_of_date: date,
        input_fingerprint_sha256: str,
        parser_version: str,
        force_reprocess: bool = False,
    ) -> IssuerReconcileOutcome:
        """Reconcile one issuer, its instruments, listings, identifiers, and filings."""
        outcome = IssuerReconcileOutcome(cik=issuer.cik)
        crosswalk = CrosswalkRepository(uow.connection)

        # Unconditional transaction-scoped advisory lock per CIK (eliminates check-then-lock races
        # and serializes concurrent runs touching the same issuer).
        async with uow.connection.cursor() as cur:
            await cur.execute(
                "SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))",
                (f"sec_edgar:cik:{issuer.cik}",),
            )

        # Layer 1: composite per-issuer input fingerprint short-circuit.
        if not force_reprocess:
            sync_state = await crosswalk.get_issuer_sync_state(source="sec_edgar", cik=issuer.cik)
            if (
                sync_state is not None
                and sync_state.input_fingerprint_sha256 == input_fingerprint_sha256
                and sync_state.parser_version == parser_version
                and (not issuer.filings_backfilled or sync_state.filings_backfilled)
            ):
                outcome.skipped_unchanged = True
                return outcome

        # 1. Issuer & reference.issuer_history
        issuer_id, is_new_issuer, issuer_is_active = await reconcile_issuer_core(
            uow, crosswalk, issuer, run_id=run_id, as_of_date=as_of_date, outcome=outcome
        )
        outcome.issuer_id = issuer_id

        # Anchor newly created listings/tickers/identifiers to earliest known SEC filing date when
        # bootstrapping a new issuer so historical point-in-time universe queries include them.
        if is_new_issuer and issuer.earliest_filing_date is not None:
            anchor_date = issuer.earliest_filing_date
            anchor_provenance = "inferred_sec_earliest_filing"
        else:
            anchor_date = as_of_date
            anchor_provenance = "observation_as_of_date"

        # 2. Instruments, security_identifier, listings, tickers, listing_identifier
        # Guardrail (Story 6 coexistence): never create/reopen instruments on terminal issuers.
        if issuer_is_active:
            await self._reconcile_instruments_and_listings(
                uow,
                crosswalk,
                issuer,
                issuer_id=issuer_id,
                run_id=run_id,
                as_of_date=as_of_date,
                anchor_date=anchor_date,
                anchor_provenance=anchor_provenance,
                outcome=outcome,
            )

        # 3. Filings (sorted CTE UNNEST bulk upsert)
        await reconcile_filings(
            uow,
            issuer,
            issuer_id=issuer_id,
            batch_size=self._filing_batch_size,
            outcome=outcome,
        )

        # 4. Stamp composite sync state only when no error-level anomalies blocked persistence
        has_error = any(ev.severity == QuarantineSeverity.ERROR for ev in outcome.quarantine_events)
        if not has_error:
            await crosswalk.upsert_issuer_sync_state(
                source="sec_edgar",
                cik=issuer.cik,
                input_fingerprint_sha256=input_fingerprint_sha256,
                parser_version=parser_version,
                filings_backfilled=issuer.filings_backfilled,
                last_run_id=run_id,
            )

        return outcome

    async def _reconcile_instruments_and_listings(
        self,
        uow: SecurityMasterUnitOfWork,
        crosswalk: CrosswalkRepository,
        issuer: NormalizedIssuer,
        *,
        issuer_id: UUID,
        run_id: UUID,
        as_of_date: date,
        anchor_date: date,
        anchor_provenance: str,
        outcome: IssuerReconcileOutcome,
    ) -> None:
        if not issuer.instruments:
            return

        existing_instruments = await uow.instruments.list_by_issuer(issuer_id)
        has_primary_instrument = any(i.is_primary for i in existing_instruments)
        primary_inst_idx = (
            select_primary_instrument_index(issuer.instruments)
            if not has_primary_instrument
            else None
        )

        for idx, norm_inst in enumerate(issuer.instruments):
            resolved_inst = await reconcile_single_instrument(
                uow,
                crosswalk,
                issuer,
                norm_inst,
                issuer_id=issuer_id,
                run_id=run_id,
                anchor_date=anchor_date,
                anchor_provenance=anchor_provenance,
                should_be_primary=(not has_primary_instrument and idx == primary_inst_idx),
                outcome=outcome,
            )
            if resolved_inst is None:
                continue
            if resolved_inst.is_primary:
                has_primary_instrument = True

            await reconcile_listings_for_instrument(
                uow,
                crosswalk,
                issuer,
                norm_inst,
                instrument=resolved_inst,
                run_id=run_id,
                as_of_date=as_of_date,
                anchor_date=anchor_date,
                anchor_provenance=anchor_provenance,
                outcome=outcome,
            )
