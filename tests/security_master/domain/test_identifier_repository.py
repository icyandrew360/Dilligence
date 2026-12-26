"""Integration tests for IdentifierRepository (security_identifier & listing_identifier)."""

from __future__ import annotations

from datetime import date

import pytest

from sw.security_master.domain.enums import (
    ListingIdentifierType,
    SecurityIdentifierType,
    SecurityType,
)
from sw.security_master.domain.exceptions import (
    TemporalOverlapError,
    TemporalValidationError,
)
from sw.security_master.domain.models import (
    InstrumentCreate,
    ListingCreate,
    ListingIdentifierCreate,
    ListingIdentifierTransition,
    SecurityIdentifierCreate,
    SecurityIdentifierTransition,
)
from sw.security_master.persistence.unit_of_work import SecurityMasterUnitOfWork


async def test_security_identifier_cusip_rollover_noop_and_overlap_rollback(
    uow: SecurityMasterUnitOfWork,
) -> None:
    issuer = await uow.issuers.create_issuer()
    inst_a = await uow.instruments.create_instrument(
        InstrumentCreate(issuer_id=issuer.issuer_id, security_type=SecurityType.COMMON_STOCK)
    )
    inst_b = await uow.instruments.create_instrument(
        InstrumentCreate(issuer_id=issuer.issuer_id, security_type=SecurityType.PREFERRED_STOCK)
    )

    initial = await uow.security_identifiers.add_security_identifier(
        SecurityIdentifierCreate(
            instrument_id=inst_a.instrument_id,
            identifier_type=SecurityIdentifierType.CUSIP,
            identifier_value="037833100",
            valid_from=date(2010, 1, 1),
        )
    )
    await uow.security_identifiers.add_security_identifier(
        SecurityIdentifierCreate(
            instrument_id=inst_b.instrument_id,
            identifier_type=SecurityIdentifierType.CUSIP,
            identifier_value="594918104",
            valid_from=date(2010, 1, 1),
        )
    )

    # Rollover CUSIP on inst_a
    res = await uow.security_identifiers.transition_security_identifier(
        inst_a.instrument_id,
        SecurityIdentifierTransition(
            identifier_type=SecurityIdentifierType.CUSIP,
            identifier_value="30303m102",
            effective_date=date(2020, 1, 1),
        ),
    )
    assert res.changed is True
    assert res.closed is not None
    assert res.closed.identifier_id == initial.identifier_id
    assert res.closed.valid_to == date(2020, 1, 1)
    assert res.opened.identifier_value == "30303M102"

    # Idempotent no-op with lowercase value & same effective_date
    noop = await uow.security_identifiers.transition_security_identifier(
        inst_a.instrument_id,
        SecurityIdentifierTransition(
            identifier_type=SecurityIdentifierType.CUSIP,
            identifier_value="30303m102",
            effective_date=date(2020, 1, 1),
        ),
    )
    assert noop.changed is False
    assert noop.closed is None
    assert noop.opened == res.opened

    # Overlap against inst_b's active CUSIP -> rolls back cleanly, leaving 30303M102 active
    with pytest.raises(TemporalOverlapError):
        await uow.security_identifiers.transition_security_identifier(
            inst_a.instrument_id,
            SecurityIdentifierTransition(
                identifier_type=SecurityIdentifierType.CUSIP,
                identifier_value="594918104",
                effective_date=date(2022, 1, 1),
            ),
        )
    active_a = await uow.security_identifiers.list_security_identifiers(
        inst_a.instrument_id,
        identifier_type=SecurityIdentifierType.CUSIP,
        as_of=date(2023, 1, 1),
    )
    assert [r.identifier_value for r in active_a] == ["30303M102"]

    # Point-in-time resolution (case-insensitive)
    resolved = await uow.security_identifiers.resolve_instrument_by_identifier(
        SecurityIdentifierType.CUSIP,
        "30303m102",
        as_of=date(2020, 1, 1),
    )
    assert [r.instrument_id for r in resolved] == [inst_a.instrument_id]


async def test_security_identifier_multi_active_figi_composite_targeting(
    uow: SecurityMasterUnitOfWork,
) -> None:
    issuer = await uow.issuers.create_issuer()
    inst = await uow.instruments.create_instrument(
        InstrumentCreate(issuer_id=issuer.issuer_id, security_type=SecurityType.COMMON_STOCK)
    )

    comp_us = await uow.security_identifiers.add_security_identifier(
        SecurityIdentifierCreate(
            instrument_id=inst.instrument_id,
            identifier_type=SecurityIdentifierType.FIGI_COMPOSITE,
            identifier_value="bbg000b9xry4",
            valid_from=date(2015, 1, 1),
        )
    )
    comp_eu = await uow.security_identifiers.add_security_identifier(
        SecurityIdentifierCreate(
            instrument_id=inst.instrument_id,
            identifier_type=SecurityIdentifierType.FIGI_COMPOSITE,
            identifier_value="bbg000b9y5x2",
            valid_from=date(2015, 1, 1),
        )
    )

    # Ambiguous rollover without previous_value / previous_identifier_id must fail
    with pytest.raises(TemporalValidationError):
        await uow.security_identifiers.transition_security_identifier(
            inst.instrument_id,
            SecurityIdentifierTransition(
                identifier_type=SecurityIdentifierType.FIGI_COMPOSITE,
                identifier_value="BBG000NEW001",
                effective_date=date(2022, 1, 1),
            ),
        )

    # Targeted rollover by previous_value closes ONLY comp_us and leaves comp_eu active
    res = await uow.security_identifiers.transition_security_identifier(
        inst.instrument_id,
        SecurityIdentifierTransition(
            identifier_type=SecurityIdentifierType.FIGI_COMPOSITE,
            identifier_value="bbg000new001",
            effective_date=date(2022, 1, 1),
            previous_value="bbg000b9xry4",
        ),
    )
    assert res.changed is True
    assert res.closed is not None
    assert res.closed.identifier_id == comp_us.identifier_id
    assert res.closed.valid_to == date(2022, 1, 1)
    assert res.opened.identifier_value == "BBG000NEW001"

    active_after = await uow.security_identifiers.list_security_identifiers(
        inst.instrument_id,
        identifier_type=SecurityIdentifierType.FIGI_COMPOSITE,
        as_of=date(2023, 1, 1),
    )
    assert {r.identifier_value for r in active_after} == {"BBG000NEW001", comp_eu.identifier_value}

    # Idempotent no-op for an already active composite
    noop = await uow.security_identifiers.transition_security_identifier(
        inst.instrument_id,
        SecurityIdentifierTransition(
            identifier_type=SecurityIdentifierType.FIGI_COMPOSITE,
            identifier_value="bbg000new001",
            effective_date=date(2022, 1, 1),
        ),
    )
    assert noop.changed is False
    assert noop.opened == res.opened

    # Closing specific composite by PK
    closed_eu = await uow.security_identifiers.close_security_identifier(
        comp_eu.identifier_id, date(2024, 1, 1)
    )
    assert closed_eu.valid_to == date(2024, 1, 1)


async def test_listing_identifier_rollover_noop_and_close(
    uow: SecurityMasterUnitOfWork,
) -> None:
    issuer = await uow.issuers.create_issuer()
    inst = await uow.instruments.create_instrument(
        InstrumentCreate(issuer_id=issuer.issuer_id, security_type=SecurityType.COMMON_STOCK)
    )
    listing = await uow.listings.create_listing(
        ListingCreate(instrument_id=inst.instrument_id, exchange="XNAS", currency="USD")
    )

    initial = await uow.listing_identifiers.add_listing_identifier(
        ListingIdentifierCreate(
            listing_id=listing.listing_id,
            identifier_type=ListingIdentifierType.RIC,
            identifier_value="fb.o",
            valid_from=date(2012, 5, 18),
        )
    )
    assert initial.identifier_value == "FB.O"

    res = await uow.listing_identifiers.transition_listing_identifier(
        listing.listing_id,
        ListingIdentifierTransition(
            identifier_type=ListingIdentifierType.RIC,
            identifier_value="meta.o",
            effective_date=date(2022, 6, 9),
        ),
    )
    assert res.changed is True
    assert res.closed is not None and res.closed.valid_to == date(2022, 6, 9)
    assert res.opened.identifier_value == "META.O"

    noop = await uow.listing_identifiers.transition_listing_identifier(
        listing.listing_id,
        ListingIdentifierTransition(
            identifier_type=ListingIdentifierType.RIC,
            identifier_value="META.O",
            effective_date=date(2022, 6, 9),
        ),
    )
    assert noop.changed is False
    assert noop.opened == res.opened

    resolved = await uow.listing_identifiers.resolve_listing_by_identifier(
        ListingIdentifierType.RIC,
        "meta.o",
        as_of=date(2022, 6, 9),
    )
    assert [r.listing_id for r in resolved] == [listing.listing_id]

    closed = await uow.listing_identifiers.close_active_listing_identifier(
        listing.listing_id,
        ListingIdentifierType.RIC,
        date(2025, 1, 1),
    )
    assert closed.valid_to == date(2025, 1, 1)
