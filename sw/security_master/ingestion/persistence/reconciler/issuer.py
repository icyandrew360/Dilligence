"""Reconciliation for reference.issuer and reference.issuer_history (SCD2 + formerNames backfill)."""

from __future__ import annotations

from datetime import date
from uuid import UUID

from sw.core.ingestion.enums import QuarantineSeverity, QuarantineStage
from sw.core.ingestion.models import QuarantineEvent
from sw.security_master.domain.enums import IssuerStatus
from sw.security_master.domain.exceptions import TemporalOverlapError
from sw.security_master.domain.models import (
    IssuerHistoryCreate,
    IssuerHistoryInput,
    IssuerHistoryTransition,
)
from sw.security_master.domain.repositories.unit_of_work import SecurityMasterUnitOfWork
from sw.security_master.ingestion.metrics import IssuerReconcileOutcome
from sw.security_master.ingestion.models import NormalizedIssuer
from sw.security_master.ingestion.persistence.crosswalk_repo import CrosswalkRepository


async def reconcile_issuer_core(
    uow: SecurityMasterUnitOfWork,
    crosswalk: CrosswalkRepository,
    issuer: NormalizedIssuer,
    *,
    run_id: UUID,
    as_of_date: date,
    outcome: IssuerReconcileOutcome,
) -> tuple[UUID, bool, bool]:
    """Reconcile an issuer's canonical identity, formerNames backfill, and active SCD2 history.

    Returns ``(issuer_id, is_new_issuer, is_active)``.
    """
    mapped = await crosswalk.get_entity_map(
        source="sec_edgar",
        entity_type="issuer",
        external_key=issuer.cik,
    )
    issuer_id: UUID | None = mapped.internal_id if mapped is not None else None
    is_new_issuer = False

    if issuer_id is None:
        # Adopt pre-existing manually seeded issuer (matches both padded and unpadded CIK).
        existing_rows = await uow.issuers.find_by_cik(issuer.cik)
        if existing_rows:
            issuer_id = existing_rows[0].issuer_id

    if issuer_id is None:
        is_new_issuer = True
        if issuer.former_names:
            created_issuer = await uow.issuers.create_issuer()
            issuer_id = created_issuer.issuer_id
            for seg in issuer.former_names:
                await uow.issuers.add_issuer_history(
                    IssuerHistoryCreate(
                        issuer_id=issuer_id,
                        legal_name=seg.legal_name,
                        cik=issuer.cik,
                        country=issuer.country,
                        valid_from=seg.valid_from,
                        valid_to=seg.valid_to,
                    )
                )
                outcome.issuer_history_backfilled += 1
            current_valid_from = issuer.former_names[-1].valid_to
            await uow.issuers.add_issuer_history(
                IssuerHistoryCreate(
                    issuer_id=issuer_id,
                    legal_name=issuer.legal_name,
                    cik=issuer.cik,
                    country=issuer.country,
                    valid_from=current_valid_from,
                    valid_to=None,
                )
            )
        else:
            initial_valid_from = issuer.earliest_filing_date or as_of_date
            created_issuer, _ = await uow.issuers.create_issuer_with_history(
                IssuerHistoryInput(
                    legal_name=issuer.legal_name,
                    cik=issuer.cik,
                    country=issuer.country,
                    valid_from=initial_valid_from,
                    valid_to=None,
                )
            )
            issuer_id = created_issuer.issuer_id

        outcome.issuer_created = True
        provenance = (
            "inferred_sec_earliest_filing"
            if issuer.earliest_filing_date is not None
            else "observation_as_of_date"
        )
        await crosswalk.upsert_entity_map(
            source="sec_edgar",
            entity_type="issuer",
            external_key=issuer.cik,
            internal_id=issuer_id,
            run_id=run_id,
            metadata_json={"date_anchor_provenance": provenance},
        )
        return issuer_id, is_new_issuer, True

    # Existing issuer: ensure crosswalk exists without mutating provenance unnecessarily.
    await crosswalk.upsert_entity_map(
        source="sec_edgar",
        entity_type="issuer",
        external_key=issuer.cik,
        internal_id=issuer_id,
        run_id=run_id,
    )

    # Guardrail (Story 6 coexistence): never mutate or reopen issuer_history on terminal issuers;
    # trailing SEC filings still ingest cleanly downstream.
    existing_issuer = await uow.issuers.get_issuer(issuer_id)
    if existing_issuer is not None and existing_issuer.status != IssuerStatus.ACTIVE:
        outcome.quarantine_events.append(
            QuarantineEvent(
                source="sec_edgar",
                entity_key=issuer.cik,
                stage=QuarantineStage.MONITOR,
                severity=QuarantineSeverity.INFO,
                failure_code="TERMINAL_ISSUER_SYNC_SKIPPED",
                detail=(
                    f"Issuer {issuer_id} (CIK {issuer.cik}) has terminal status "
                    f"'{existing_issuer.status}'; preserving issuer_history without reopening"
                ),
                payload_json={
                    "issuer_id": str(issuer_id),
                    "cik": issuer.cik,
                    "status": str(existing_issuer.status),
                },
            )
        )
        return issuer_id, False, False
    existing_history = await uow.issuers.list_issuer_history(issuer_id)
    earliest_persisted = min((h.valid_from for h in existing_history), default=None)
    if issuer.former_names and earliest_persisted is not None:
        for seg in issuer.former_names:
            if seg.valid_to <= earliest_persisted:
                try:
                    async with uow.savepoint():
                        await uow.issuers.add_issuer_history(
                            IssuerHistoryCreate(
                                issuer_id=issuer_id,
                                legal_name=seg.legal_name,
                                cik=issuer.cik,
                                country=issuer.country,
                                valid_from=seg.valid_from,
                                valid_to=seg.valid_to,
                            )
                        )
                    outcome.issuer_history_backfilled += 1
                except TemporalOverlapError:
                    # Existing closed history overlaps; never overwrite closed rows.
                    pass

    # Incremental active-row sync with null-preservation for country.
    active = await uow.issuers.get_active_issuer_history(issuer_id)
    effective_country = (
        issuer.country
        if issuer.country is not None
        else (active.country if active is not None else None)
    )

    if active is not None:
        if (
            active.legal_name == issuer.legal_name
            and active.cik == issuer.cik
            and active.country == effective_country
        ):
            return issuer_id, False, True

        if as_of_date <= active.valid_from:
            outcome.quarantine_events.append(
                QuarantineEvent(
                    source="sec_edgar",
                    entity_key=issuer.cik,
                    stage=QuarantineStage.PERSIST,
                    severity=QuarantineSeverity.WARNING,
                    failure_code="SAME_DAY_TRANSITION_CONFLICT",
                    detail=(
                        f"Cannot transition issuer_history on {as_of_date} <= active "
                        f"valid_from {active.valid_from}"
                    ),
                    payload_json={
                        "issuer_id": str(issuer_id),
                        "active_legal_name": active.legal_name,
                        "incoming_legal_name": issuer.legal_name,
                        "active_valid_from": active.valid_from.isoformat(),
                        "as_of_date": as_of_date.isoformat(),
                    },
                )
            )
            return issuer_id, False, True

    transition = await uow.issuers.transition_issuer_history(
        issuer_id,
        IssuerHistoryTransition(
            legal_name=issuer.legal_name,
            cik=issuer.cik,
            country=effective_country,
            effective_date=as_of_date,
        ),
    )
    if transition.changed:
        outcome.issuer_updated = True
        outcome.issuer_history_transitioned += 1

    return issuer_id, False, True
