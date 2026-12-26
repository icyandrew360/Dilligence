"""Reconciliation for reference.filing via chunked deadlock-safe bulk upserts."""

from __future__ import annotations

from uuid import UUID

from sw.core.ingestion.enums import QuarantineSeverity, QuarantineStage
from sw.core.ingestion.models import QuarantineEvent
from sw.security_master.domain.models import FilingCreate
from sw.security_master.domain.repositories.unit_of_work import SecurityMasterUnitOfWork
from sw.security_master.ingestion.metrics import IssuerReconcileOutcome
from sw.security_master.ingestion.models import NormalizedIssuer


async def reconcile_filings(
    uow: SecurityMasterUnitOfWork,
    issuer: NormalizedIssuer,
    *,
    issuer_id: UUID,
    batch_size: int,
    outcome: IssuerReconcileOutcome,
) -> None:
    """Upsert an issuer's normalized filings in sorted chunks and quarantine immutable mismatches."""
    if not issuer.filings:
        return

    payloads = [
        FilingCreate(
            issuer_id=issuer_id,
            accession_number=f.accession_number,
            filing_type=f.filing_type,
            period_end_date=f.period_end_date,
            filing_date=f.filing_date,
            accepted_at=f.accepted_at,
            source_url=f.source_url,
        )
        for f in issuer.filings
    ]

    for start in range(0, len(payloads), batch_size):
        chunk = payloads[start : start + batch_size]
        res = await uow.filings.bulk_upsert_filings(chunk)
        outcome.filings_inserted += res.inserted
        outcome.filings_updated += res.updated
        outcome.filings_noop += res.noop
        outcome.filings_immutable_mismatches += len(res.mismatches)
        for mismatch in res.mismatches:
            outcome.quarantine_events.append(
                QuarantineEvent(
                    source="sec_edgar",
                    entity_key=f"{issuer.cik}:{mismatch.accession_number}",
                    stage=QuarantineStage.PERSIST,
                    severity=QuarantineSeverity.WARNING,
                    failure_code="FILING_IMMUTABLE_MISMATCH",
                    detail=(
                        f"Filing {mismatch.accession_number} already exists with different "
                        "immutable issuer_id or accepted_at; preserved existing record"
                    ),
                    payload_json={
                        "cik": issuer.cik,
                        "accession_number": mismatch.accession_number,
                        "existing_issuer_id": str(mismatch.existing_issuer_id),
                        "incoming_issuer_id": str(mismatch.incoming_issuer_id),
                        "existing_accepted_at": mismatch.existing_accepted_at.isoformat(),
                        "incoming_accepted_at": mismatch.incoming_accepted_at.isoformat(),
                    },
                )
            )
