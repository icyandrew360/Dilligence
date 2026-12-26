"""Reconciliation for reference.instrument and reference.security_identifier (FIGI_COMPOSITE)."""

from __future__ import annotations

from datetime import date
from typing import Any
from uuid import UUID

from sw.core.audit.enums import QuarantineSeverity, QuarantineStage
from sw.core.audit.models import QuarantineEvent
from sw.security_master.domain.enums import (
    InstrumentStatus,
    SecurityIdentifierType,
)
from sw.security_master.domain.exceptions import DuplicateEntityError, TemporalOverlapError
from sw.security_master.domain.models import (
    Instrument,
    InstrumentCreate,
    InstrumentUpdate,
    SecurityIdentifierCreate,
)
from sw.security_master.domain.policies.rankings import (
    PRIMARY_MIC_RANK,
    SECURITY_TYPE_PRIMARY_RANK,
)
from sw.security_master.ingestion.metrics import IssuerReconcileOutcome
from sw.security_master.ingestion.models import NormalizedInstrument, NormalizedIssuer
from sw.security_master.ingestion.persistence.crosswalk_repo import CrosswalkRepository
from sw.security_master.persistence.unit_of_work import SecurityMasterUnitOfWork


def select_primary_instrument_index(instruments: tuple[NormalizedInstrument, ...]) -> int | None:
    """Deterministically choose the primary instrument index for an issuer."""
    if not instruments:
        return None

    def _rank(idx: int) -> tuple[int, int, str, str]:
        inst = instruments[idx]
        st_rank = SECURITY_TYPE_PRIMARY_RANK.get(inst.security_type, 99)
        mic_rank = min(
            (PRIMARY_MIC_RANK.get(lst.exchange, 99) for lst in inst.listings),
            default=99,
        )
        share_class = (inst.share_class or "").upper()
        first_ticker = min((lst.ticker for lst in inst.listings), default="")
        return (st_rank, mic_rank, share_class, first_ticker)

    return min(range(len(instruments)), key=_rank)


async def reconcile_single_instrument(
    uow: SecurityMasterUnitOfWork,
    crosswalk: CrosswalkRepository,
    issuer: NormalizedIssuer,
    norm_inst: NormalizedInstrument,
    *,
    issuer_id: UUID,
    run_id: UUID,
    anchor_date: date,
    anchor_provenance: str,
    should_be_primary: bool,
    outcome: IssuerReconcileOutcome,
) -> Instrument | None:
    """Resolve, adopt, enrich, or create a single instrument and its FIGI_COMPOSITE identifier."""
    matched: Instrument | None = None
    adopted_from_sec_only = False

    # 1. Primary natural key: share_class_figi
    if norm_inst.share_class_figi:
        matched = await uow.instruments.get_by_share_class_figi(norm_inst.share_class_figi)

    # 2. OpenFIGI crosswalk: composite_figi
    if matched is None and norm_inst.figi_composite:
        mapped = await crosswalk.get_entity_map(
            source="openfigi",
            entity_type="instrument",
            external_key=norm_inst.figi_composite,
        )
        if mapped is not None:
            matched = await uow.instruments.get_instrument(mapped.internal_id)

    # 3. Adopt prior SEC-only instrument via existing listing on (issuer_id, exchange, ticker)
    if matched is None and norm_inst.from_openfigi:
        for norm_lst in norm_inst.listings:
            existing_listing = await uow.listings.find_active_by_issuer_exchange_ticker(
                issuer_id,
                norm_lst.exchange,
                norm_lst.ticker,
            )
            if existing_listing is not None:
                matched = await uow.instruments.get_instrument(existing_listing.instrument_id)
                if matched is not None:
                    adopted_from_sec_only = True
                    break

    # 4. SEC-only fallback crosswalk key
    if matched is None and norm_inst.sec_fallback_key:
        mapped = await crosswalk.get_entity_map(
            source="sec_edgar",
            entity_type="instrument",
            external_key=norm_inst.sec_fallback_key,
        )
        if mapped is not None:
            matched = await uow.instruments.get_instrument(mapped.internal_id)

    instrument_is_new = False
    if matched is not None:
        if matched.issuer_id != issuer_id:
            entity_suffix = (
                norm_inst.share_class_figi
                or norm_inst.figi_composite
                or norm_inst.sec_fallback_key
            )
            outcome.quarantine_events.append(
                QuarantineEvent(
                    source="openfigi" if norm_inst.from_openfigi else "sec_edgar",
                    entity_key=f"{issuer.cik}:{entity_suffix}",
                    stage=QuarantineStage.RESOLVE,
                    severity=QuarantineSeverity.ERROR,
                    failure_code="INSTRUMENT_ISSUER_CONFLICT",
                    detail=(
                        f"Instrument {matched.instrument_id} belongs to issuer "
                        f"{matched.issuer_id}, refusing to reparent to {issuer_id}"
                    ),
                    payload_json={
                        "cik": issuer.cik,
                        "instrument_id": str(matched.instrument_id),
                        "existing_issuer_id": str(matched.issuer_id),
                        "incoming_issuer_id": str(issuer_id),
                        "share_class_figi": norm_inst.share_class_figi,
                        "figi_composite": norm_inst.figi_composite,
                    },
                )
            )
            return None

        # Guardrail (Story 6 coexistence): never resurrect or mutate terminal instruments.
        if matched.status != InstrumentStatus.ACTIVE:
            outcome.quarantine_events.append(
                QuarantineEvent(
                    source="openfigi" if norm_inst.from_openfigi else "sec_edgar",
                    entity_key=f"{issuer.cik}:{matched.instrument_id}",
                    stage=QuarantineStage.MONITOR,
                    severity=QuarantineSeverity.WARNING,
                    failure_code="TERMINAL_ENTITY_OBSERVED_IN_SNAPSHOT",
                    detail=(
                        f"Matched instrument {matched.instrument_id} has terminal status "
                        f"'{matched.status}'; skipping snapshot mutations"
                    ),
                    payload_json={
                        "cik": issuer.cik,
                        "instrument_id": str(matched.instrument_id),
                        "status": str(matched.status),
                    },
                )
            )
            return None

        # Selectively enrich NULL fields only (avoiding spurious updated_at bumps).
        patch_fields: dict[str, Any] = {}
        if matched.share_class_figi is None and norm_inst.share_class_figi is not None:
            patch_fields["share_class_figi"] = norm_inst.share_class_figi
        if matched.share_class is None and norm_inst.share_class is not None:
            patch_fields["share_class"] = norm_inst.share_class
        if (
            adopted_from_sec_only
            and norm_inst.from_openfigi
            and matched.security_type != norm_inst.security_type
        ):
            patch_fields["security_type"] = norm_inst.security_type

        if patch_fields:
            try:
                async with uow.savepoint():
                    matched = await uow.instruments.update_instrument(
                        matched.instrument_id,
                        InstrumentUpdate(**patch_fields),
                    )
            except DuplicateEntityError as exc:
                outcome.quarantine_events.append(
                    QuarantineEvent(
                        source="openfigi",
                        entity_key=f"{issuer.cik}:{norm_inst.share_class_figi}",
                        stage=QuarantineStage.PERSIST,
                        severity=QuarantineSeverity.ERROR,
                        failure_code="INSTRUMENT_ISSUER_CONFLICT",
                        detail=f"Failed to enrich instrument {matched.instrument_id}: {exc}",
                        payload_json={
                            "cik": issuer.cik,
                            "instrument_id": str(matched.instrument_id),
                            "patch_fields": {k: str(v) for k, v in patch_fields.items()},
                        },
                    )
                )
                return None

        if adopted_from_sec_only:
            outcome.instruments_adopted += 1
    else:
        matched = await uow.instruments.create_instrument(
            InstrumentCreate(
                issuer_id=issuer_id,
                security_type=norm_inst.security_type,
                share_class=norm_inst.share_class,
                share_class_figi=norm_inst.share_class_figi,
                is_primary=should_be_primary,
            )
        )
        instrument_is_new = True
        outcome.instruments_created += 1

    # Record crosswalk mappings atomically inside uow (preserve existing anchor provenance).
    inst_meta = {"date_anchor_provenance": anchor_provenance} if instrument_is_new else None
    if norm_inst.figi_composite:
        await crosswalk.upsert_entity_map(
            source="openfigi",
            entity_type="instrument",
            external_key=norm_inst.figi_composite,
            internal_id=matched.instrument_id,
            run_id=run_id,
            metadata_json=inst_meta,
        )
    if norm_inst.sec_fallback_key:
        await crosswalk.upsert_entity_map(
            source="sec_edgar",
            entity_type="instrument",
            external_key=norm_inst.sec_fallback_key,
            internal_id=matched.instrument_id,
            run_id=run_id,
            metadata_json=inst_meta,
        )

    # Additive FIGI_COMPOSITE reconciliation (multiple concurrent country composites allowed).
    if norm_inst.figi_composite:
        existing_composites = await uow.security_identifiers.list_security_identifiers(
            matched.instrument_id,
            identifier_type=SecurityIdentifierType.FIGI_COMPOSITE,
        )
        active_values = {
            row.identifier_value for row in existing_composites if row.valid_to is None
        }
        if norm_inst.figi_composite not in active_values:
            try:
                async with uow.savepoint():
                    await uow.security_identifiers.add_security_identifier(
                        SecurityIdentifierCreate(
                            instrument_id=matched.instrument_id,
                            identifier_type=SecurityIdentifierType.FIGI_COMPOSITE,
                            identifier_value=norm_inst.figi_composite,
                            valid_from=anchor_date,
                        )
                    )
                outcome.identifiers_added += 1
            except TemporalOverlapError as exc:
                outcome.quarantine_events.append(
                    QuarantineEvent(
                        source="openfigi",
                        entity_key=f"{issuer.cik}:{norm_inst.figi_composite}",
                        stage=QuarantineStage.PERSIST,
                        severity=QuarantineSeverity.ERROR,
                        failure_code="IDENTIFIER_CONFLICT",
                        detail=f"FIGI_COMPOSITE overlap for {norm_inst.figi_composite}: {exc}",
                        payload_json={
                            "cik": issuer.cik,
                            "instrument_id": str(matched.instrument_id),
                            "figi_composite": norm_inst.figi_composite,
                        },
                    )
                )

    return matched
