"""Integration tests for LineageService (M&A chains, spin-offs, bankruptcies, cycles)."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from uuid import UUID, uuid4

import pytest

from sw.security_master.domain.enums import LineageDirection, LineageEventType, SecurityType
from sw.security_master.domain.exceptions import EntityNotFoundError
from sw.security_master.domain.models import InstrumentCreate, InstrumentLineageCreate
from sw.security_master.domain.repositories.unit_of_work import SecurityMasterUnitOfWork
from sw.security_master.services import LineageService


async def _make_instrument(uow: SecurityMasterUnitOfWork) -> UUID:
    issuer = await uow.issuers.create_issuer()
    inst = await uow.instruments.create_instrument(
        InstrumentCreate(issuer_id=issuer.issuer_id, security_type=SecurityType.COMMON_STOCK)
    )
    return inst.instrument_id


async def test_multi_hop_ma_chain_forward_backward_bidirectional_and_pit_cutoffs(
    uow: SecurityMasterUnitOfWork,
    lineage_svc: LineageService,
) -> None:
    inst_a = await _make_instrument(uow)
    inst_b = await _make_instrument(uow)
    inst_c = await _make_instrument(uow)

    e1 = await uow.lineage.create_lineage_edge(
        InstrumentLineageCreate(
            predecessor_instrument_id=inst_a,
            successor_instrument_id=inst_b,
            event_type=LineageEventType.ACQUISITION,
            effective_date=date(2019, 3, 1),
            ratio=Decimal("0.5"),
        )
    )
    e2 = await uow.lineage.create_lineage_edge(
        InstrumentLineageCreate(
            predecessor_instrument_id=inst_b,
            successor_instrument_id=inst_c,
            event_type=LineageEventType.MERGER,
            effective_date=date(2022, 8, 15),
            ratio=Decimal("2.0"),
        )
    )

    # Before any corporate action
    g_2018 = await lineage_svc.traverse(inst_a, as_of_date=date(2018, 12, 31))
    assert g_2018.edges == ()
    assert set(g_2018.nodes) == {inst_a}
    eff_2018 = await lineage_svc.resolve_effective_instruments(inst_a, as_of_date=date(2018, 12, 31))
    assert [(o.instrument_id, o.cumulative_ratio) for o in eff_2018] == [(inst_a, Decimal(1))]

    # Between hop 1 and hop 2 -> stops at B with ratio 0.5
    paths_2020 = await lineage_svc.get_lineage_paths(inst_a, as_of_date=date(2020, 1, 1))
    assert len(paths_2020) == 1
    assert [e.lineage_id for e in paths_2020[0].edges] == [e1.lineage_id]
    assert paths_2020[0].terminal_instrument_id == inst_b
    assert paths_2020[0].cumulative_ratio == Decimal("0.5")

    eff_2020 = await lineage_svc.resolve_effective_instruments(inst_a, as_of_date=date(2020, 1, 1))
    assert [(o.instrument_id, o.cumulative_ratio) for o in eff_2020] == [(inst_b, Decimal("0.5"))]

    # After both hops -> reaches C with cumulative ratio 0.5 * 2.0 = 1.0
    paths_2023 = await lineage_svc.get_lineage_paths(inst_a, as_of_date=date(2023, 1, 1))
    assert len(paths_2023) == 1
    assert [e.lineage_id for e in paths_2023[0].edges] == [e1.lineage_id, e2.lineage_id]
    assert paths_2023[0].terminal_instrument_id == inst_c
    assert paths_2023[0].cumulative_ratio == Decimal("1.00")

    eff_2023 = await lineage_svc.resolve_effective_instruments(inst_a, as_of_date=date(2023, 1, 1))
    assert [(o.instrument_id, o.cumulative_ratio) for o in eff_2023] == [(inst_c, Decimal("1.00"))]

    # Backward traversal from C -> walks e2 then e1 back to A
    back_paths = await lineage_svc.get_lineage_paths(
        inst_c,
        direction=LineageDirection.BACKWARD,
        as_of_date=date(2023, 1, 1),
    )
    assert len(back_paths) == 1
    assert [e.lineage_id for e in back_paths[0].edges] == [e2.lineage_id, e1.lineage_id]
    assert back_paths[0].terminal_instrument_id == inst_a
    assert back_paths[0].cumulative_ratio == Decimal("1.00")

    # Bidirectional traversal from middle node B
    both_graph = await lineage_svc.traverse(inst_b, direction=LineageDirection.BOTH)
    assert [e.lineage_id for e in both_graph.edges] == [e1.lineage_id, e2.lineage_id]
    assert set(both_graph.nodes) == {inst_a, inst_b, inst_c}


async def test_converging_merger_backward_traversal(
    uow: SecurityMasterUnitOfWork,
    lineage_svc: LineageService,
) -> None:
    inst_a = await _make_instrument(uow)
    inst_b = await _make_instrument(uow)
    inst_c = await _make_instrument(uow)

    await uow.lineage.create_lineage_edge(
        InstrumentLineageCreate(
            predecessor_instrument_id=inst_a,
            successor_instrument_id=inst_c,
            event_type=LineageEventType.MERGER,
            effective_date=date(2021, 6, 1),
            ratio=Decimal("1.0"),
        )
    )
    await uow.lineage.create_lineage_edge(
        InstrumentLineageCreate(
            predecessor_instrument_id=inst_b,
            successor_instrument_id=inst_c,
            event_type=LineageEventType.MERGER,
            effective_date=date(2021, 6, 1),
            ratio=Decimal("0.75"),
        )
    )

    back_paths = await lineage_svc.get_lineage_paths(inst_c, direction=LineageDirection.BACKWARD)
    assert {p.terminal_instrument_id for p in back_paths} == {inst_a, inst_b}


async def test_spinoff_parent_survival_nested_spinoff_and_subsequent_merger(
    uow: SecurityMasterUnitOfWork,
    lineage_svc: LineageService,
) -> None:
    parent = await _make_instrument(uow)
    spinco = await _make_instrument(uow)
    grand_spinco = await _make_instrument(uow)
    acquirer = await _make_instrument(uow)

    # Parent spins off SpinCo (0.25) in 2020
    await uow.lineage.create_lineage_edge(
        InstrumentLineageCreate(
            predecessor_instrument_id=parent,
            successor_instrument_id=spinco,
            event_type=LineageEventType.SPINOFF,
            effective_date=date(2020, 5, 1),
            ratio=Decimal("0.25"),
        )
    )
    # SpinCo spins off GrandSpinCo (0.5) in 2022
    await uow.lineage.create_lineage_edge(
        InstrumentLineageCreate(
            predecessor_instrument_id=spinco,
            successor_instrument_id=grand_spinco,
            event_type=LineageEventType.SPINOFF,
            effective_date=date(2022, 1, 10),
            ratio=Decimal("0.5"),
        )
    )
    # Parent is acquired by Acquirer (1.5) in 2023
    await uow.lineage.create_lineage_edge(
        InstrumentLineageCreate(
            predecessor_instrument_id=parent,
            successor_instrument_id=acquirer,
            event_type=LineageEventType.MERGER,
            effective_date=date(2023, 7, 15),
            ratio=Decimal("1.5"),
        )
    )

    # In 2021: parent survives (1) alongside SpinCo (0.25)
    eff_2021 = await lineage_svc.resolve_effective_instruments(parent, as_of_date=date(2021, 1, 1))
    assert {o.instrument_id: o.cumulative_ratio for o in eff_2021} == {
        parent: Decimal(1),
        spinco: Decimal("0.25"),
    }

    # In 2022: parent (1), SpinCo (0.25), and GrandSpinCo (0.125)
    eff_2022 = await lineage_svc.resolve_effective_instruments(parent, as_of_date=date(2022, 6, 1))
    assert {o.instrument_id: o.cumulative_ratio for o in eff_2022} == {
        parent: Decimal(1),
        spinco: Decimal("0.25"),
        grand_spinco: Decimal("0.125"),
    }

    # In 2024: parent replaced by Acquirer (1.5); SpinCo & GrandSpinCo persist
    eff_2024 = await lineage_svc.resolve_effective_instruments(parent, as_of_date=date(2024, 1, 1))
    assert {o.instrument_id: o.cumulative_ratio for o in eff_2024} == {
        acquirer: Decimal("1.5"),
        spinco: Decimal("0.25"),
        grand_spinco: Decimal("0.125"),
    }

    # Position opened AFTER the 2020 spin-off (from_date=2021-01-01) -> only Acquirer (1.5)
    eff_post_spin = await lineage_svc.resolve_effective_instruments(
        parent,
        from_date=date(2021, 1, 1),
        as_of_date=date(2024, 1, 1),
    )
    assert {o.instrument_id: o.cumulative_ratio for o in eff_post_spin} == {
        acquirer: Decimal("1.5"),
    }

    # include_spinoffs=False follows only terminating corporate succession
    eff_no_spin = await lineage_svc.resolve_effective_instruments(
        parent,
        as_of_date=date(2024, 1, 1),
        include_spinoffs=False,
    )
    assert {o.instrument_id: o.cumulative_ratio for o in eff_no_spin} == {
        acquirer: Decimal("1.5"),
    }


async def test_bankruptcy_liquidation_vs_reorg_and_null_ratios(
    uow: SecurityMasterUnitOfWork,
    lineage_svc: LineageService,
) -> None:
    inst_liq = await _make_instrument(uow)
    inst_ch11_old = await _make_instrument(uow)
    inst_ch11_new = await _make_instrument(uow)
    inst_cash_mid = await _make_instrument(uow)
    inst_cash_end = await _make_instrument(uow)

    liq_edge = await uow.lineage.create_lineage_edge(
        InstrumentLineageCreate(
            predecessor_instrument_id=inst_liq,
            successor_instrument_id=None,
            event_type=LineageEventType.BANKRUPTCY,
            effective_date=date(2023, 2, 1),
            ratio=None,
            notes="Chapter 7 liquidation",
        )
    )
    await uow.lineage.create_lineage_edge(
        InstrumentLineageCreate(
            predecessor_instrument_id=inst_ch11_old,
            successor_instrument_id=inst_ch11_new,
            event_type=LineageEventType.BANKRUPTCY,
            effective_date=date(2023, 4, 1),
            ratio=Decimal("0.1"),
            notes="Chapter 11 restructuring",
        )
    )
    # Null ratio propagation along a 2-hop chain
    await uow.lineage.create_lineage_edge(
        InstrumentLineageCreate(
            predecessor_instrument_id=inst_ch11_new,
            successor_instrument_id=inst_cash_mid,
            event_type=LineageEventType.CONVERSION,
            effective_date=date(2023, 8, 1),
            ratio=None,
        )
    )
    await uow.lineage.create_lineage_edge(
        InstrumentLineageCreate(
            predecessor_instrument_id=inst_cash_mid,
            successor_instrument_id=inst_cash_end,
            event_type=LineageEventType.MERGER,
            effective_date=date(2024, 1, 1),
            ratio=Decimal("2.0"),
        )
    )

    # Liquidation path & effective outcome
    liq_paths = await lineage_svc.get_lineage_paths(inst_liq, as_of_date=date(2024, 1, 1))
    assert len(liq_paths) == 1
    assert liq_paths[0].is_liquidated is True
    assert liq_paths[0].terminal_instrument_id is None
    assert liq_paths[0].cumulative_ratio is None

    liq_eff = await lineage_svc.resolve_effective_instruments(inst_liq, as_of_date=date(2024, 1, 1))
    assert len(liq_eff) == 1
    assert liq_eff[0].is_liquidated is True
    assert liq_eff[0].instrument_id is None
    assert liq_eff[0].terminal_event == liq_edge

    # Ch. 11 reorg on 2023-06-01 -> NewCo with ratio 0.1
    reorg_eff = await lineage_svc.resolve_effective_instruments(
        inst_ch11_old, as_of_date=date(2023, 6, 1)
    )
    assert [(o.instrument_id, o.cumulative_ratio, o.is_liquidated) for o in reorg_eff] == [
        (inst_ch11_new, Decimal("0.1"), False)
    ]

    # After NULL-ratio conversion hop, cumulative_ratio becomes None
    null_ratio_eff = await lineage_svc.resolve_effective_instruments(
        inst_ch11_old, as_of_date=date(2024, 6, 1)
    )
    assert [(o.instrument_id, o.cumulative_ratio) for o in null_ratio_eff] == [
        (inst_cash_end, None)
    ]


async def test_cycle_protection_max_depth_truncation_and_validation_errors(
    uow: SecurityMasterUnitOfWork,
    lineage_svc: LineageService,
) -> None:
    inst_a = await _make_instrument(uow)
    inst_b = await _make_instrument(uow)
    inst_c = await _make_instrument(uow)

    # Synthetic cycle: A -> B -> A
    await uow.lineage.create_lineage_edge(
        InstrumentLineageCreate(
            predecessor_instrument_id=inst_a,
            successor_instrument_id=inst_b,
            event_type=LineageEventType.CONVERSION,
            effective_date=date(2020, 1, 1),
            ratio=Decimal("1.0"),
        )
    )
    await uow.lineage.create_lineage_edge(
        InstrumentLineageCreate(
            predecessor_instrument_id=inst_b,
            successor_instrument_id=inst_a,
            event_type=LineageEventType.CONVERSION,
            effective_date=date(2021, 1, 1),
            ratio=Decimal("1.0"),
        )
    )
    # Also attach B -> C for max_depth truncation test
    await uow.lineage.create_lineage_edge(
        InstrumentLineageCreate(
            predecessor_instrument_id=inst_b,
            successor_instrument_id=inst_c,
            event_type=LineageEventType.MERGER,
            effective_date=date(2022, 1, 1),
            ratio=Decimal("2.0"),
        )
    )

    graph = await lineage_svc.traverse(inst_a)
    assert graph.cycle_detected is True
    assert graph.truncated is False
    # Valid non-cyclic edges A->B and B->C are retained
    assert {e.successor_instrument_id for e in graph.edges} == {inst_b, inst_c}

    # max_depth=1 detects truncation cleanly
    trunc_graph = await lineage_svc.traverse(inst_a, max_depth=1)
    assert trunc_graph.truncated is True
    assert len(trunc_graph.edges) == 1
    assert trunc_graph.edges[0].successor_instrument_id == inst_b

    # Pure cycle effective resolution stops cleanly at B without losing the holding
    eff_cycle = await lineage_svc.resolve_effective_instruments(
        inst_a, as_of_date=date(2021, 6, 1)
    )
    assert [(o.instrument_id, o.cumulative_ratio) for o in eff_cycle] == [(inst_b, Decimal("1.0"))]

    # Error handling
    with pytest.raises(EntityNotFoundError):
        await lineage_svc.traverse(uuid4())
    with pytest.raises(ValueError):
        await lineage_svc.get_lineage_paths(inst_a, direction=LineageDirection.BOTH)
    with pytest.raises(ValueError):
        await lineage_svc.traverse(
            inst_a, from_date=date(2022, 1, 1), as_of_date=date(2021, 1, 1)
        )
