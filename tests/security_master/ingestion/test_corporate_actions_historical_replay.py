"""Tier 4 End-to-End Historical Replay Acceptance Suite (Story 6 'Done when' proof).

Replays a realistic multi-year (2018-2025) corporate action corpus—issuer renames, ticker changes,
CUSIP/ISIN changes, spin-offs, exchange transfers, stock-for-stock multi-hop mergers, same-day
ticker reuse, same-day circular ticker swaps, cash-out acquisitions, bankruptcies, share-class
conversions, and is_primary/status maintenance—and verifies exact point-in-time accuracy across
ResolutionService, LineageService, and UniverseService, plus 100% idempotent & deterministic replay.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Any
from uuid import UUID

import pytest

from sw.core.audit.enums import RunStatus
from sw.security_master.domain.enums import (
    DelistingReason,
    InstrumentStatus,
    IssuerStatus,
    ListingStatus,
    SecurityIdentifierType,
    SecurityType,
    UniverseGrain,
)
from sw.security_master.domain.models import (
    AcquisitionEvent,
    BankruptcyEvent,
    ConversionEvent,
    ExchangeTransferEvent,
    IdentifierChangeEvent,
    InstrumentCreate,
    InstrumentRef,
    IssuerHistoryInput,
    IssuerRef,
    IssuerRenameEvent,
    ListingCreate,
    ListingRef,
    MergerEvent,
    NewIssuerSpec,
    NewListingSpec,
    NewSecurityIdentifierSpec,
    PrimaryUpdateEvent,
    SecurityIdentifierChangeItem,
    SecurityIdentifierCreate,
    SpinoffEvent,
    SuccessorEntitySpec,
    TickerChangeEvent,
)
from sw.security_master.ingestion.corporate_actions import CorporateActionReplayOrchestrator
from sw.security_master.persistence.unit_of_work import SecurityMasterUnitOfWork
from sw.security_master.services import (
    LineageService,
    ResolutionService,
    UniverseFilter,
    UniverseService,
)


async def _seed_and_replay_historical_scenario(
    postgres: Any,
    ns: Any,
    run_ids: list[Any],
    *,
    tag_suffix: str,
) -> dict[str, Any]:
    """Seed 6 issuers in 2018, replay an unordered multi-year corpus, and return IDs & snapshots."""
    ex_nyse = f"N{ns.tag}{tag_suffix}"
    ex_nasdaq = f"Q{ns.tag}{tag_suffix}"
    src = f"hist_replay_{ns.tag}_{tag_suffix}"

    # Issuers & initial natural keys (2018-01-02)
    cik_tech = ns.next_cik()
    cik_ind = ns.next_cik()
    cik_tgt_a = ns.next_cik()
    cik_acq_b = ns.next_cik()
    cik_cash_c = ns.next_cik()
    cik_bk_d = ns.next_cik()
    cik_mega = ns.next_cik()
    cik_spin = ns.next_cik()
    cik_reuser = ns.next_cik()

    t_fb = f"FB{tag_suffix}"
    t_meta = f"MT{tag_suffix}"
    t_ind = f"IN{tag_suffix}"
    t_tgta = f"TA{tag_suffix}"
    t_acqb = f"AB{tag_suffix}"
    t_acqb_b = f"BB{tag_suffix}"
    t_cashc = f"CC{tag_suffix}"
    t_bkd = f"BD{tag_suffix}"
    t_mega = f"MG{tag_suffix}"
    t_spin = f"SP{tag_suffix}"
    t_reuser_old = f"RO{tag_suffix}"

    cusip_fb_old = f"303{ns.tag[:4]}{tag_suffix}1"
    cusip_fb_new = f"303{ns.tag[:4]}{tag_suffix}2"
    isin_fb_old = f"US303{ns.tag[:4]}{tag_suffix}1"
    isin_fb_new = f"US303{ns.tag[:4]}{tag_suffix}2"
    cusip_tgta = f"888{ns.tag[:4]}{tag_suffix}1"
    cusip_spin = f"777{ns.tag[:4]}{tag_suffix}1"

    d0 = date(2018, 1, 2)

    async def _mk(
        uow: SecurityMasterUnitOfWork,
        cik: str,
        name: str,
        ex: str,
        ticker: str,
        *,
        cusip: str | None = None,
        isin: str | None = None,
        share_class: str | None = None,
    ) -> tuple[UUID, UUID, UUID]:
        iss, _ = await uow.issuers.create_issuer_with_history(
            IssuerHistoryInput(legal_name=name, cik=cik, country="US", valid_from=d0)
        )
        inst = await uow.instruments.create_instrument(
            InstrumentCreate(
                issuer_id=iss.issuer_id,
                security_type=SecurityType.COMMON_STOCK,
                share_class=share_class,
                is_primary=True,
            )
        )
        if cusip:
            await uow.security_identifiers.add_security_identifier(
                SecurityIdentifierCreate(
                    instrument_id=inst.instrument_id,
                    identifier_type=SecurityIdentifierType.CUSIP,
                    identifier_value=cusip,
                    valid_from=d0,
                )
            )
        if isin:
            await uow.security_identifiers.add_security_identifier(
                SecurityIdentifierCreate(
                    instrument_id=inst.instrument_id,
                    identifier_type=SecurityIdentifierType.ISIN,
                    identifier_value=isin,
                    valid_from=d0,
                )
            )
        lst, _ = await uow.listings.create_listing_with_ticker(
            ListingCreate(
                instrument_id=inst.instrument_id,
                exchange=ex,
                currency="USD",
                is_primary=True,
                listed_date=d0,
            ),
            ticker,
            valid_from=d0,
        )
        return iss.issuer_id, inst.instrument_id, lst.listing_id

    async with SecurityMasterUnitOfWork(postgres) as uow:
        _, tech_inst, tech_lst = await _mk(
            uow,
            cik_tech,
            "Legacy Social Inc.",
            ex_nasdaq,
            t_fb,
            cusip=cusip_fb_old,
            isin=isin_fb_old,
        )
        _, ind_inst, ind_lst = await _mk(
            uow, cik_ind, "Industrial Holdings", ex_nyse, t_ind
        )
        tgta_iss, tgta_inst, tgta_lst = await _mk(
            uow, cik_tgt_a, "Target Alpha Corp", ex_nasdaq, t_tgta, cusip=cusip_tgta
        )
        acqb_iss, acqb_inst, _ = await _mk(
            uow, cik_acq_b, "Acquirer Beta Corp", ex_nyse, t_acqb, share_class="Class A"
        )
        # Dual-class secondary share on Acquirer Beta
        acqb_b_inst = await uow.instruments.create_instrument(
            InstrumentCreate(
                issuer_id=acqb_iss,
                security_type=SecurityType.COMMON_STOCK,
                share_class="Class B",
                is_primary=False,
            )
        )
        await uow.listings.create_listing_with_ticker(
            ListingCreate(
                instrument_id=acqb_b_inst.instrument_id,
                exchange=ex_nyse,
                currency="USD",
                is_primary=True,
                listed_date=d0,
            ),
            t_acqb_b,
            valid_from=d0,
        )
        _, cashc_inst, _ = await _mk(
            uow, cik_cash_c, "CashOut Gamma LLC", ex_nasdaq, t_cashc
        )
        bkd_iss, bkd_inst, _ = await _mk(
            uow, cik_bk_d, "Distressed Delta Inc", ex_nyse, t_bkd
        )
        _, mega_inst, _ = await _mk(
            uow, cik_mega, "MegaCorp Global", ex_nyse, t_mega
        )
        _, reuser_inst, reuser_lst = await _mk(
            uow, cik_reuser, "Reuser Tech Corp", ex_nasdaq, t_reuser_old
        )

    # Deliberately supply events OUT OF CHRONOLOGICAL ORDER to prove deterministic planner sorting!
    historical_events = [
        # 2024-02-01: 2nd-hop merger: Acquirer Beta -> MegaCorp (0.5x), plus Class B conversion
        MergerEvent(
            source=src,
            external_event_id="evt-09-hop2-merger",
            effective_date=date(2024, 2, 1),
            predecessor=InstrumentRef(instrument_id=acqb_inst),
            successor=InstrumentRef(instrument_id=mega_inst),
            ratio=Decimal("0.5"),
            notes="MegaCorp acquires Acquirer Beta",
        ),
        ConversionEvent(
            source=src,
            external_event_id="evt-08-classb-conv",
            effective_date=date(2023, 10, 1),
            predecessor=InstrumentRef(instrument_id=acqb_b_inst.instrument_id),
            successor=InstrumentRef(instrument_id=acqb_inst),
            ratio=Decimal(1),
            terminates_predecessor=True,
            promote_successor_primary=True,
        ),
        # 2023-06-15: Cash-out acquisition of Gamma + Bankruptcy of Delta
        AcquisitionEvent(
            source=src,
            external_event_id="evt-06-cashout",
            effective_date=date(2023, 6, 15),
            predecessor=InstrumentRef(instrument_id=cashc_inst),
            successor=None,
            notes="Cash acquisition at $54.20/share",
        ),
        BankruptcyEvent(
            source=src,
            external_event_id="evt-07-bankruptcy",
            effective_date=date(2023, 6, 15),
            predecessor=InstrumentRef(instrument_id=bkd_inst),
            successor=None,
            notes="Chapter 7 bankruptcy liquidation",
        ),
        # 2022-11-14: Same-day circular ticker swap on ex_nasdaq: Tech (t_meta) <-> Reuser (t_tgta)
        TickerChangeEvent(
            source=src,
            external_event_id="evt-05b-swap-reuser",
            effective_date=date(2022, 11, 14),
            listing=ListingRef(exchange=ex_nasdaq, ticker=t_tgta),
            new_ticker=t_meta,
        ),
        TickerChangeEvent(
            source=src,
            external_event_id="evt-05a-swap-tech",
            effective_date=date(2022, 11, 14),
            listing=ListingRef(exchange=ex_nasdaq, ticker=t_meta),
            new_ticker=t_tgta,
        ),
        # 2022-04-01: Same-day ticker reuse! Reuser claims t_tgta freed by Target Alpha's merger!
        TickerChangeEvent(
            source=src,
            external_event_id="evt-04b-reuse-tgta",
            effective_date=date(2022, 4, 1),
            listing=ListingRef(exchange=ex_nasdaq, ticker=t_reuser_old),
            new_ticker=t_tgta,
        ),
        MergerEvent(
            source=src,
            external_event_id="evt-04a-merger-alpha-beta",
            effective_date=date(2022, 4, 1),
            predecessor=InstrumentRef(
                identifier_type=SecurityIdentifierType.CUSIP,
                identifier_value=cusip_tgta,
            ),
            successor=InstrumentRef(instrument_id=acqb_inst),
            ratio=Decimal("0.75"),
            notes="Acquirer Beta acquires Target Alpha (0.75 shares)",
        ),
        # 2021-09-01: Exchange transfer of Industrial Holdings (ex_nyse -> ex_nasdaq)
        ExchangeTransferEvent(
            source=src,
            external_event_id="evt-03-exchange-transfer",
            effective_date=date(2021, 9, 1),
            listing=ListingRef(exchange=ex_nyse, ticker=t_ind),
            new_exchange=ex_nasdaq,
        ),
        # 2021-05-03: Spin-off of SpunSub from Industrial Holdings (0.25x)
        SpinoffEvent(
            source=src,
            external_event_id="evt-02-spinoff",
            effective_date=date(2021, 5, 3),
            parent=InstrumentRef(instrument_id=ind_inst),
            child_spec=SuccessorEntitySpec(
                new_issuer=NewIssuerSpec(
                    legal_name="SpunSub Manufacturing",
                    cik=cik_spin,
                    country="US",
                ),
                security_identifiers=(
                    NewSecurityIdentifierSpec(
                        identifier_type=SecurityIdentifierType.CUSIP,
                        identifier_value=cusip_spin,
                    ),
                ),
                listings=(
                    NewListingSpec(
                        exchange=ex_nyse,
                        currency="USD",
                        ticker=t_spin,
                        is_primary=True,
                    ),
                ),
            ),
            ratio=Decimal("0.25"),
        ),
        # 2020-03-16: Issuer rename + ticker change + CUSIP & ISIN rollover on Tech Co
        IdentifierChangeEvent(
            source=src,
            external_event_id="evt-01c-tech-cusip-isin",
            effective_date=date(2020, 3, 16),
            instrument=InstrumentRef(
                identifier_type=SecurityIdentifierType.CUSIP,
                identifier_value=cusip_fb_old,
            ),
            security_identifiers=(
                SecurityIdentifierChangeItem(
                    identifier_type=SecurityIdentifierType.CUSIP,
                    new_value=cusip_fb_new,
                ),
                SecurityIdentifierChangeItem(
                    identifier_type=SecurityIdentifierType.ISIN,
                    new_value=isin_fb_new,
                ),
            ),
        ),
        TickerChangeEvent(
            source=src,
            external_event_id="evt-01b-tech-ticker",
            effective_date=date(2020, 3, 16),
            listing=ListingRef(exchange=ex_nasdaq, ticker=t_fb),
            new_ticker=t_meta,
        ),
        IssuerRenameEvent(
            source=src,
            external_event_id="evt-01a-tech-rename",
            effective_date=date(2020, 3, 16),
            issuer=IssuerRef(cik=cik_tech),
            legal_name="Meta Platforms Synthetic",
        ),
        # 2024-02-01: Ensure MegaCorp stays primary (explicit idempotent primary_update)
        PrimaryUpdateEvent(
            source=src,
            external_event_id="evt-10-mega-primary",
            effective_date=date(2024, 2, 1),
            instrument=InstrumentRef(instrument_id=mega_inst),
        ),
    ]

    ca_orch = CorporateActionReplayOrchestrator(postgres)
    summary1 = await ca_orch.replay_events(historical_events)
    assert summary1.run_id is not None
    run_ids.append(summary1.run_id)
    assert summary1.status == RunStatus.SUCCEEDED
    assert summary1.metrics["events_quarantined"] == 0
    assert summary1.metrics["events_causal_blocked"] == 0
    assert summary1.metrics["swap_groups_applied"] == 1
    assert summary1.metrics["lineage_edges_created"] == 6

    # Idempotency check: replaying exact same corpus a 2nd time produces 0 mutations!
    summary2 = await ca_orch.replay_events(historical_events)
    assert summary2.run_id is not None
    run_ids.append(summary2.run_id)
    assert summary2.status == RunStatus.SUCCEEDED
    assert summary2.metrics["events_applied"] == 0
    assert summary2.metrics["events_skipped_noop"] == len(historical_events)

    return {
        "ex_nyse": ex_nyse,
        "ex_nasdaq": ex_nasdaq,
        "t_fb": t_fb,
        "t_meta": t_meta,
        "t_ind": t_ind,
        "t_tgta": t_tgta,
        "t_spin": t_spin,
        "cusip_fb_old": cusip_fb_old,
        "cusip_fb_new": cusip_fb_new,
        "isin_fb_old": isin_fb_old,
        "isin_fb_new": isin_fb_new,
        "cusip_tgta": cusip_tgta,
        "cusip_spin": cusip_spin,
        "tech_inst": tech_inst,
        "ind_inst": ind_inst,
        "tgta_inst": tgta_inst,
        "tgta_lst": tgta_lst,
        "acqb_inst": acqb_inst,
        "acqb_b_inst": acqb_b_inst.instrument_id,
        "cashc_inst": cashc_inst,
        "bkd_inst": bkd_inst,
        "mega_inst": mega_inst,
        "reuser_inst": reuser_inst,
        "reuser_lst": reuser_lst,
        "tech_lst": tech_lst,
        "tgta_iss": tgta_iss,
        "bkd_iss": bkd_iss,
        "acqb_iss": acqb_iss,
        "ind_lst": ind_lst,
    }


@pytest.mark.integration
async def test_historical_corporate_actions_replay_produces_accurate_pit_security_master(
    ingestion_env: Any,
) -> None:
    postgres, _, ns, run_ids = ingestion_env
    ctx = await _seed_and_replay_historical_scenario(postgres, ns, run_ids, tag_suffix="A")

    res_svc = ResolutionService(postgres)
    lin_svc = LineageService(postgres)
    uni_svc = UniverseService(postgres)
    exchanges = (ctx["ex_nyse"], ctx["ex_nasdaq"])

    # 1. Pre- vs post-rename + ticker + CUSIP + ISIN transition (2020-03-16)
    pre_tech = await res_svc.resolve_ticker(ctx["t_fb"], date(2020, 3, 15), exchange=ctx["ex_nasdaq"])
    post_tech = await res_svc.resolve_ticker(ctx["t_meta"], date(2020, 3, 16), exchange=ctx["ex_nasdaq"])
    assert pre_tech is not None and post_tech is not None
    assert pre_tech.instrument_id == ctx["tech_inst"] == post_tech.instrument_id
    assert pre_tech.legal_name == "Legacy Social Inc."
    assert post_tech.legal_name == "Meta Platforms Synthetic"
    assert (await res_svc.resolve_identifier("CUSIP", ctx["cusip_fb_old"], date(2020, 3, 15))).instrument_id == ctx["tech_inst"]  # type: ignore[union-attr]
    assert await res_svc.resolve_identifier("CUSIP", ctx["cusip_fb_old"], date(2020, 3, 16)) is None
    assert (await res_svc.resolve_identifier("CUSIP", ctx["cusip_fb_new"], date(2020, 3, 16))).instrument_id == ctx["tech_inst"]  # type: ignore[union-attr]
    assert (await res_svc.resolve_identifier("ISIN", ctx["isin_fb_new"], date(2020, 3, 16))).instrument_id == ctx["tech_inst"]  # type: ignore[union-attr]

    # 2. Spin-off (2021-05-03): parent remains active alongside child with 0.25x ratio
    spin_resolved = await res_svc.resolve_identifier("CUSIP", ctx["cusip_spin"], date(2021, 5, 3))
    assert spin_resolved is not None
    assert await res_svc.resolve_identifier("CUSIP", ctx["cusip_spin"], date(2021, 5, 2)) is None
    eff_ind = await lin_svc.resolve_effective_instruments(ctx["ind_inst"], as_of_date=date(2021, 6, 1))
    assert {o.instrument_id: o.cumulative_ratio for o in eff_ind} == {
        ctx["ind_inst"]: Decimal(1),
        spin_resolved.instrument_id: Decimal("0.25"),
    }

    # 3. Exchange transfer (2021-09-01): same instrument moves ex_nyse -> ex_nasdaq without lineage edge
    pre_xfer = await res_svc.resolve_ticker(ctx["t_ind"], date(2021, 8, 31), exchange=ctx["ex_nyse"])
    post_xfer = await res_svc.resolve_ticker(ctx["t_ind"], date(2021, 9, 1), exchange=ctx["ex_nasdaq"])
    assert pre_xfer is not None and post_xfer is not None
    assert pre_xfer.instrument_id == post_xfer.instrument_id == ctx["ind_inst"]
    assert await res_svc.resolve_ticker(ctx["t_ind"], date(2021, 9, 1), exchange=ctx["ex_nyse"]) is None

    # 4. Same-day merger & ticker reuse (2022-04-01)
    pre_reuse = await res_svc.resolve_ticker(ctx["t_tgta"], date(2022, 3, 31), exchange=ctx["ex_nasdaq"])
    post_reuse = await res_svc.resolve_ticker(ctx["t_tgta"], date(2022, 4, 1), exchange=ctx["ex_nasdaq"])
    assert pre_reuse is not None and pre_reuse.instrument_id == ctx["tgta_inst"]
    assert post_reuse is not None and post_reuse.instrument_id == ctx["reuser_inst"]
    # Target Alpha's CUSIP closed on merger effective date
    assert await res_svc.resolve_identifier("CUSIP", ctx["cusip_tgta"], date(2022, 3, 31)) is not None
    assert await res_svc.resolve_identifier("CUSIP", ctx["cusip_tgta"], date(2022, 4, 1)) is None

    # 5. Same-day circular swap (2022-11-14): Tech (t_meta) <-> Reuser (t_tgta)
    assert (await res_svc.resolve_ticker(ctx["t_meta"], date(2022, 11, 13), exchange=ctx["ex_nasdaq"])).instrument_id == ctx["tech_inst"]  # type: ignore[union-attr]
    assert (await res_svc.resolve_ticker(ctx["t_tgta"], date(2022, 11, 14), exchange=ctx["ex_nasdaq"])).instrument_id == ctx["tech_inst"]  # type: ignore[union-attr]
    assert (await res_svc.resolve_ticker(ctx["t_meta"], date(2022, 11, 14), exchange=ctx["ex_nasdaq"])).instrument_id == ctx["reuser_inst"]  # type: ignore[union-attr]

    # 6. Cash-out acquisition & bankruptcy (2023-06-15): liquidated outcomes
    eff_cash = await lin_svc.resolve_effective_instruments(ctx["cashc_inst"], as_of_date=date(2023, 7, 1))
    assert len(eff_cash) == 1 and eff_cash[0].is_liquidated is True and eff_cash[0].instrument_id is None
    eff_bk = await lin_svc.resolve_effective_instruments(ctx["bkd_inst"], as_of_date=date(2023, 7, 1))
    assert len(eff_bk) == 1 and eff_bk[0].is_liquidated is True and eff_bk[0].instrument_id is None

    # 7. Multi-hop lineage chain: Target Alpha -> Acquirer Beta (0.75) -> MegaCorp (0.5) = 0.375!
    eff_hop1 = await lin_svc.resolve_effective_instruments(ctx["tgta_inst"], as_of_date=date(2023, 1, 1))
    assert len(eff_hop1) == 1
    assert eff_hop1[0].instrument_id == ctx["acqb_inst"]
    assert eff_hop1[0].cumulative_ratio == Decimal("0.75")

    eff_hop2 = await lin_svc.resolve_effective_instruments(ctx["tgta_inst"], as_of_date=date(2024, 6, 1))
    assert len(eff_hop2) == 1
    assert eff_hop2[0].instrument_id == ctx["mega_inst"]
    assert eff_hop2[0].cumulative_ratio == Decimal("0.375")

    # Class B -> Class A (1.0) -> MegaCorp (0.5) = 0.5!
    eff_classb = await lin_svc.resolve_effective_instruments(ctx["acqb_b_inst"], as_of_date=date(2024, 6, 1))
    assert len(eff_classb) == 1
    assert eff_classb[0].instrument_id == ctx["mega_inst"]
    assert eff_classb[0].cumulative_ratio == Decimal("0.5")

    # 8. Survivorship-bias-free UniverseService snapshots & diffs across historical dates
    u_2019 = await uni_svc.get_active_universe(
        date(2019, 6, 1),
        UniverseFilter(exchanges=exchanges, grain=UniverseGrain.INSTRUMENT),
    )
    # 9 instruments existed in 2019 (including Acquirer Beta Class B), BEFORE 2021 spin-off
    assert len(u_2019.members) == 9
    assert {m.instrument_id for m in u_2019.members} >= {
        ctx["tgta_inst"],
        ctx["cashc_inst"],
        ctx["bkd_inst"],
    }

    u_2024 = await uni_svc.get_active_universe(
        date(2024, 6, 1),
        UniverseFilter(exchanges=exchanges, grain=UniverseGrain.INSTRUMENT),
    )
    # Surviving in 2024: Tech, Industrial, SpunSub, MegaCorp, Reuser = 5 active instruments
    assert {m.instrument_id for m in u_2024.members} == {
        ctx["tech_inst"],
        ctx["ind_inst"],
        spin_resolved.instrument_id,
        ctx["mega_inst"],
        ctx["reuser_inst"],
    }

    # Universe diff across 2022-03-31 -> 2023-07-01 captures merger, cash-out, and bankruptcy exits
    diff = await uni_svc.diff_universe(
        date(2022, 3, 31),
        date(2023, 7, 1),
        UniverseFilter(exchanges=exchanges, grain=UniverseGrain.LISTING),
    )
    exit_reasons = {ex.member.instrument_id: ex.delisting_reason for ex in diff.removed}
    assert exit_reasons[ctx["tgta_inst"]] == DelistingReason.MERGER
    assert exit_reasons[ctx["cashc_inst"]] == DelistingReason.MERGER
    assert exit_reasons[ctx["bkd_inst"]] == DelistingReason.BANKRUPTCY

    # Zero look-ahead bias in range query ending BEFORE 2023-06-15 bankruptcy
    range_2022 = await uni_svc.get_universe_over_range(
        date(2022, 1, 1),
        date(2022, 12, 31),
        UniverseFilter(exchanges=exchanges, grain=UniverseGrain.LISTING),
    )
    bk_range_row = next(r for r in range_2022 if r.instrument_id == ctx["bkd_inst"])
    assert bk_range_row.delisted_date is None
    assert bk_range_row.delisting_reason is None

    # 9. Determinism check: replay identical scenario on a clean parallel namespace and compare PIT counts
    ctx_b = await _seed_and_replay_historical_scenario(postgres, ns, run_ids, tag_suffix="B")
    exchanges_b = (ctx_b["ex_nyse"], ctx_b["ex_nasdaq"])
    for checkpoint in (
        date(2019, 6, 1),
        date(2020, 4, 1),
        date(2021, 6, 1),
        date(2022, 5, 1),
        date(2023, 7, 1),
        date(2024, 6, 1),
    ):
        snap_a = await uni_svc.get_active_universe(
            checkpoint,
            UniverseFilter(exchanges=exchanges, grain=UniverseGrain.INSTRUMENT),
        )
        snap_b = await uni_svc.get_active_universe(
            checkpoint,
            UniverseFilter(exchanges=exchanges_b, grain=UniverseGrain.INSTRUMENT),
        )
        assert len(snap_a.members) == len(snap_b.members)
        assert sorted(m.legal_name or "" for m in snap_a.members) == sorted(
            m.legal_name or "" for m in snap_b.members
        )

    # Final terminal statuses reflect latest state cleanly
    async with SecurityMasterUnitOfWork(postgres) as uow:
        assert (await uow.issuers.get_issuer(ctx["tgta_iss"])).status == IssuerStatus.MERGED  # type: ignore[union-attr]
        assert (await uow.issuers.get_issuer(ctx["bkd_iss"])).status == IssuerStatus.BANKRUPT  # type: ignore[union-attr]
        assert (await uow.issuers.get_issuer(ctx["acqb_iss"])).status == IssuerStatus.MERGED  # type: ignore[union-attr]
        assert (await uow.instruments.get_instrument(ctx["acqb_inst"])).status == InstrumentStatus.MERGED  # type: ignore[union-attr]
        assert (await uow.listings.get_listing(ctx["ind_lst"])).status == ListingStatus.DELISTED  # type: ignore[union-attr]
