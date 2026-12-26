"""Pure unit tests for Security Master Pydantic v2 domain models (no DB required)."""

from __future__ import annotations

from datetime import UTC, date, datetime
from decimal import Decimal
from uuid import uuid4

import pytest
from pydantic import ValidationError

from sw.security_master.domain.enums import (
    DelistingReason,
    InstrumentStatus,
    IssuerStatus,
    LineageEventType,
    ListingIdentifierType,
    ListingStatus,
    SecurityIdentifierType,
    SecurityType,
)
from sw.security_master.domain.exceptions import InvalidQueryError
from sw.security_master.domain.models import (
    FilingCreate,
    FilingUpdate,
    InstrumentCreate,
    InstrumentLineageCreate,
    InstrumentUpdate,
    IssuerHistoryCreate,
    IssuerHistoryTransition,
    IssuerUpdate,
    ListingCreate,
    ListingIdentifierCreate,
    ListingTickerCreate,
    ListingTickerTransition,
    ListingUpdate,
    SecurityIdentifierCreate,
    SecurityIdentifierTransition,
    cik_lookup_variants,
)


def test_standardized_codes_auto_uppercased_and_stripped() -> None:
    issuer_id = uuid4()
    instrument_id = uuid4()
    listing_id = uuid4()

    history = IssuerHistoryCreate(
        issuer_id=issuer_id,
        legal_name="  Meta Platforms, Inc.  ",
        cik="  0001326801 ",
        country=" us ",
        valid_from=date(2021, 10, 28),
    )
    assert history.legal_name == "Meta Platforms, Inc."
    assert history.cik == "0001326801"
    assert history.country == "US"

    instrument = InstrumentCreate(
        issuer_id=issuer_id,
        security_type=SecurityType.COMMON_STOCK,
        share_class="  Class A  ",
        share_class_figi=" bbg001s5n8v8 ",
    )
    assert instrument.share_class == "Class A"
    assert instrument.share_class_figi == "BBG001S5N8V8"

    listing = ListingCreate(
        instrument_id=instrument_id,
        exchange=" xnas ",
        currency=" usd ",
        listed_date=date(2012, 5, 18),
    )
    assert listing.exchange == "XNAS"
    assert listing.currency == "USD"

    ticker = ListingTickerCreate(
        listing_id=listing_id,
        ticker="  meta ",
        valid_from=date(2022, 6, 9),
    )
    assert ticker.ticker == "META"

    sec_id = SecurityIdentifierCreate(
        instrument_id=instrument_id,
        identifier_type=SecurityIdentifierType.ISIN,
        identifier_value=" us30303m1027 ",
        valid_from=date(2012, 5, 18),
    )
    assert sec_id.identifier_value == "US30303M1027"

    list_id = ListingIdentifierCreate(
        listing_id=listing_id,
        identifier_type=ListingIdentifierType.RIC,
        identifier_value=" meta.o ",
        valid_from=date(2022, 6, 9),
    )
    assert list_id.identifier_value == "META.O"

    filing = FilingCreate(
        issuer_id=issuer_id,
        accession_number=" 0001326801-24-000012 ",
        filing_type=" 10-k ",
        filing_date=date(2024, 2, 2),
        accepted_at=datetime(2024, 2, 2, 16, 30, tzinfo=UTC),
        source_url=" https://www.sec.gov/Archives/edgar/data/1326801/CaseSensitive.htm ",
    )
    assert filing.accession_number == "0001326801-24-000012"
    assert filing.filing_type == "10-K"
    assert filing.source_url == "https://www.sec.gov/Archives/edgar/data/1326801/CaseSensitive.htm"


def test_blank_strings_rejected() -> None:
    with pytest.raises(ValidationError):
        ListingCreate(instrument_id=uuid4(), exchange="   ", currency="USD")
    with pytest.raises(ValidationError):
        ListingTickerCreate(listing_id=uuid4(), ticker="   ", valid_from=date(2020, 1, 1))
    with pytest.raises(ValidationError):
        IssuerHistoryCreate(issuer_id=uuid4(), legal_name="  ", valid_from=date(2020, 1, 1))


def test_half_open_temporal_range_validation() -> None:
    for bad_to in (date(2020, 1, 1), date(2019, 12, 31)):
        with pytest.raises(ValidationError):
            ListingTickerCreate(
                listing_id=uuid4(),
                ticker="AAPL",
                valid_from=date(2020, 1, 1),
                valid_to=bad_to,
            )
        with pytest.raises(ValidationError):
            ListingTickerTransition(
                ticker="AAPL",
                effective_date=date(2020, 1, 1),
                valid_to=bad_to,
            )
        with pytest.raises(ValidationError):
            IssuerHistoryTransition(
                legal_name="Apple Inc.",
                effective_date=date(2020, 1, 1),
                valid_to=bad_to,
            )


def test_listing_date_ordering_and_immutable_exchange() -> None:
    # Equal listed_date == delisted_date is valid (matches SQL listed_date <= delisted_date)
    same_day = ListingCreate(
        instrument_id=uuid4(),
        exchange="XNAS",
        currency="USD",
        listed_date=date(2020, 1, 1),
        delisted_date=date(2020, 1, 1),
        delisting_reason=DelistingReason.VOLUNTARY,
    )
    assert same_day.listed_date == same_day.delisted_date

    with pytest.raises(ValidationError):
        ListingCreate(
            instrument_id=uuid4(),
            exchange="XNAS",
            currency="USD",
            listed_date=date(2020, 1, 2),
            delisted_date=date(2020, 1, 1),
        )

    assert "exchange" not in ListingUpdate.model_fields


def test_lineage_self_edge_and_negative_ratio_rejected() -> None:
    inst_id = uuid4()
    with pytest.raises(ValidationError):
        InstrumentLineageCreate(
            predecessor_instrument_id=inst_id,
            successor_instrument_id=inst_id,
            event_type=LineageEventType.CONVERSION,
            effective_date=date(2024, 1, 1),
        )
    with pytest.raises(ValidationError):
        InstrumentLineageCreate(
            predecessor_instrument_id=inst_id,
            successor_instrument_id=None,
            event_type=LineageEventType.BANKRUPTCY,
            effective_date=date(2024, 1, 1),
            ratio=Decimal("-0.5"),
        )


def test_security_identifier_transition_mutual_exclusion() -> None:
    with pytest.raises(ValidationError):
        SecurityIdentifierTransition(
            identifier_type=SecurityIdentifierType.FIGI_COMPOSITE,
            identifier_value="BBG000B9XRY4",
            effective_date=date(2024, 1, 1),
            previous_identifier_id=uuid4(),
            previous_value="BBG000B9Y5X2",
        )


def test_filing_requires_timezone_aware_accepted_at() -> None:
    with pytest.raises(ValidationError):
        FilingCreate(
            issuer_id=uuid4(),
            accession_number="0000320193-24-000001",
            filing_type="10-K",
            filing_date=date(2024, 11, 1),
            accepted_at=datetime(2024, 11, 1, 16, 30),  # naive datetime rejected
        )


def test_update_models_distinguish_omitted_vs_explicit_none() -> None:
    # Clearing nullable fields explicitly is allowed
    patch = InstrumentUpdate(share_class=None, status=InstrumentStatus.DELISTED)
    assert patch.model_fields_set == {"share_class", "status"}
    assert patch.share_class is None

    # Setting non-nullable fields explicitly to None is rejected
    with pytest.raises(ValidationError):
        IssuerUpdate(status=None)
    with pytest.raises(ValidationError):
        InstrumentUpdate(is_primary=None)
    with pytest.raises(ValidationError):
        ListingUpdate(status=None)
    with pytest.raises(ValidationError):
        FilingUpdate(accepted_at=None)

    # Valid non-null enum update
    ok_patch = ListingUpdate(status=ListingStatus.SUSPENDED, delisted_date=None)
    assert ok_patch.model_fields_set == {"status", "delisted_date"}
    assert IssuerUpdate(status=IssuerStatus.MERGED).status == IssuerStatus.MERGED


def test_cik_lookup_variants_handles_padding_prefix_and_validation() -> None:
    assert cik_lookup_variants("320193") == ["0000320193", "320193"]
    assert cik_lookup_variants("0000320193") == ["0000320193", "320193"]
    assert cik_lookup_variants("00320193") == ["0000320193", "00320193", "320193"]
    assert cik_lookup_variants("CIK0000320193") == ["0000320193", "320193", "CIK0000320193"]
    assert cik_lookup_variants(" cik320193 ") == ["0000320193", "320193", "cik320193"]
    assert cik_lookup_variants("0") == ["0000000000", "0"]
    assert cik_lookup_variants("NONNUMERIC-1") == ["NONNUMERIC-1"]

    with pytest.raises(InvalidQueryError):
        cik_lookup_variants("   ")
