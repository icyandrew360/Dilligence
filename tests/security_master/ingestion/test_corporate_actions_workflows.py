"""Tier 2 & Tier 3 DB integration tests for Story 6 corporate action workflows & Story 5 guardrails."""

from __future__ import annotations

import json
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest

from sw.core.audit.enums import IngestionMode, IngestionScope, RunStatus
from sw.security_master.application import (
    CorporateActionApplicationService,
    LineageService,
    ResolutionService,
)
from sw.security_master.domain.enums import (
    AffectedEntityRole,
    AffectedEntityType,
    CorporateActionStatus,
    DelistingReason,
    InstrumentStatus,
    IssuerStatus,
    LineageEventType,
    ListingIdentifierType,
    ListingStatus,
    SecurityIdentifierType,
    SecurityType,
)
from sw.security_master.domain.exceptions import (
    DomainConstraintError,
    DuplicateEntityError,
    TemporalValidationError,
)
from sw.security_master.domain.models import (
    AcquisitionEvent,
    BankruptcyEvent,
    ConversionEvent,
    CorporateActionAffectedEntity,
    CorporateActionApplyOptions,
    DelistingEvent,
    ExchangeTransferEvent,
    IdentifierChangeEvent,
    InstrumentCreate,
    InstrumentLineageCreate,
    InstrumentRef,
    IssuerHistoryInput,
    IssuerRef,
    IssuerRenameEvent,
    ListingCreate,
    ListingIdentifierChangeItem,
    ListingIdentifierCreate,
    ListingRef,
    ListingTickerTransition,
    MergerEvent,
    NewIssuerSpec,
    NewListingSpec,
    NewSecurityIdentifierSpec,
    PrimaryUpdateEvent,
    SecurityIdentifierChangeItem,
    SecurityIdentifierCreate,
    SpinoffEvent,
    StatusUpdateEvent,
    SuccessorEntitySpec,
    TickerChangeEvent,
)
from sw.security_master.ingestion.models import SecTickerEntry
from sw.security_master.ingestion.pipelines import CorporateActionsPipeline
from sw.security_master.persistence.repositories.corporate_action_ledger import (
    CorporateActionLedgerRepository,
)
from sw.security_master.persistence.unit_of_work import SecurityMasterUnitOfWork

from .conftest import make_bundle, openfigi_result


async def _seed_equity(
    uow: SecurityMasterUnitOfWork,
    *,
    cik: str,
    legal_name: str,
    exchange: str,
    ticker: str,
    listed_date: date,
    cusip: str | None = None,
    isin: str | None = None,
    share_class: str | None = None,
    share_class_figi: str | None = None,
    sedol: str | None = None,
    country: str = "US",
) -> tuple[Any, Any, Any]:
    issuer, _ = await uow.issuers.create_issuer_with_history(
        IssuerHistoryInput(
            legal_name=legal_name,
            cik=cik,
            country=country,
            valid_from=listed_date,
        )
    )
    inst = await uow.instruments.create_instrument(
        InstrumentCreate(
            issuer_id=issuer.issuer_id,
            security_type=SecurityType.COMMON_STOCK,
            share_class=share_class,
            share_class_figi=share_class_figi,
            is_primary=True,
        )
    )
    if cusip:
        await uow.security_identifiers.add_security_identifier(
            SecurityIdentifierCreate(
                instrument_id=inst.instrument_id,
                identifier_type=SecurityIdentifierType.CUSIP,
                identifier_value=cusip,
                valid_from=listed_date,
            )
        )
    if isin:
        await uow.security_identifiers.add_security_identifier(
            SecurityIdentifierCreate(
                instrument_id=inst.instrument_id,
                identifier_type=SecurityIdentifierType.ISIN,
                identifier_value=isin,
                valid_from=listed_date,
            )
        )
    listing, _ = await uow.listings.create_listing_with_ticker(
        ListingCreate(
            instrument_id=inst.instrument_id,
            exchange=exchange,
            currency="USD",
            is_primary=True,
            listed_date=listed_date,
        ),
        ticker,
        valid_from=listed_date,
    )
    if sedol:
        await uow.listing_identifiers.add_listing_identifier(
            ListingIdentifierCreate(
                listing_id=listing.listing_id,
                identifier_type=ListingIdentifierType.SEDOL,
                identifier_value=sedol,
                valid_from=listed_date,
            )
        )
    return issuer, inst, listing


@pytest.mark.integration
async def test_lineage_unique_index_prevents_duplicate_edges_including_null_successor(
    ingestion_env: Any,
) -> None:
    postgres, _, ns, _ = ingestion_env
    cik1 = ns.next_cik()
    cik2 = ns.next_cik()

    async with SecurityMasterUnitOfWork(postgres) as uow:
        _, i1, _ = await _seed_equity(
            uow,
            cik=cik1,
            legal_name="Pred Co",
            exchange="XNAS",
            ticker=ns.ticker("P1"),
            listed_date=date(2020, 1, 2),
        )
        _, i2, _ = await _seed_equity(
            uow,
            cik=cik2,
            legal_name="Succ Co",
            exchange="XNAS",
            ticker=ns.ticker("S1"),
            listed_date=date(2020, 1, 2),
        )
        await uow.lineage.create_lineage_edge(
            InstrumentLineageCreate(
                predecessor_instrument_id=i1.instrument_id,
                successor_instrument_id=i2.instrument_id,
                event_type=LineageEventType.MERGER,
                effective_date=date(2023, 5, 1),
                ratio=Decimal("0.5"),
            )
        )
        with pytest.raises(DuplicateEntityError):
            async with uow.savepoint():
                await uow.lineage.create_lineage_edge(
                    InstrumentLineageCreate(
                        predecessor_instrument_id=i1.instrument_id,
                        successor_instrument_id=i2.instrument_id,
                        event_type=LineageEventType.MERGER,
                        effective_date=date(2023, 5, 1),
                        ratio=Decimal("0.5"),
                    )
                )

        # NULL successor (cash-out / bankruptcy) is also deduplicated by coalesced unique index
        await uow.lineage.create_lineage_edge(
            InstrumentLineageCreate(
                predecessor_instrument_id=i2.instrument_id,
                successor_instrument_id=None,
                event_type=LineageEventType.BANKRUPTCY,
                effective_date=date(2024, 1, 1),
            )
        )
        with pytest.raises(DuplicateEntityError):
            async with uow.savepoint():
                await uow.lineage.create_lineage_edge(
                    InstrumentLineageCreate(
                        predecessor_instrument_id=i2.instrument_id,
                        successor_instrument_id=None,
                        event_type=LineageEventType.BANKRUPTCY,
                        effective_date=date(2024, 1, 1),
                    )
                )


@pytest.mark.integration
async def test_ticker_reuse_swap_identifier_change_and_historical_splice(
    ingestion_env: Any,
) -> None:
    postgres, _, ns, run_ids = ingestion_env
    ca_svc = CorporateActionApplicationService(postgres)
    ex = f"X{ns.tag}"
    t_a = ns.ticker("AA")
    t_b = ns.ticker("BB")
    t_c = ns.ticker("CC")
    cusip_old = f"C1{ns.tag}01"
    cusip_mid = f"C2{ns.tag}02"
    cusip_new = f"C3{ns.tag}03"
    isin_old = f"US{ns.tag}00001"
    isin_new = f"US{ns.tag}00002"
    sedol_old = f"S{ns.tag}1"
    sedol_new = f"S{ns.tag}2"
    cik_a = ns.next_cik()
    cik_b = ns.next_cik()

    async with SecurityMasterUnitOfWork(postgres) as uow:
        _, inst_a, lst_a = await _seed_equity(
            uow,
            cik=cik_a,
            legal_name="Alpha Corp",
            exchange=ex,
            ticker=t_a,
            listed_date=date(2019, 1, 2),
            cusip=cusip_old,
            isin=isin_old,
            sedol=sedol_old,
        )
        _, _, lst_b = await _seed_equity(
            uow,
            cik=cik_b,
            legal_name="Beta Corp",
            exchange=ex,
            ticker=t_b,
            listed_date=date(2019, 1, 2),
        )

    # 1. Circular same-day ticker swap (t_a <-> t_b on 2021-06-01) + CUSIP/ISIN/SEDOL rollover
    summary = await ca_svc.replay_batch(
        [
            TickerChangeEvent(
                source="test_wf",
                external_event_id=f"swap-a-{ns.tag}",
                effective_date=date(2021, 6, 1),
                listing=ListingRef(exchange=ex, ticker=t_a),
                new_ticker=t_b,
            ),
            TickerChangeEvent(
                source="test_wf",
                external_event_id=f"swap-b-{ns.tag}",
                effective_date=date(2021, 6, 1),
                listing=ListingRef(exchange=ex, ticker=t_b),
                new_ticker=t_a,
            ),
            IdentifierChangeEvent(
                source="test_wf",
                external_event_id=f"id-chg-{ns.tag}",
                effective_date=date(2022, 3, 1),
                instrument=InstrumentRef(
                    identifier_type=SecurityIdentifierType.CUSIP,
                    identifier_value=cusip_old,
                ),
                listing=ListingRef(listing_id=lst_a.listing_id),
                security_identifiers=(
                    SecurityIdentifierChangeItem(
                        identifier_type=SecurityIdentifierType.CUSIP,
                        new_value=cusip_new,
                    ),
                    SecurityIdentifierChangeItem(
                        identifier_type=SecurityIdentifierType.ISIN,
                        new_value=isin_new,
                    ),
                ),
                listing_identifiers=(
                    ListingIdentifierChangeItem(
                        identifier_type=ListingIdentifierType.SEDOL,
                        new_value=sedol_new,
                    ),
                ),
            ),
        ]
    )
    assert summary.run_id is not None
    run_ids.append(summary.run_id)
    assert summary.status == RunStatus.SUCCEEDED
    assert summary.metrics["swap_groups_applied"] == 1
    assert summary.metrics["events_applied"] == 3

    res_svc = ResolutionService(postgres)
    # Pre-swap vs post-swap PIT resolution
    pre_a = await res_svc.resolve_ticker(t_a, date(2021, 5, 31), exchange=ex)
    post_a = await res_svc.resolve_ticker(t_a, date(2021, 6, 1), exchange=ex)
    assert pre_a is not None and pre_a.listing_id == lst_a.listing_id
    assert post_a is not None and post_a.listing_id == lst_b.listing_id

    # CUSIP/ISIN/SEDOL PIT resolution
    old_c = await res_svc.resolve_identifier("CUSIP", cusip_old, date(2022, 2, 28))
    new_c = await res_svc.resolve_identifier("CUSIP", cusip_new, date(2022, 3, 1))
    assert old_c is not None and old_c.instrument_id == inst_a.instrument_id
    assert new_c is not None and new_c.instrument_id == inst_a.instrument_id
    assert await res_svc.resolve_identifier("CUSIP", cusip_old, date(2022, 3, 1)) is None
    assert await res_svc.resolve_identifier("SEDOL", sedol_new, date(2022, 3, 1)) is not None

    # 2. ADR-3: Out-of-order scalar CUSIP backfill fails by default, succeeds with splice=True
    ooo_event = IdentifierChangeEvent(
        source="test_wf",
        external_event_id=f"cusip-splice-{ns.tag}",
        effective_date=date(2020, 7, 1),
        instrument=InstrumentRef(instrument_id=inst_a.instrument_id),
        security_identifiers=(
            SecurityIdentifierChangeItem(
                identifier_type=SecurityIdentifierType.CUSIP,
                new_value=cusip_mid,
            ),
        ),
    )
    with pytest.raises(TemporalValidationError, match="OUT_OF_ORDER_EFFECTIVE_DATE"):
        await ca_svc.apply_single(ooo_event)

    spliced = await ca_svc.apply_single(
        ooo_event,
        options=CorporateActionApplyOptions(allow_historical_splice=True),
    )
    assert spliced.status == CorporateActionStatus.APPLIED
    assert spliced.changed is True
    assert spliced.summary["security_identifiers"][0]["spliced"] is True

    # Verify three contiguous intervals: [2019-01-02, 2020-07-01), [2020-07-01, 2022-03-01), [2022-03-01, NULL)
    assert (await res_svc.resolve_identifier("CUSIP", cusip_old, date(2020, 6, 30))).instrument_id == inst_a.instrument_id  # type: ignore[union-attr]
    assert (await res_svc.resolve_identifier("CUSIP", cusip_mid, date(2020, 7, 1))).instrument_id == inst_a.instrument_id  # type: ignore[union-attr]
    assert (await res_svc.resolve_identifier("CUSIP", cusip_mid, date(2022, 2, 28))).instrument_id == inst_a.instrument_id  # type: ignore[union-attr]
    assert (await res_svc.resolve_identifier("CUSIP", cusip_new, date(2022, 3, 1))).instrument_id == inst_a.instrument_id  # type: ignore[union-attr]

    # 3. Same-day acyclic ticker reuse chain: lst_b moves t_a -> t_c while lst_a moves t_b -> t_a
    chain_summary = await ca_svc.replay_batch(
        [
            TickerChangeEvent(
                source="test_wf",
                external_event_id=f"chain-claim-{ns.tag}",
                effective_date=date(2023, 1, 10),
                listing=ListingRef(exchange=ex, ticker=t_b),
                new_ticker=t_a,
            ),
            TickerChangeEvent(
                source="test_wf",
                external_event_id=f"chain-rel-{ns.tag}",
                effective_date=date(2023, 1, 10),
                listing=ListingRef(exchange=ex, ticker=t_a),
                new_ticker=t_c,
            ),
        ]
    )
    assert chain_summary.run_id is not None
    run_ids.append(chain_summary.run_id)
    assert chain_summary.status == RunStatus.SUCCEEDED
    assert (await res_svc.resolve_ticker(t_a, date(2023, 1, 10), exchange=ex)).listing_id == lst_a.listing_id  # type: ignore[union-attr]
    assert (await res_svc.resolve_ticker(t_c, date(2023, 1, 10), exchange=ex)).listing_id == lst_b.listing_id  # type: ignore[union-attr]

    # Cleanup ledger rows created by apply_single (run_id=None)
    async with postgres.connection() as conn, conn.transaction(), conn.cursor() as cur:
        await cur.execute(
            "DELETE FROM ingestion.corporate_action_event WHERE source = 'test_wf'"
        )


@pytest.mark.integration
async def test_delisting_cascade_primary_reelection_and_adr1_issuer_history(
    ingestion_env: Any,
) -> None:
    postgres, _, ns, _ = ingestion_env
    ca_svc = CorporateActionApplicationService(postgres)
    cik = ns.next_cik()
    t_nyse = ns.ticker("DN")
    t_nasdaq = ns.ticker("DQ")
    cusip = f"DL{ns.tag}01"

    async with SecurityMasterUnitOfWork(postgres) as uow:
        issuer, inst, lst_nyse = await _seed_equity(
            uow,
            cik=cik,
            legal_name="Dual Venue Inc",
            exchange="XNYS",
            ticker=t_nyse,
            listed_date=date(2019, 1, 2),
            cusip=cusip,
        )
        lst_nasdaq, _ = await uow.listings.create_listing_with_ticker(
            ListingCreate(
                instrument_id=inst.instrument_id,
                exchange="XNAS",
                currency="USD",
                is_primary=False,
                listed_date=date(2019, 6, 1),
            ),
            t_nasdaq,
            valid_from=date(2019, 6, 1),
        )

    # 1. Partial delisting of primary XNYS listing -> XNAS auto-promoted (ADR-2), instrument stays active
    out1 = await ca_svc.apply_single(
        DelistingEvent(
            source="test_dl",
            external_event_id=f"dl-part-{ns.tag}",
            effective_date=date(2021, 1, 15),
            listing=ListingRef(listing_id=lst_nyse.listing_id),
            reason=DelistingReason.VOLUNTARY,
        )
    )
    assert out1.status == CorporateActionStatus.APPLIED
    assert out1.summary["promoted_primary_listing_id"] == str(lst_nasdaq.listing_id)
    assert out1.summary["instrument_cascaded"] is False

    async with SecurityMasterUnitOfWork(postgres) as uow:
        reloaded_nasdaq = await uow.listings.get_listing(lst_nasdaq.listing_id)
        reloaded_inst = await uow.instruments.get_instrument(inst.instrument_id)
        assert reloaded_nasdaq is not None and reloaded_nasdaq.is_primary is True
        assert reloaded_inst is not None and reloaded_inst.status == InstrumentStatus.ACTIVE

    # 2. Final listing delisting -> cascades instrument delisted, closes CUSIP, cascades issuer inactive,
    #    and keeps issuer_history open by default (ADR-1)
    out2 = await ca_svc.apply_single(
        DelistingEvent(
            source="test_dl",
            external_event_id=f"dl-final-{ns.tag}",
            effective_date=date(2023, 8, 1),
            listing=ListingRef(listing_id=lst_nasdaq.listing_id),
            reason=DelistingReason.NON_COMPLIANCE,
        )
    )
    assert out2.status == CorporateActionStatus.APPLIED
    assert out2.summary["instrument_cascaded"] is True
    assert out2.summary["issuer_cascaded"] is True
    assert len(out2.summary["closed_security_identifier_ids"]) == 1

    async with SecurityMasterUnitOfWork(postgres) as uow:
        final_inst = await uow.instruments.get_instrument(inst.instrument_id)
        final_issuer = await uow.issuers.get_issuer(issuer.issuer_id)
        active_hist = await uow.issuers.get_active_issuer_history(issuer.issuer_id)
        assert final_inst is not None
        assert final_inst.status == InstrumentStatus.DELISTED
        assert final_inst.is_primary is False
        assert final_issuer is not None and final_issuer.status == IssuerStatus.INACTIVE
        # ADR-1: issuer_history remains open by default so trailing SEC filings still attribute by CIK
        assert active_hist is not None and active_hist.valid_to is None

    res_svc = ResolutionService(postgres)
    assert await res_svc.resolve_identifier("CUSIP", cusip, date(2023, 7, 31)) is not None
    assert await res_svc.resolve_identifier("CUSIP", cusip, date(2023, 8, 1)) is None
    assert await res_svc.resolve_issuer_by_cik(cik, date(2023, 9, 1)) is not None

    async with postgres.connection() as conn, conn.transaction(), conn.cursor() as cur:
        await cur.execute(
            "DELETE FROM ingestion.corporate_action_event WHERE source = 'test_dl'"
        )


@pytest.mark.integration
async def test_merger_spinoff_conversion_bankruptcy_exchange_transfer_and_cycle_guard(
    ingestion_env: Any,
) -> None:
    postgres, _, ns, run_ids = ingestion_env
    ca_svc = CorporateActionApplicationService(postgres)
    cik_p = ns.next_cik()
    cik_s = ns.next_cik()
    cik_b = ns.next_cik()
    cik_spin = ns.next_cik()
    t_p = ns.ticker("PR")
    t_s = ns.ticker("SU")
    t_b = ns.ticker("BK")
    t_spin = ns.ticker("SP")

    async with SecurityMasterUnitOfWork(postgres) as uow:
        _, inst_p, _ = await _seed_equity(
            uow,
            cik=cik_p,
            legal_name="Parent Industrial",
            exchange="XNYS",
            ticker=t_p,
            listed_date=date(2018, 1, 2),
        )
        _, inst_s, lst_s = await _seed_equity(
            uow,
            cik=cik_s,
            legal_name="Acquirer Corp",
            exchange="XNYS",
            ticker=t_s,
            listed_date=date(2018, 1, 2),
        )
        _, inst_b, _ = await _seed_equity(
            uow,
            cik=cik_b,
            legal_name="Distressed Co",
            exchange="XNAS",
            ticker=t_b,
            listed_date=date(2018, 1, 2),
        )
        # Dual-class secondary share on Acquirer Corp for conversion & primary tests
        inst_s_b = await uow.instruments.create_instrument(
            InstrumentCreate(
                issuer_id=inst_s.issuer_id,
                security_type=SecurityType.COMMON_STOCK,
                share_class="Class B",
                is_primary=False,
            )
        )
        await uow.listings.create_listing_with_ticker(
            ListingCreate(
                instrument_id=inst_s_b.instrument_id,
                exchange="XNYS",
                currency="USD",
                is_primary=True,
                listed_date=date(2018, 1, 2),
            ),
            f"{t_s}B",
            valid_from=date(2018, 1, 2),
        )

    # 1. Spin-off creates new child issuer + instrument + listing, parent remains active
    spin_out = await ca_svc.apply_single(
        SpinoffEvent(
            source="test_ma",
            external_event_id=f"spin-{ns.tag}",
            effective_date=date(2020, 6, 1),
            parent=InstrumentRef(instrument_id=inst_p.instrument_id),
            child_spec=SuccessorEntitySpec(
                new_issuer=NewIssuerSpec(
                    legal_name="SpunCo Inc",
                    cik=cik_spin,
                    country="US",
                ),
                security_identifiers=(
                    NewSecurityIdentifierSpec(
                        identifier_type=SecurityIdentifierType.CUSIP,
                        identifier_value=f"SP{ns.tag}01",
                    ),
                ),
                listings=(
                    NewListingSpec(
                        exchange="XNAS",
                        currency="USD",
                        ticker=t_spin,
                        is_primary=True,
                    ),
                ),
            ),
            ratio=Decimal("0.25"),
        )
    )
    assert spin_out.status == CorporateActionStatus.APPLIED
    assert spin_out.lineage_edge_id is not None

    # 2. Exchange transfer (XNYS -> XNAS) preserves same instrument_id & primary flag
    xfer_out = await ca_svc.apply_single(
        ExchangeTransferEvent(
            source="test_ma",
            external_event_id=f"xfer-{ns.tag}",
            effective_date=date(2021, 2, 1),
            listing=ListingRef(listing_id=lst_s.listing_id),
            new_exchange="XNAS",
        )
    )
    assert xfer_out.status == CorporateActionStatus.APPLIED
    assert xfer_out.summary["instrument_id"] == str(inst_s.instrument_id)
    assert xfer_out.summary["is_primary"] is True

    # 3. Stock-for-stock merger + bankruptcy + share-class conversion
    batch = await ca_svc.replay_batch(
        [
            MergerEvent(
                source="test_ma",
                external_event_id=f"mrg-{ns.tag}",
                effective_date=date(2022, 5, 1),
                predecessor=InstrumentRef(instrument_id=inst_p.instrument_id),
                successor=InstrumentRef(instrument_id=inst_s.instrument_id),
                ratio=Decimal("0.8"),
            ),
            BankruptcyEvent(
                source="test_ma",
                external_event_id=f"bk-{ns.tag}",
                effective_date=date(2022, 9, 1),
                predecessor=InstrumentRef(instrument_id=inst_b.instrument_id),
                successor=None,
                notes="Chapter 7 liquidation",
            ),
            ConversionEvent(
                source="test_ma",
                external_event_id=f"conv-{ns.tag}",
                effective_date=date(2023, 3, 1),
                predecessor=InstrumentRef(instrument_id=inst_s_b.instrument_id),
                successor=InstrumentRef(instrument_id=inst_s.instrument_id),
                ratio=Decimal(1),
                terminates_predecessor=True,
            ),
        ]
    )
    assert batch.run_id is not None
    run_ids.append(batch.run_id)
    assert batch.status == RunStatus.SUCCEEDED
    assert batch.metrics["lineage_edges_created"] == 3

    # 4. Cycle protection: cannot merge inst_s back into inst_p
    with pytest.raises(TemporalValidationError, match="LINEAGE_CYCLE_DETECTED"):
        await ca_svc.apply_single(
            MergerEvent(
                source="test_ma",
                external_event_id=f"cycle-{ns.tag}",
                effective_date=date(2024, 1, 1),
                predecessor=InstrumentRef(instrument_id=inst_s.instrument_id),
                successor=InstrumentRef(instrument_id=inst_p.instrument_id),
                ratio=Decimal(1),
            )
        )

    # 5. Primary update rejects terminal instrument
    with pytest.raises(Exception, match="Cannot promote non-active instrument"):
        await ca_svc.apply_single(
            PrimaryUpdateEvent(
                source="test_ma",
                external_event_id=f"prim-fail-{ns.tag}",
                effective_date=date(2024, 2, 1),
                instrument=InstrumentRef(instrument_id=inst_s_b.instrument_id),
            )
        )

    # 6. Verify LineageService effective instruments for Parent Industrial on 2024-01-01
    lin_svc = LineageService(postgres)
    eff = await lin_svc.resolve_effective_instruments(
        inst_p.instrument_id,
        as_of_date=date(2024, 1, 1),
    )
    by_id = {o.instrument_id: o.cumulative_ratio for o in eff}
    assert by_id[inst_s.instrument_id] == Decimal("0.8")
    assert Decimal("0.25") in by_id.values()

    async with postgres.connection() as conn, conn.transaction(), conn.cursor() as cur:
        await cur.execute(
            "DELETE FROM ingestion.corporate_action_event WHERE source = 'test_ma'"
        )


@pytest.mark.integration
async def test_drift_causal_barrier_dry_run_file_and_raw_store_replay(
    ingestion_env: Any,
    tmp_path: Path,
) -> None:
    postgres, _, ns, run_ids = ingestion_env
    from sw.core.ingestion.raw_store.local import LocalRawArtifactStore
    from sw.security_master.ingestion.config import IngestionSettings

    raw_store = LocalRawArtifactStore(tmp_path / "ca_raw")
    ca_pipeline = CorporateActionsPipeline(
        postgres,
        IngestionSettings(ingestion_raw_store_dir=tmp_path / "ca_raw"),
        raw_store=raw_store,
    )
    ca_svc = ca_pipeline.service
    cik = ns.next_cik()
    ex = f"F{ns.tag}"
    t1 = ns.ticker("F1")
    t2 = ns.ticker("F2")

    async with SecurityMasterUnitOfWork(postgres) as uow:
        _, _, lst = await _seed_equity(
            uow,
            cik=cik,
            legal_name="File Corp",
            exchange=ex,
            ticker=t1,
            listed_date=date(2020, 1, 2),
        )

    # Dry-run leaves DB untouched
    dry = await ca_svc.apply_single(
        TickerChangeEvent(
            source="file_src",
            external_event_id=f"dry-{ns.tag}",
            effective_date=date(2021, 1, 1),
            listing=ListingRef(listing_id=lst.listing_id),
            new_ticker=t2,
        ),
        options=CorporateActionApplyOptions(dry_run=True),
    )
    assert dry.dry_run is True
    assert dry.changed is True
    async with SecurityMasterUnitOfWork(postgres) as uow:
        active = await uow.listings.get_active_ticker(lst.listing_id)
        assert active is not None and active.ticker == t1

    # Write NDJSON bundle & run apply_file -> archives raw artifact + executes
    ndjson_path = tmp_path / f"ca_{ns.tag}.ndjson"
    ndjson_path.write_text(
        json.dumps(
            {
                "action_type": "ticker_change",
                "source": f"src_{ns.tag}",
                "external_event_id": f"ev1-{ns.tag}",
                "effective_date": "2021-01-15",
                "listing": {"exchange": ex, "ticker": t1},
                "new_ticker": t2,
            }
        )
        + "\n",
        encoding="utf-8",
    )
    file_sum = await ca_pipeline.apply_file(ndjson_path)
    assert file_sum.run_id is not None
    run_ids.append(file_sum.run_id)
    assert file_sum.status == RunStatus.SUCCEEDED
    assert file_sum.metrics["events_applied"] == 1

    # Offline replay from raw_store is an idempotent no-op
    replay_sum = await ca_pipeline.replay_from_raw_store(source=f"src_{ns.tag}")
    assert replay_sum.run_id is not None
    run_ids.append(replay_sum.run_id)
    assert replay_sum.status == RunStatus.SUCCEEDED
    assert replay_sum.metrics["events_applied"] == 0
    assert replay_sum.metrics["events_skipped_noop"] == 1

    # Payload drift on same (source, external_event_id) raises DuplicateEntityError
    with pytest.raises(DuplicateEntityError, match="EVENT_PAYLOAD_DRIFT"):
        await ca_svc.apply_single(
            TickerChangeEvent(
                source=f"src_{ns.tag}",
                external_event_id=f"ev1-{ns.tag}",
                effective_date=date(2021, 1, 15),
                listing=ListingRef(listing_id=lst.listing_id),
                new_ticker=ns.ticker("DR"),
            )
        )

    # Causal barrier: failed event on lst blocks downstream event on lst in same run
    cb_sum = await ca_svc.replay_batch(
        [
            TickerChangeEvent(
                source=f"cb_{ns.tag}",
                external_event_id=f"cb-fail-{ns.tag}",
                effective_date=date(2020, 6, 1),  # out of order -> fails
                listing=ListingRef(listing_id=lst.listing_id),
                new_ticker=ns.ticker("BAD"),
            ),
            StatusUpdateEvent(
                source=f"cb_{ns.tag}",
                external_event_id=f"cb-blocked-{ns.tag}",
                effective_date=date(2022, 1, 1),
                listing=ListingRef(listing_id=lst.listing_id),
                listing_status=ListingStatus.SUSPENDED,
            ),
        ]
    )
    assert cb_sum.run_id is not None
    run_ids.append(cb_sum.run_id)
    assert cb_sum.status == RunStatus.PARTIAL_SUCCESS
    assert cb_sum.metrics["events_quarantined"] == 1
    assert cb_sum.metrics["events_causal_blocked"] == 1
    assert cb_sum.outcomes[1].error_code == "UPSTREAM_CAUSAL_FAILURE"

    # Ledger entity lookup returns events linked to lst
    async with postgres.connection() as conn:
        events_for_lst = await CorporateActionLedgerRepository(conn).list_events(
            entity_type=AffectedEntityType.LISTING,
            entity_id=lst.listing_id,
        )
    assert len(events_for_lst) == 1
    assert any(
        a.entity_id == lst.listing_id and a.role == AffectedEntityRole.TARGET
        for a in events_for_lst[0].affected_entities
    )


@pytest.mark.integration
async def test_story5_ingestion_guardrails_respect_story6_terminal_states(
    ingestion_env: Any,
) -> None:
    """Running Story 5 incremental sync after a Story 6 acquisition must not resurrect entities."""
    postgres, ref_orch, ns, run_ids = ingestion_env
    ca_svc = CorporateActionApplicationService(postgres)
    cik = ns.next_cik()
    ticker = ns.ticker("ACQ")
    sc_figi = ns.figi("SC01")
    comp_figi = ns.figi("CP01")
    ex_figi = ns.figi("EX01")

    submissions_v1 = {
        "cik": str(int(cik)),
        "name": "Target Co Inc.",
        "stateOfIncorporation": "DE",
        "tickers": [ticker],
        "exchanges": ["Nasdaq"],
        "formerNames": [],
        "filings": {
            "recent": {
                "accessionNumber": [ns.accession(cik, "000001")],
                "form": ["10-K"],
                "filingDate": ["2021-02-15"],
                "reportDate": ["2020-12-31"],
                "acceptanceDateTime": ["2021-02-15T21:00:00.000Z"],
                "primaryDocument": ["f10k.htm"],
            },
            "files": [],
        },
    }
    entry = SecTickerEntry(
        cik=cik,
        name="Target Co Inc.",
        ticker=ticker,
        exchange_raw="Nasdaq",
        operating_mic="XNAS",
    )
    key, res = openfigi_result(
        ticker,
        "XNAS",
        [
            {
                "figi": ex_figi,
                "compositeFIGI": comp_figi,
                "shareClassFIGI": sc_figi,
                "ticker": ticker,
                "exchCode": "UW",
                "securityType": "Common Stock",
                "securityType2": "Common Stock",
                "marketSector": "Equity",
            }
        ],
    )

    # 1. Story 5 bootstrap seeds the issuer/instrument/listing
    run1 = await ref_orch.run_bundles(
        mode=IngestionMode.BOOTSTRAP,
        scope=IngestionScope.SUBSET,
        as_of_date=date(2022, 1, 10),
        bundles=[make_bundle(cik=cik, submissions=submissions_v1, ticker_entries=[entry])],
        openfigi_override_results={key: res},
    )
    run_ids.append(run1.run_id)
    assert run1.status == RunStatus.SUCCEEDED

    # 2. Story 6 cash-out acquisition terminates Target Co on 2023-06-01
    acq_out = await ca_svc.apply_single(
        AcquisitionEvent(
            source=f"s5_guard_{ns.tag}",
            external_event_id=f"acq-{ns.tag}",
            effective_date=date(2023, 6, 1),
            predecessor=InstrumentRef(share_class_figi=sc_figi),
            successor=None,
            notes="All-cash buyout",
        )
    )
    assert acq_out.status == CorporateActionStatus.APPLIED

    # 3. Story 5 incremental sync arrives later with a trailing Form 25-NSE filing!
    submissions_v2 = {
        **submissions_v1,
        "filings": {
            "recent": {
                "accessionNumber": [
                    ns.accession(cik, "000001"),
                    ns.accession(cik, "000002"),
                ],
                "form": ["10-K", "25-NSE"],
                "filingDate": ["2021-02-15", "2023-06-05"],
                "reportDate": ["2020-12-31", ""],
                "acceptanceDateTime": [
                    "2021-02-15T21:00:00.000Z",
                    "2023-06-05T16:30:00.000Z",
                ],
                "primaryDocument": ["f10k.htm", "f25.htm"],
            },
            "files": [],
        },
    }
    run2 = await ref_orch.run_bundles(
        mode=IngestionMode.INCREMENTAL,
        scope=IngestionScope.SUBSET,
        as_of_date=date(2023, 6, 6),
        bundles=[make_bundle(cik=cik, submissions=submissions_v2, ticker_entries=[entry])],
        openfigi_override_results={key: res},
        force_reprocess=True,
    )
    run_ids.append(run2.run_id)
    assert run2.status == RunStatus.SUCCEEDED
    # Trailing Form 25-NSE ingested, while terminal issuer/instrument/listing were NOT resurrected!
    assert run2.metrics_json["filings_inserted"] == 1
    assert run2.metrics_json["instruments_created"] == 0
    assert run2.metrics_json["listings_created"] == 0

    async with SecurityMasterUnitOfWork(postgres) as uow:
        inst = await uow.instruments.get_by_share_class_figi(sc_figi)
        assert inst is not None and inst.status == InstrumentStatus.MERGED
        issuer = await uow.issuers.get_issuer(inst.issuer_id)
        assert issuer is not None and issuer.status == IssuerStatus.MERGED
        listings = await uow.listings.list_by_instrument(inst.instrument_id)
        assert len(listings) == 1
        assert listings[0].status == ListingStatus.DELISTED
        assert await uow.listings.get_active_ticker(listings[0].listing_id) is None

    async with postgres.connection() as conn, conn.transaction(), conn.cursor() as cur:
        await cur.execute(
            "DELETE FROM ingestion.corporate_action_event WHERE source = %s",
            (f"s5_guard_{ns.tag}",),
        )


@pytest.mark.integration
async def test_review_regressions_cycles_splices_swaps_identifiers_and_provenance(
    ingestion_env: Any,
    tmp_path: Path,
) -> None:
    """Covers review fixes: non-monotonic cycle detection, zero-gap finite splice, UUID swaps,
    delist_all_listings, identifier close by ID & add idempotency, closed-history issuer splice,
    Phase 50 reused-ticker resolution, aliased causal barriers, and per-artifact provenance.
    """
    from sw.core.ingestion.raw_store.local import LocalRawArtifactStore
    from sw.security_master.ingestion.config import IngestionSettings

    postgres, _, ns, run_ids = ingestion_env
    raw_store = LocalRawArtifactStore(tmp_path / "ca_reg_raw")
    ca_pipeline = CorporateActionsPipeline(
        postgres,
        IngestionSettings(ingestion_raw_store_dir=tmp_path / "ca_reg_raw"),
        raw_store=raw_store,
    )
    ca_svc = ca_pipeline.service
    src = f"reg_{ns.tag}"
    ex = f"R{ns.tag}"
    ex2 = f"Q{ns.tag}"

    # 1. Non-monotonic 3-hop lineage cycle: B->C (2023) and C->A (2022) must block A->B (2024)
    async with SecurityMasterUnitOfWork(postgres) as uow:
        _, inst_a, lst_a = await _seed_equity(
            uow,
            cik=ns.next_cik(),
            legal_name="Cycle A",
            exchange=ex,
            ticker=ns.ticker("CA"),
            listed_date=date(2019, 1, 2),
            cusip=f"CA{ns.tag}01",
            sedol=f"S{ns.tag}A",
        )
        _, inst_b, lst_b = await _seed_equity(
            uow,
            cik=ns.next_cik(),
            legal_name="Cycle B",
            exchange=ex,
            ticker=ns.ticker("CB"),
            listed_date=date(2019, 1, 2),
        )
        _, inst_c, _ = await _seed_equity(
            uow,
            cik=ns.next_cik(),
            legal_name="Cycle C",
            exchange=ex,
            ticker=ns.ticker("CC"),
            listed_date=date(2019, 1, 2),
        )
        await uow.lineage.create_lineage_edge(
            InstrumentLineageCreate(
                predecessor_instrument_id=inst_b.instrument_id,
                successor_instrument_id=inst_c.instrument_id,
                event_type=LineageEventType.SPINOFF,
                effective_date=date(2023, 1, 1),
            )
        )
        await uow.lineage.create_lineage_edge(
            InstrumentLineageCreate(
                predecessor_instrument_id=inst_c.instrument_id,
                successor_instrument_id=inst_a.instrument_id,
                event_type=LineageEventType.SPINOFF,
                effective_date=date(2022, 1, 1),
            )
        )

    with pytest.raises(TemporalValidationError, match="LINEAGE_CYCLE_DETECTED"):
        await ca_svc.apply_single(
            MergerEvent(
                source=src,
                external_event_id=f"nm-cyc-{ns.tag}",
                effective_date=date(2024, 1, 1),
                predecessor=InstrumentRef(instrument_id=inst_a.instrument_id),
                successor=InstrumentRef(instrument_id=inst_b.instrument_id),
                ratio=Decimal(1),
            )
        )

    # 2. Zero-gap finite splice: inserting [2020-06-01, 2021-01-01) preserves trailing segment
    t_mid = ns.ticker("MD")
    async with SecurityMasterUnitOfWork(postgres) as uow:
        orig_ticker = (await uow.listings.get_active_ticker(lst_a.listing_id))
        assert orig_ticker is not None
        await uow.listings.splice_listing_ticker(
            lst_a.listing_id,
            ListingTickerTransition(
                ticker=t_mid,
                effective_date=date(2020, 6, 1),
                valid_to=date(2021, 1, 1),
            ),
        )
        intervals = await uow.listings.list_tickers(lst_a.listing_id)
        assert len(intervals) == 3
        assert intervals[0].valid_to == date(2020, 6, 1)
        assert intervals[1].ticker == t_mid and intervals[1].valid_to == date(2021, 1, 1)
        assert intervals[2].ticker == orig_ticker.ticker and intervals[2].valid_to is None

    # 3. old_ticker validation during historical splice
    with pytest.raises(TemporalValidationError, match="Expected historical ticker"):
        await ca_svc.apply_single(
            TickerChangeEvent(
                source=src,
                external_event_id=f"bad-old-{ns.tag}",
                effective_date=date(2020, 9, 1),
                listing=ListingRef(listing_id=lst_a.listing_id),
                old_ticker="WRONG",
                new_ticker=ns.ticker("NW"),
            ),
            options=CorporateActionApplyOptions(allow_historical_splice=True),
        )

    # 4. Dynamic circular ticker swap referenced by listing_id (no exchange in payload)
    async with SecurityMasterUnitOfWork(postgres) as uow:
        t_a_now = (await uow.listings.get_active_ticker(lst_a.listing_id)).ticker  # type: ignore[union-attr]
        t_b_now = (await uow.listings.get_active_ticker(lst_b.listing_id)).ticker  # type: ignore[union-attr]

    uuid_swap = await ca_svc.replay_batch(
        [
            TickerChangeEvent(
                source=src,
                external_event_id=f"uswap-1-{ns.tag}",
                effective_date=date(2022, 5, 1),
                listing=ListingRef(listing_id=lst_a.listing_id),
                new_ticker=t_b_now,
            ),
            TickerChangeEvent(
                source=src,
                external_event_id=f"uswap-2-{ns.tag}",
                effective_date=date(2022, 5, 1),
                listing=ListingRef(listing_id=lst_b.listing_id),
                new_ticker=t_a_now,
            ),
        ]
    )
    assert uuid_swap.run_id is not None
    run_ids.append(uuid_swap.run_id)
    assert uuid_swap.status == RunStatus.SUCCEEDED
    assert uuid_swap.metrics["swap_groups_applied"] == 1

    # 5. Identifier change: cross-instrument mismatch rejected; idempotent listing add; close by ID
    with pytest.raises(DomainConstraintError):
        await ca_svc.apply_single(
            IdentifierChangeEvent(
                source=src,
                external_event_id=f"mismatch-{ns.tag}",
                effective_date=date(2022, 6, 1),
                instrument=InstrumentRef(instrument_id=inst_a.instrument_id),
                listing=ListingRef(listing_id=lst_b.listing_id),
                listing_identifiers=(
                    ListingIdentifierChangeItem(
                        identifier_type=ListingIdentifierType.RIC,
                        new_value=f"R{ns.tag}.O",
                        mode="add",
                    ),
                ),
            )
        )

    id_add_out = await ca_svc.apply_single(
        IdentifierChangeEvent(
            source=src,
            external_event_id=f"ladd-noop-{ns.tag}",
            effective_date=date(2022, 6, 1),
            listing=ListingRef(listing_id=lst_a.listing_id),
            listing_identifiers=(
                ListingIdentifierChangeItem(
                    identifier_type=ListingIdentifierType.SEDOL,
                    new_value=f"S{ns.tag}A",
                    mode="add",
                ),
            ),
        )
    )
    assert id_add_out.status == CorporateActionStatus.SKIPPED_NOOP
    assert id_add_out.changed is False

    # Add two FIGI_COMPOSITEs and close a specific one by previous_identifier_id
    async with SecurityMasterUnitOfWork(postgres) as uow:
        figi1 = await uow.security_identifiers.add_security_identifier(
            SecurityIdentifierCreate(
                instrument_id=inst_a.instrument_id,
                identifier_type=SecurityIdentifierType.FIGI_COMPOSITE,
                identifier_value=ns.figi("F1"),
                valid_from=date(2020, 1, 1),
            )
        )
        await uow.security_identifiers.add_security_identifier(
            SecurityIdentifierCreate(
                instrument_id=inst_a.instrument_id,
                identifier_type=SecurityIdentifierType.FIGI_COMPOSITE,
                identifier_value=ns.figi("F2"),
                valid_from=date(2020, 1, 1),
            )
        )
    close_by_id_out = await ca_svc.apply_single(
        IdentifierChangeEvent(
            source=src,
            external_event_id=f"close-figi-{ns.tag}",
            effective_date=date(2022, 7, 1),
            instrument=InstrumentRef(instrument_id=inst_a.instrument_id),
            security_identifiers=(
                SecurityIdentifierChangeItem(
                    identifier_type=SecurityIdentifierType.FIGI_COMPOSITE,
                    previous_identifier_id=figi1.identifier_id,
                    mode="close",
                ),
            ),
        )
    )
    assert close_by_id_out.status == CorporateActionStatus.APPLIED
    assert close_by_id_out.summary["security_identifiers"][0]["closed_value"] == figi1.identifier_value

    # 6. Exchange transfer preserve_primary=False promotes another active venue; idempotent retry
    async with SecurityMasterUnitOfWork(postgres) as uow:
        lst_a_sec, _ = await uow.listings.create_listing_with_ticker(
            ListingCreate(
                instrument_id=inst_a.instrument_id,
                exchange=ex2,
                currency="USD",
                is_primary=False,
                listed_date=date(2020, 1, 2),
            ),
            ns.ticker("A2"),
            valid_from=date(2020, 1, 2),
        )
    ex3 = f"Z{ns.tag}"
    xfer_ev = ExchangeTransferEvent(
        source=src,
        external_event_id=f"xfer-np-{ns.tag}",
        effective_date=date(2022, 8, 1),
        listing=ListingRef(listing_id=lst_a.listing_id),
        new_exchange=ex3,
        preserve_primary=False,
    )
    xfer_res = await ca_svc.apply_single(xfer_ev)
    assert xfer_res.status == CorporateActionStatus.APPLIED
    assert xfer_res.summary["is_primary"] is False
    assert xfer_res.summary["promoted_primary_listing_id"] == str(lst_a_sec.listing_id)

    # 7. Delisting with listing + delist_all_listings=True delists all venues & closes history
    dl_all = await ca_svc.apply_single(
        DelistingEvent(
            source=src,
            external_event_id=f"dl-all-{ns.tag}",
            effective_date=date(2023, 1, 15),
            listing=ListingRef(listing_id=lst_a_sec.listing_id),
            delist_all_listings=True,
            reason=DelistingReason.BANKRUPTCY,
            close_issuer_history=True,
        )
    )
    assert dl_all.status == CorporateActionStatus.APPLIED
    assert len(dl_all.summary["delisted_listing_ids"]) == 2

    # Conflicting re-delisting on already-bankrupt instrument must fail (no silent MERGER overwrite)
    with pytest.raises(TemporalValidationError, match="already delisted"):
        await ca_svc.apply_single(
            DelistingEvent(
                source=src,
                external_event_id=f"dl-conflict-{ns.tag}",
                effective_date=date(2023, 6, 1),
                instrument=InstrumentRef(instrument_id=inst_a.instrument_id),
                reason=DelistingReason.MERGER,
            )
        )

    # Historical issuer_rename splice on closed issuer_history preserves CIK/country
    hist_rename = await ca_svc.apply_single(
        IssuerRenameEvent(
            source=src,
            external_event_id=f"hist-ren-{ns.tag}",
            effective_date=date(2021, 1, 1),
            issuer=IssuerRef(issuer_id=inst_a.issuer_id),
            legal_name="Cycle A Renamed",
        ),
        options=CorporateActionApplyOptions(allow_historical_splice=True),
    )
    assert hist_rename.status == CorporateActionStatus.APPLIED
    assert hist_rename.summary["spliced"] is True
    assert hist_rename.summary["cik"] is not None

    # 8. Aliased causal barrier: fail via CUSIP -> blocks downstream event referencing instrument_id
    alias_cusip = f"AL{ns.tag}01"
    async with SecurityMasterUnitOfWork(postgres) as uow:
        _, inst_al, _ = await _seed_equity(
            uow,
            cik=ns.next_cik(),
            legal_name="Alias Corp",
            exchange=ex,
            ticker=ns.ticker("AL"),
            listed_date=date(2021, 1, 1),
            cusip=alias_cusip,
        )
    alias_cb = await ca_svc.replay_batch(
        [
            IdentifierChangeEvent(
                source=src,
                external_event_id=f"al-fail-{ns.tag}",
                effective_date=date(2020, 6, 1),  # out of order -> fails
                instrument=InstrumentRef(
                    identifier_type=SecurityIdentifierType.CUSIP,
                    identifier_value=alias_cusip,
                ),
                security_identifiers=(
                    SecurityIdentifierChangeItem(
                        identifier_type=SecurityIdentifierType.CUSIP,
                        new_value=f"AL{ns.tag}02",
                    ),
                ),
            ),
            StatusUpdateEvent(
                source=src,
                external_event_id=f"al-block-{ns.tag}",
                effective_date=date(2022, 1, 1),
                instrument=InstrumentRef(instrument_id=inst_al.instrument_id),
                instrument_status=InstrumentStatus.DELISTED,
            ),
        ]
    )
    assert alias_cb.run_id is not None
    run_ids.append(alias_cb.run_id)
    assert alias_cb.metrics["events_quarantined"] == 1
    assert alias_cb.metrics["events_causal_blocked"] == 1

    # 9. Phase 50 StatusUpdateEvent on same-day reused ticker resolves the newly active listing
    reused_t = ns.ticker("RU")
    async with SecurityMasterUnitOfWork(postgres) as uow:
        _, _, lst_old_ru = await _seed_equity(
            uow,
            cik=ns.next_cik(),
            legal_name="Old Reused",
            exchange=ex,
            ticker=reused_t,
            listed_date=date(2020, 1, 2),
        )
        _, _, lst_new_ru = await _seed_equity(
            uow,
            cik=ns.next_cik(),
            legal_name="New Reused",
            exchange=ex,
            ticker=ns.ticker("NR"),
            listed_date=date(2020, 1, 2),
        )
    reuse_p50 = await ca_svc.replay_batch(
        [
            DelistingEvent(
                source=src,
                external_event_id=f"ru-dl-{ns.tag}",
                effective_date=date(2022, 4, 1),
                listing=ListingRef(listing_id=lst_old_ru.listing_id),
                reason=DelistingReason.VOLUNTARY,
            ),
            TickerChangeEvent(
                source=src,
                external_event_id=f"ru-tc-{ns.tag}",
                effective_date=date(2022, 4, 1),
                listing=ListingRef(listing_id=lst_new_ru.listing_id),
                new_ticker=reused_t,
            ),
            StatusUpdateEvent(
                source=src,
                external_event_id=f"ru-st-{ns.tag}",
                effective_date=date(2022, 4, 1),
                listing=ListingRef(exchange=ex, ticker=reused_t),
                listing_status=ListingStatus.SUSPENDED,
            ),
        ]
    )
    assert reuse_p50.run_id is not None
    run_ids.append(reuse_p50.run_id)
    assert reuse_p50.status == RunStatus.SUCCEEDED
    async with SecurityMasterUnitOfWork(postgres) as uow:
        refreshed_new = await uow.listings.get_listing(lst_new_ru.listing_id)
        assert refreshed_new is not None and refreshed_new.status == ListingStatus.SUSPENDED

    # 10. Ledger upsert replaces (not appends) affected entities; per-artifact provenance in replay
    async with postgres.connection() as conn, conn.transaction():
        ledger = CorporateActionLedgerRepository(conn)
        r_first = await ledger.upsert_event_outcome(
            source=src,
            external_event_id=f"rep-aff-{ns.tag}",
            event_fingerprint_sha256="a" * 64,
            action_type=TickerChangeEvent.model_fields["action_type"].default,
            effective_date=date(2022, 1, 1),
            announced_date=None,
            sequence_no=0,
            status=CorporateActionStatus.QUARANTINED,
            payload_json={},
            affected_entities=(
                CorporateActionAffectedEntity(
                    entity_type=AffectedEntityType.LISTING,
                    entity_id=lst_a.listing_id,
                    role=AffectedEntityRole.TARGET,
                ),
            ),
        )
        r_second = await ledger.upsert_event_outcome(
            source=src,
            external_event_id=f"rep-aff-{ns.tag}",
            event_fingerprint_sha256="a" * 64,
            action_type=TickerChangeEvent.model_fields["action_type"].default,
            effective_date=date(2022, 1, 1),
            announced_date=None,
            sequence_no=0,
            status=CorporateActionStatus.APPLIED,
            payload_json={},
            affected_entities=(
                CorporateActionAffectedEntity(
                    entity_type=AffectedEntityType.LISTING,
                    entity_id=lst_b.listing_id,
                    role=AffectedEntityRole.TARGET,
                ),
            ),
        )
        assert r_first.event_id == r_second.event_id
        persisted_aff = await ledger.list_affected_entities(r_second.event_id)
        assert [a.entity_id for a in persisted_aff] == [lst_b.listing_id]

    # Per-artifact provenance across 2 distinct archived files
    prov_src = f"prov_{ns.tag}"
    f1 = tmp_path / f"p1_{ns.tag}.json"
    f2 = tmp_path / f"p2_{ns.tag}.json"
    t_p1 = ns.ticker("P1")
    t_p2 = ns.ticker("P2")
    async with SecurityMasterUnitOfWork(postgres) as uow:
        _, _, lst_p1 = await _seed_equity(
            uow,
            cik=ns.next_cik(),
            legal_name="Prov 1",
            exchange=ex,
            ticker=t_p1,
            listed_date=date(2020, 1, 2),
        )
        _, _, lst_p2 = await _seed_equity(
            uow,
            cik=ns.next_cik(),
            legal_name="Prov 2",
            exchange=ex,
            ticker=t_p2,
            listed_date=date(2020, 1, 2),
        )
    f1.write_text(
        json.dumps(
            [
                {
                    "action_type": "ticker_change",
                    "source": prov_src,
                    "external_event_id": f"pv1-{ns.tag}",
                    "effective_date": "2021-02-01",
                    "listing": {"listing_id": str(lst_p1.listing_id)},
                    "new_ticker": ns.ticker("N1"),
                }
            ]
        ),
        encoding="utf-8",
    )
    f2.write_text(
        json.dumps(
            [
                {
                    "action_type": "ticker_change",
                    "source": prov_src,
                    "external_event_id": f"pv2-{ns.tag}",
                    "effective_date": "2021-03-01",
                    "listing": {"listing_id": str(lst_p2.listing_id)},
                    "new_ticker": ns.ticker("N2"),
                }
            ]
        ),
        encoding="utf-8",
    )
    s1 = await ca_pipeline.apply_file(f1)
    s2 = await ca_pipeline.apply_file(f2)
    assert s1.run_id and s2.run_id
    run_ids.extend([s1.run_id, s2.run_id])

    # Clear ledger rows and replay both artifacts from raw_store; verify distinct raw_artifact_ids
    async with postgres.connection() as conn, conn.transaction(), conn.cursor() as cur:
        await cur.execute(
            "DELETE FROM ingestion.corporate_action_event WHERE source = %s",
            (prov_src,),
        )
    # Revert tickers so replay actually applies fresh rows
    async with SecurityMasterUnitOfWork(postgres) as uow, uow.connection.cursor() as cur:
            await cur.execute(
                "DELETE FROM reference.listing_ticker WHERE listing_id = ANY(%s::uuid[]) AND valid_from > %s",
                ([lst_p1.listing_id, lst_p2.listing_id], date(2020, 1, 2)),
            )
            await cur.execute(
                "UPDATE reference.listing_ticker SET valid_to = NULL WHERE listing_id = ANY(%s::uuid[])",
                ([lst_p1.listing_id, lst_p2.listing_id],),
            )
    rp_prov = await ca_pipeline.replay_from_raw_store(source=prov_src)
    assert rp_prov.run_id is not None
    run_ids.append(rp_prov.run_id)
    assert rp_prov.status == RunStatus.SUCCEEDED
    async with postgres.connection() as conn:
        prov_events = await CorporateActionLedgerRepository(conn).list_events(source=prov_src)
    assert len(prov_events) == 2
    assert prov_events[0].raw_artifact_id is not None
    assert prov_events[1].raw_artifact_id is not None
    assert prov_events[0].raw_artifact_id != prov_events[1].raw_artifact_id
