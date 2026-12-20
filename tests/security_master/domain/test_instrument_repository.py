"""Integration tests for InstrumentRepository (reference.instrument)."""

from __future__ import annotations

from uuid import uuid4

import pytest

from sw.security_master.domain.enums import InstrumentStatus, SecurityType
from sw.security_master.domain.exceptions import (
    DuplicateEntityError,
    EntityNotFoundError,
    ForeignKeyViolationError,
)
from sw.security_master.domain.models import InstrumentCreate, InstrumentUpdate
from sw.security_master.domain.repositories.unit_of_work import SecurityMasterUnitOfWork


async def test_instrument_crud_and_nullable_patch(uow: SecurityMasterUnitOfWork) -> None:
    issuer = await uow.issuers.create_issuer()
    inst = await uow.instruments.create_instrument(
        InstrumentCreate(
            issuer_id=issuer.issuer_id,
            security_type=SecurityType.COMMON_STOCK,
            share_class="Class A",
            share_class_figi="bbg001s5n8v8",
            is_primary=True,
        )
    )
    assert inst.share_class_figi == "BBG001S5N8V8"

    # Case-insensitive lookup by share_class_figi
    by_figi = await uow.instruments.get_by_share_class_figi("bbg001s5n8v8")
    assert by_figi == inst

    # Explicitly clear nullable column while leaving share_class_figi untouched
    patched = await uow.instruments.update_instrument(
        inst.instrument_id,
        InstrumentUpdate(share_class=None, status=InstrumentStatus.DELISTED),
    )
    assert patched.share_class is None
    assert patched.share_class_figi == "BBG001S5N8V8"
    assert patched.status == InstrumentStatus.DELISTED


async def test_instrument_primary_swaps_and_uniqueness_errors(
    uow: SecurityMasterUnitOfWork,
) -> None:
    issuer = await uow.issuers.create_issuer()
    inst_a = await uow.instruments.create_instrument(
        InstrumentCreate(
            issuer_id=issuer.issuer_id,
            security_type=SecurityType.COMMON_STOCK,
            share_class="Class A",
            share_class_figi="BBG001S5N8V8",
            is_primary=True,
        )
    )

    # Duplicate share_class_figi -> DuplicateEntityError
    with pytest.raises(DuplicateEntityError) as exc_figi:
        async with uow.savepoint():
            await uow.instruments.create_instrument(
                InstrumentCreate(
                    issuer_id=issuer.issuer_id,
                    security_type=SecurityType.COMMON_STOCK,
                    share_class_figi="bbg001s5n8v8",
                )
            )
    assert exc_figi.value.constraint_name == "uq_instrument_share_class_figi"

    # Second primary without replace_primary -> DuplicateEntityError
    with pytest.raises(DuplicateEntityError) as exc_primary:
        async with uow.savepoint():
            await uow.instruments.create_instrument(
                InstrumentCreate(
                    issuer_id=issuer.issuer_id,
                    security_type=SecurityType.PREFERRED_STOCK,
                    is_primary=True,
                )
            )
    assert exc_primary.value.constraint_name == "uq_instrument_primary_per_issuer"

    # Atomic replace_primary on create demotes inst_a
    inst_b = await uow.instruments.create_instrument(
        InstrumentCreate(
            issuer_id=issuer.issuer_id,
            security_type=SecurityType.COMMON_STOCK,
            share_class="Class B",
            is_primary=True,
        ),
        replace_primary=True,
    )
    assert inst_b.is_primary is True
    refreshed_a = await uow.instruments.get_instrument(inst_a.instrument_id)
    assert refreshed_a is not None and refreshed_a.is_primary is False

    # Atomic swap back to inst_a via set_primary_instrument
    promoted_a = await uow.instruments.set_primary_instrument(
        issuer.issuer_id,
        inst_a.instrument_id,
    )
    assert promoted_a.is_primary is True
    refreshed_b = await uow.instruments.get_instrument(inst_b.instrument_id)
    assert refreshed_b is not None and refreshed_b.is_primary is False

    # Non-existent parent FK raises ForeignKeyViolationError
    with pytest.raises(ForeignKeyViolationError):
        async with uow.savepoint():
            await uow.instruments.create_instrument(
                InstrumentCreate(issuer_id=uuid4(), security_type=SecurityType.ETF)
            )

    # Mismatched issuer on set_primary_instrument raises EntityNotFoundError
    with pytest.raises(EntityNotFoundError):
        await uow.instruments.set_primary_instrument(uuid4(), inst_a.instrument_id)
