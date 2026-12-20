"""Integration tests for IssuerRepository (reference.issuer & reference.issuer_history)."""

from __future__ import annotations

from datetime import date
from uuid import uuid4

import pytest

from sw.security_master.domain.enums import IssuerStatus
from sw.security_master.domain.exceptions import (
    EntityNotFoundError,
    TemporalOverlapError,
    TemporalValidationError,
)
from sw.security_master.domain.models import (
    IssuerCreate,
    IssuerHistoryCreate,
    IssuerHistoryInput,
    IssuerHistoryTransition,
    IssuerUpdate,
)
from sw.security_master.domain.repositories.unit_of_work import SecurityMasterUnitOfWork


async def test_create_and_update_issuer_with_history(uow: SecurityMasterUnitOfWork) -> None:
    issuer, history = await uow.issuers.create_issuer_with_history(
        IssuerHistoryInput(
            legal_name="Facebook, Inc.",
            cik="0001326801",
            country="us",
            valid_from=date(2010, 1, 1),
        )
    )
    assert issuer.status == IssuerStatus.ACTIVE
    assert history.issuer_id == issuer.issuer_id
    assert history.country == "US"
    assert history.valid_to is None

    fetched = await uow.issuers.get_issuer(issuer.issuer_id)
    assert fetched == issuer

    # Empty patch is a safe no-op returning the current record
    unchanged = await uow.issuers.update_issuer(issuer.issuer_id, IssuerUpdate())
    assert unchanged == issuer

    updated = await uow.issuers.update_issuer(
        issuer.issuer_id,
        IssuerUpdate(status=IssuerStatus.INACTIVE),
    )
    assert updated.status == IssuerStatus.INACTIVE

    with pytest.raises(EntityNotFoundError):
        await uow.issuers.update_issuer(uuid4(), IssuerUpdate(status=IssuerStatus.MERGED))


async def test_transition_issuer_history_rollover_and_idempotent_noop(
    uow: SecurityMasterUnitOfWork,
) -> None:
    issuer, initial = await uow.issuers.create_issuer_with_history(
        IssuerHistoryInput(
            legal_name="Facebook, Inc.",
            cik="0001326801",
            country="US",
            valid_from=date(2010, 1, 1),
        )
    )

    # Atomic rollover: Facebook, Inc. -> Meta Platforms, Inc.
    result = await uow.issuers.transition_issuer_history(
        issuer.issuer_id,
        IssuerHistoryTransition(
            legal_name="Meta Platforms, Inc.",
            cik="0001326801",
            country="us",
            effective_date=date(2021, 10, 28),
        ),
    )
    assert result.changed is True
    assert result.closed is not None
    assert result.closed.issuer_history_id == initial.issuer_history_id
    assert result.closed.valid_to == date(2021, 10, 28)
    assert result.opened.legal_name == "Meta Platforms, Inc."
    assert result.opened.country == "US"
    assert result.opened.valid_from == date(2021, 10, 28)
    assert result.opened.valid_to is None

    # Idempotent replay with same active state and same effective_date -> no-op
    noop = await uow.issuers.transition_issuer_history(
        issuer.issuer_id,
        IssuerHistoryTransition(
            legal_name="Meta Platforms, Inc.",
            cik="0001326801",
            country="us",
            effective_date=date(2021, 10, 28),
        ),
    )
    assert noop.changed is False
    assert noop.closed is None
    assert noop.opened == result.opened

    # Invalid rollover date with a DIFFERENT value -> TemporalValidationError, state untouched
    with pytest.raises(TemporalValidationError):
        await uow.issuers.transition_issuer_history(
            issuer.issuer_id,
            IssuerHistoryTransition(
                legal_name="Meta Holdings, Inc.",
                cik="0001326801",
                country="US",
                effective_date=date(2021, 10, 28),
            ),
        )
    assert await uow.issuers.get_active_issuer_history(issuer.issuer_id) == result.opened

    # Point-in-time queries honor half-open [valid_from, valid_to)
    as_of_old = await uow.issuers.list_issuer_history(issuer.issuer_id, as_of=date(2021, 10, 27))
    assert [row.legal_name for row in as_of_old] == ["Facebook, Inc."]

    as_of_new = await uow.issuers.list_issuer_history(issuer.issuer_id, as_of=date(2021, 10, 28))
    assert [row.legal_name for row in as_of_new] == ["Meta Platforms, Inc."]

    by_cik = await uow.issuers.find_by_cik("0001326801", as_of=date(2021, 10, 28))
    assert len(by_cik) == 1
    assert by_cik[0].issuer_id == issuer.issuer_id


async def test_close_active_issuer_history_and_overlap_translation(
    uow: SecurityMasterUnitOfWork,
) -> None:
    issuer = await uow.issuers.create_issuer(IssuerCreate())
    await uow.issuers.add_issuer_history(
        IssuerHistoryCreate(
            issuer_id=issuer.issuer_id,
            legal_name="Acme Corp",
            valid_from=date(2015, 1, 1),
        )
    )

    with pytest.raises(TemporalOverlapError) as exc_info:
        async with uow.savepoint():
            await uow.issuers.add_issuer_history(
                IssuerHistoryCreate(
                    issuer_id=issuer.issuer_id,
                    legal_name="Overlap Corp",
                    valid_from=date(2018, 1, 1),
                    valid_to=date(2019, 1, 1),
                )
            )
    assert exc_info.value.constraint_name == "excl_issuer_history_no_overlap"

    closed = await uow.issuers.close_active_issuer_history(issuer.issuer_id, date(2024, 1, 1))
    assert closed.valid_to == date(2024, 1, 1)
    assert await uow.issuers.get_active_issuer_history(issuer.issuer_id) is None
