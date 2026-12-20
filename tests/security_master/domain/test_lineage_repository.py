"""Integration tests for LineageRepository (reference.instrument_lineage)."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from uuid import uuid4

import pytest

from sw.security_master.domain.enums import LineageEventType, SecurityType
from sw.security_master.domain.exceptions import (
    DomainConstraintError,
    EntityNotFoundError,
    ForeignKeyViolationError,
)
from sw.security_master.domain.models import (
    InstrumentCreate,
    InstrumentLineageCreate,
    InstrumentLineageUpdate,
)
from sw.security_master.domain.repositories.unit_of_work import SecurityMasterUnitOfWork


async def test_lineage_crud_and_single_hop_queries(uow: SecurityMasterUnitOfWork) -> None:
    issuer = await uow.issuers.create_issuer()
    inst_old = await uow.instruments.create_instrument(
        InstrumentCreate(issuer_id=issuer.issuer_id, security_type=SecurityType.COMMON_STOCK)
    )
    inst_new = await uow.instruments.create_instrument(
        InstrumentCreate(issuer_id=issuer.issuer_id, security_type=SecurityType.COMMON_STOCK)
    )
    inst_spin = await uow.instruments.create_instrument(
        InstrumentCreate(issuer_id=issuer.issuer_id, security_type=SecurityType.COMMON_STOCK)
    )

    spinoff = await uow.lineage.create_lineage_edge(
        InstrumentLineageCreate(
            predecessor_instrument_id=inst_old.instrument_id,
            successor_instrument_id=inst_spin.instrument_id,
            event_type=LineageEventType.SPINOFF,
            effective_date=date(2021, 5, 1),
            ratio=Decimal("0.25"),
            notes="Spin-off distribution",
        )
    )
    merger = await uow.lineage.create_lineage_edge(
        InstrumentLineageCreate(
            predecessor_instrument_id=inst_old.instrument_id,
            successor_instrument_id=inst_new.instrument_id,
            event_type=LineageEventType.MERGER,
            effective_date=date(2023, 7, 15),
            ratio=Decimal("1.5"),
        )
    )
    liquidation = await uow.lineage.create_lineage_edge(
        InstrumentLineageCreate(
            predecessor_instrument_id=inst_spin.instrument_id,
            successor_instrument_id=None,
            event_type=LineageEventType.BANKRUPTCY,
            effective_date=date(2024, 2, 1),
        )
    )

    assert await uow.lineage.get_lineage_edge(spinoff.lineage_id) == spinoff
    assert liquidation.successor_instrument_id is None

    # Forward single-hop lookup (all vs as_of)
    all_succ = await uow.lineage.list_successors(inst_old.instrument_id)
    assert [e.lineage_id for e in all_succ] == [spinoff.lineage_id, merger.lineage_id]

    pit_succ = await uow.lineage.list_successors(inst_old.instrument_id, as_of=date(2022, 1, 1))
    assert [e.lineage_id for e in pit_succ] == [spinoff.lineage_id]

    # Backward single-hop lookup
    preds = await uow.lineage.list_predecessors(inst_new.instrument_id)
    assert [e.lineage_id for e in preds] == [merger.lineage_id]

    # Partial update including explicitly clearing nullable notes
    updated = await uow.lineage.update_lineage_edge(
        spinoff.lineage_id,
        InstrumentLineageUpdate(notes=None, ratio=Decimal("0.30")),
    )
    assert updated.notes is None
    assert updated.ratio == Decimal("0.30")

    # Updating successor to equal predecessor hits DB CHECK constraint -> DomainConstraintError
    with pytest.raises(DomainConstraintError) as exc_chk:
        async with uow.savepoint():
            await uow.lineage.update_lineage_edge(
                merger.lineage_id,
                InstrumentLineageUpdate(successor_instrument_id=inst_old.instrument_id),
            )
    assert exc_chk.value.constraint_name == "chk_instrument_lineage_not_self"

    with pytest.raises(EntityNotFoundError):
        await uow.lineage.update_lineage_edge(uuid4(), InstrumentLineageUpdate(notes="missing"))

    with pytest.raises(ForeignKeyViolationError):
        async with uow.savepoint():
            await uow.lineage.create_lineage_edge(
                InstrumentLineageCreate(
                    predecessor_instrument_id=uuid4(),
                    successor_instrument_id=None,
                    event_type=LineageEventType.BANKRUPTCY,
                    effective_date=date(2024, 1, 1),
                )
            )
