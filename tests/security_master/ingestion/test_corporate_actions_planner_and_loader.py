"""Tier 1 unit tests for corporate action models, chronological planner, and bundle loaders."""

from __future__ import annotations

import json
from datetime import date
from decimal import Decimal
from uuid import uuid4

import pytest
from pydantic import ValidationError

from sw.security_master.domain.enums import (
    CorporateActionType,
    DelistingReason,
    InstrumentStatus,
    IssuerStatus,
    ListingStatus,
    SecurityIdentifierType,
)
from sw.security_master.domain.models.corporate_action import (
    CORPORATE_ACTION_EVENT_ADAPTER,
    ConversionEvent,
    DelistingEvent,
    ExchangeTransferEvent,
    IdentifierChangeEvent,
    InstrumentRef,
    IssuerRef,
    IssuerRenameEvent,
    ListingRef,
    MergerEvent,
    NewIssuerSpec,
    NewListingSpec,
    NewSecurityIdentifierSpec,
    PrimaryUpdateEvent,
    SecurityIdentifierChangeItem,
    SpinoffEvent,
    StatusUpdateEvent,
    SuccessorEntitySpec,
    TickerChangeEvent,
)
from sw.security_master.domain.policies.ca_causal import causal_keys_for_event
from sw.security_master.domain.policies.ca_planner import (
    CorporateActionPlanner,
    phase_priority_for_event,
)
from sw.security_master.domain.policies.rankings import PRIMARY_MIC_RANK
from sw.security_master.ingestion.normalization.corporate_actions_parser import (
    parse_corporate_action_bytes,
)
from sw.security_master.ingestion.normalization.mic import (
    PRIMARY_MIC_RANK as MIC_PRIMARY_RANK,
)


def test_event_validation_and_fingerprint_stability() -> None:
    ev1 = CORPORATE_ACTION_EVENT_ADAPTER.validate_python(
        {
            "action_type": "ticker_change",
            "source": "hist_feed",
            "external_event_id": "evt-1",
            "effective_date": "2022-06-09",
            "listing": {"exchange": "xnas", "ticker": "fb"},
            "new_ticker": "meta",
        }
    )
    ev2 = CORPORATE_ACTION_EVENT_ADAPTER.validate_python(
        {
            "action_type": "ticker_change",
            "source": "other_source",
            "external_event_id": "evt-99",
            "effective_date": "2022-06-09",
            "listing": {"exchange": "XNAS", "ticker": "FB"},
            "new_ticker": "META",
        }
    )
    assert isinstance(ev1, TickerChangeEvent)
    assert ev1.new_ticker == "META"
    assert ev1.listing.exchange == "XNAS"
    assert ev1.listing.ticker == "FB"
    # Fingerprints normalize case and ignore source/external_event_id metadata.
    assert ev1.fingerprint_sha256() == ev2.fingerprint_sha256()


def test_event_validation_rejects_invalid_payloads() -> None:
    # announced_date > effective_date
    with pytest.raises(ValidationError):
        TickerChangeEvent(
            effective_date=date(2022, 6, 1),
            announced_date=date(2022, 6, 5),
            listing=ListingRef(exchange="XNAS", ticker="FB"),
            new_ticker="META",
        )

    # InstrumentRef mixing two lookup modes
    with pytest.raises(ValidationError):
        InstrumentRef(instrument_id=uuid4(), share_class_figi="BBG000000001")

    # ListingRef ticker without exchange
    with pytest.raises(ValidationError):
        ListingRef(ticker="AAPL")

    # IdentifierChangeEvent without items
    with pytest.raises(ValidationError):
        IdentifierChangeEvent(
            effective_date=date(2022, 1, 1),
            instrument=InstrumentRef(instrument_id=uuid4()),
        )

    # MergerEvent with negative ratio
    with pytest.raises(ValidationError):
        MergerEvent(
            effective_date=date(2022, 1, 1),
            predecessor=InstrumentRef(instrument_id=uuid4()),
            ratio=Decimal("-0.5"),
        )

    # PrimaryUpdateEvent with neither target
    with pytest.raises(ValidationError):
        PrimaryUpdateEvent(effective_date=date(2022, 1, 1))

    # StatusUpdateEvent missing matching status
    with pytest.raises(ValidationError):
        StatusUpdateEvent(
            effective_date=date(2022, 1, 1),
            instrument=InstrumentRef(instrument_id=uuid4()),
        )


def test_planner_orders_chronologically_and_by_intraday_phase() -> None:
    d1 = date(2022, 4, 1)
    d2 = date(2022, 4, 2)
    inst_id = uuid4()
    lst_id = uuid4()
    iss_id = uuid4()

    events = [
        StatusUpdateEvent(
            external_event_id="e-status",
            effective_date=d1,
            instrument=InstrumentRef(instrument_id=inst_id),
            instrument_status=InstrumentStatus.ACTIVE,
        ),
        TickerChangeEvent(
            external_event_id="e-ticker",
            effective_date=d1,
            listing=ListingRef(listing_id=lst_id),
            new_ticker="NEW1",
        ),
        SpinoffEvent(
            external_event_id="e-spinoff",
            effective_date=d1,
            parent=InstrumentRef(instrument_id=inst_id),
            child=InstrumentRef(instrument_id=uuid4()),
            ratio=Decimal("0.25"),
        ),
        ExchangeTransferEvent(
            external_event_id="e-xfer",
            effective_date=d1,
            listing=ListingRef(listing_id=lst_id),
            new_exchange="XNAS",
        ),
        DelistingEvent(
            external_event_id="e-delist",
            effective_date=d1,
            listing=ListingRef(listing_id=lst_id),
            reason=DelistingReason.MERGER,
        ),
        IssuerRenameEvent(
            external_event_id="e-rename",
            effective_date=d1,
            issuer=IssuerRef(issuer_id=iss_id),
            legal_name="New Legal Corp",
        ),
        IdentifierChangeEvent(
            external_event_id="e-d2",
            effective_date=d2,
            instrument=InstrumentRef(instrument_id=inst_id),
            security_identifiers=(
                SecurityIdentifierChangeItem(
                    identifier_type=SecurityIdentifierType.CUSIP,
                    new_value="123456789",
                ),
            ),
        ),
    ]

    plan = CorporateActionPlanner().plan(events)
    ordered_ids = [u.events[0].external_event_id for u in plan]
    assert ordered_ids == [
        "e-rename",   # phase 10
        "e-delist",   # phase 20
        "e-xfer",     # phase 25
        "e-spinoff",  # phase 30
        "e-ticker",   # phase 40
        "e-status",   # phase 50
        "e-d2",       # next day
    ]
    assert phase_priority_for_event(
        ConversionEvent(
            effective_date=d1,
            predecessor=InstrumentRef(instrument_id=inst_id),
            successor=InstrumentRef(instrument_id=uuid4()),
            terminates_predecessor=True,
        )
    ) == 20
    assert phase_priority_for_event(
        ConversionEvent(
            effective_date=d1,
            predecessor=InstrumentRef(instrument_id=inst_id),
            successor=InstrumentRef(instrument_id=uuid4()),
            terminates_predecessor=False,
        )
    ) == 30


def test_planner_topologically_sorts_same_day_ticker_reuse_chain() -> None:
    d = date(2022, 6, 9)
    # Input intentionally reversed: FB->META arrives before META->MMAT!
    fb_to_meta = TickerChangeEvent(
        external_event_id="a-claim-meta",
        effective_date=d,
        listing=ListingRef(exchange="XNAS", ticker="FB"),
        new_ticker="META",
    )
    meta_to_mmat = TickerChangeEvent(
        external_event_id="z-release-meta",
        effective_date=d,
        listing=ListingRef(exchange="XNAS", ticker="META"),
        new_ticker="MMAT",
    )

    plan = CorporateActionPlanner().plan([fb_to_meta, meta_to_mmat])
    assert len(plan) == 2
    assert all(u.kind == "single" for u in plan)
    assert plan[0].events[0].external_event_id == "z-release-meta"
    assert plan[1].events[0].external_event_id == "a-claim-meta"


def test_planner_groups_same_day_circular_ticker_swaps() -> None:
    d = date(2022, 11, 14)
    swap_ab = TickerChangeEvent(
        external_event_id="swap-1",
        effective_date=d,
        listing=ListingRef(exchange="XNAS", ticker="AAA"),
        new_ticker="BBB",
    )
    swap_ba = TickerChangeEvent(
        external_event_id="swap-2",
        effective_date=d,
        listing=ListingRef(exchange="XNAS", ticker="BBB"),
        new_ticker="AAA",
    )
    # 3-way cycle on XNYS
    c1 = TickerChangeEvent(
        external_event_id="cyc-1",
        effective_date=d,
        listing=ListingRef(exchange="XNYS", ticker="X1"),
        new_ticker="X2",
    )
    c2 = TickerChangeEvent(
        external_event_id="cyc-2",
        effective_date=d,
        listing=ListingRef(exchange="XNYS", ticker="X2"),
        new_ticker="X3",
    )
    c3 = TickerChangeEvent(
        external_event_id="cyc-3",
        effective_date=d,
        listing=ListingRef(exchange="XNYS", ticker="X3"),
        new_ticker="X1",
    )

    plan = CorporateActionPlanner().plan([swap_ab, c1, swap_ba, c3, c2])
    assert len(plan) == 2
    assert plan[0].kind == "ticker_swap_group"
    assert {e.external_event_id for e in plan[0].events} == {"swap-1", "swap-2"}
    assert plan[1].kind == "ticker_swap_group"
    assert {e.external_event_id for e in plan[1].events} == {"cyc-1", "cyc-2", "cyc-3"}


def test_loader_parses_json_ndjson_csv_with_fault_isolation() -> None:
    # 1. NDJSON with one valid and one broken line
    ndjson = "\n".join(
        [
            json.dumps(
                {
                    "action_type": "ticker_change",
                    "external_event_id": "nd-1",
                    "effective_date": "2023-01-10",
                    "listing": {"exchange": "XNAS", "ticker": "OLD1"},
                    "new_ticker": "NEW1",
                }
            ),
            "{not valid json",
            json.dumps({"action_type": "ticker_change", "effective_date": "bad-date"}),
        ]
    ).encode("utf-8")
    events, quarantine = parse_corporate_action_bytes(
        ndjson,
        filename="events.ndjson",
        default_source="test_feed",
    )
    assert len(events) == 1
    assert events[0].source == "test_feed"
    assert events[0].action_type == CorporateActionType.TICKER_CHANGE
    assert len(quarantine) == 2
    assert all(q.failure_code == "CA_PARSE_ERROR" for q in quarantine)

    # 2. CSV with payload_json column
    csv_payload = json.dumps(
        {
            "action_type": "issuer_rename",
            "issuer": {"cik": "0000320193"},
            "legal_name": "Apple Inc.",
        }
    ).replace('"', '""')
    csv_bytes = (
        "source,external_event_id,effective_date,payload_json\n"
        f'sec_hist,csv-1,2007-01-09,"{csv_payload}"\n'
    ).encode()
    csv_events, csv_q = parse_corporate_action_bytes(csv_bytes, filename="events.csv")
    assert not csv_q
    assert len(csv_events) == 1
    assert isinstance(csv_events[0], IssuerRenameEvent)
    assert csv_events[0].external_event_id == "csv-1"


def test_canonical_mic_ranking_parity_decimal_and_cik_fingerprint_stability() -> None:
    # Shared canonical MIC ranking parity (XASE=3, ARCX=4)
    assert PRIMARY_MIC_RANK == MIC_PRIMARY_RANK
    assert PRIMARY_MIC_RANK["XASE"] < PRIMARY_MIC_RANK["ARCX"]

    # Decimal scale normalization: 0.5 vs 0.50 produce identical fingerprints
    pred_id = uuid4()
    succ_id = uuid4()
    m1 = MergerEvent(
        effective_date=date(2023, 5, 1),
        predecessor=InstrumentRef(instrument_id=pred_id),
        successor=InstrumentRef(instrument_id=succ_id),
        ratio=Decimal("0.5"),
    )
    m2 = MergerEvent(
        effective_date=date(2023, 5, 1),
        predecessor=InstrumentRef(instrument_id=pred_id),
        successor=InstrumentRef(instrument_id=succ_id),
        ratio=Decimal("0.500"),
    )
    assert m1.fingerprint_sha256() == m2.fingerprint_sha256()

    # CIK canonicalization: unpadded, CIK-prefixed, and 10-digit padded produce identical values/hashes
    r1 = IssuerRenameEvent(
        effective_date=date(2023, 1, 1),
        issuer=IssuerRef(cik="320193"),
        legal_name="Apple Inc.",
        cik="CIK0000320193",
    )
    r2 = IssuerRenameEvent(
        effective_date=date(2023, 1, 1),
        issuer=IssuerRef(cik="0000320193"),
        legal_name="Apple Inc.",
        cik="0000320193",
    )
    assert r1.issuer.cik == "0000320193"
    assert r1.cik == "0000320193"
    assert r1.fingerprint_sha256() == r2.fingerprint_sha256()


def test_status_update_rejects_mismatched_fields() -> None:
    with pytest.raises(ValidationError):
        StatusUpdateEvent(
            effective_date=date(2023, 1, 1),
            issuer=IssuerRef(issuer_id=uuid4()),
            issuer_status=IssuerStatus.INACTIVE,
            listing_status=ListingStatus.DELISTED,
        )
    with pytest.raises(ValidationError):
        StatusUpdateEvent(
            effective_date=date(2023, 1, 1),
            listing=ListingRef(listing_id=uuid4()),
            listing_status=ListingStatus.SUSPENDED,
            delisting_reason=DelistingReason.VOLUNTARY,
        )
    with pytest.raises(ValidationError):
        StatusUpdateEvent(
            effective_date=date(2023, 1, 1),
            instrument=InstrumentRef(instrument_id=uuid4()),
            instrument_status=InstrumentStatus.DELISTED,
            close_issuer_history=True,
        )


def test_planner_defers_transfer_and_spinoff_claiming_ticker_freed_in_phase40() -> None:
    d = date(2023, 6, 1)
    # Existing XNAS listing frees FOO -> BAR in Phase 40; same-day transfer claims (XNAS, FOO)
    release = TickerChangeEvent(
        external_event_id="rel-foo",
        effective_date=d,
        listing=ListingRef(exchange="XNAS", ticker="FOO"),
        new_ticker="BAR",
    )
    transfer = ExchangeTransferEvent(
        external_event_id="xfer-to-foo",
        effective_date=d,
        listing=ListingRef(exchange="XNYS", ticker="FOO"),
        new_exchange="XNAS",
    )
    spinoff = SpinoffEvent(
        external_event_id="spin-claims-baz",
        effective_date=d,
        parent=InstrumentRef(instrument_id=uuid4()),
        child_spec=SuccessorEntitySpec(
            new_issuer=NewIssuerSpec(legal_name="Child Co", cik="9990001"),
            security_identifiers=(
                NewSecurityIdentifierSpec(
                    identifier_type=SecurityIdentifierType.CUSIP,
                    identifier_value="111222333",
                ),
            ),
            listings=(NewListingSpec(exchange="XNAS", ticker="BAZ"),),
        ),
    )
    release_baz = TickerChangeEvent(
        external_event_id="rel-baz",
        effective_date=d,
        listing=ListingRef(exchange="XNAS", ticker="BAZ"),
        new_ticker="BAZ2",
    )

    plan = CorporateActionPlanner().plan([transfer, spinoff, release, release_baz])
    ordered_ids = [u.events[0].external_event_id for u in plan]
    assert ordered_ids.index("rel-foo") < ordered_ids.index("xfer-to-foo")
    assert ordered_ids.index("rel-baz") < ordered_ids.index("spin-claims-baz")

    # Verify causal keys include child_spec & transfer destination
    spin_keys = causal_keys_for_event(spinoff)
    assert "issuer:cik:0009990001" in spin_keys
    assert "instrument:CUSIP:111222333" in spin_keys
    assert "listing:ticker:XNAS:BAZ" in spin_keys
    assert "listing:ticker:XNAS:FOO" in causal_keys_for_event(transfer)


def test_loader_fault_isolation_on_corrupt_files_and_csv_edge_cases() -> None:
    # 1. Invalid UTF-8 bytes quarantined instead of raising
    events, q = parse_corporate_action_bytes(b"\xff\xfe", filename="bad.json", default_source="s")
    assert not events and len(q) == 1 and q[0].failure_code == "CA_PARSE_ERROR"

    # 2. Malformed JSON quarantined
    events, q = parse_corporate_action_bytes(b"{broken", filename="bad.json", default_source="s")
    assert not events and len(q) == 1 and q[0].failure_code == "CA_PARSE_ERROR"

    # 3. Non-list / non-events JSON root quarantined
    events, q = parse_corporate_action_bytes(b'{"foo": 1}', filename="bad.json", default_source="s")
    assert not events and len(q) == 1 and q[0].failure_code == "CA_PARSE_ERROR"

    # 4. CSV overflow columns quarantined; flat "null" literal normalized to None
    csv_text = (
        b"action_type,external_event_id,effective_date,listing,new_ticker,old_ticker\n"
        b'ticker_change,ok-1,2023-01-05,"{""exchange"":""XNAS"",""ticker"":""AAA""}",BBB,null\n'
        b"ticker_change,bad-overflow,2023-01-05,{},CCC,DDD,EXTRA_COL\n"
    )
    events, q = parse_corporate_action_bytes(csv_text, filename="flat.csv", default_source="csvs")
    assert len(events) == 1
    assert isinstance(events[0], TickerChangeEvent)
    assert events[0].old_ticker is None
    assert len(q) == 1 and q[0].failure_code == "CA_PARSE_ERROR"
