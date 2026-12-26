"""Offline unit tests for SEC EDGAR and OpenFIGI normalization and assembly modules."""

from __future__ import annotations

from datetime import UTC, date, datetime

import pytest

from sw.core.ingestion.models import QuarantineEvent
from sw.security_master.domain.enums import SecurityType
from sw.security_master.ingestion.config import DEFAULT_CORE_FILING_TYPES
from sw.security_master.ingestion.models import SecTickerEntry
from sw.security_master.ingestion.normalization import (
    classify_openfigi_security_type,
    compute_issuer_input_fingerprint,
    extract_earliest_filing_date,
    extract_fallback_ticker_entries_from_submissions,
    extract_share_class,
    lookup_key_for_ticker_entry,
    map_openfigi_exch_code_to_mic,
    map_sec_exchange_to_mic,
    normalize_cik,
    normalize_former_names,
    normalize_sec_country,
    normalize_sec_ticker,
    parse_company_tickers_exchange,
    parse_filings_columnar,
    parse_sec_submissions,
    sec_ticker_to_openfigi_candidates,
)


def test_normalize_cik_padding_and_validation() -> None:
    assert normalize_cik(320193) == "0000320193"
    assert normalize_cik("320193") == "0000320193"
    assert normalize_cik("0000320193") == "0000320193"
    assert normalize_cik("CIK0001652044") == "0001652044"

    for bad in ("", "   ", "ABC", "-1", "12345678901", -5, True):
        with pytest.raises((ValueError, TypeError)):
            normalize_cik(bad)  # type: ignore[arg-type]


def test_normalize_sec_country_us_precedence_and_foreign_codes() -> None:
    # US states that collide with ISO codes must map to US in SEC EDGAR.
    assert normalize_sec_country("DE") == "US"
    assert normalize_sec_country("CA") == "US"
    assert normalize_sec_country("NY") == "US"
    assert normalize_sec_country("IN") == "US"
    # SEC foreign jurisdiction codes
    assert normalize_sec_country("A6") == "CA"
    assert normalize_sec_country("X0") == "GB"
    assert normalize_sec_country("E9") == "KY"
    assert normalize_sec_country("L2") == "IE"
    assert normalize_sec_country("2M") == "DE"
    assert normalize_sec_country("F4") == "CN"
    # Empty / unknown
    assert normalize_sec_country(None) is None
    assert normalize_sec_country("") is None
    assert normalize_sec_country("ZZ") is None


def test_operating_mic_and_currency_mapping() -> None:
    for code in ("UW", "UQ", "UR"):
        info = map_openfigi_exch_code_to_mic(code)
        assert info is not None
        assert info.mic == "XNAS"
        assert info.currency == "USD"

    assert map_openfigi_exch_code_to_mic("UN").mic == "XNYS"  # type: ignore[union-attr]
    assert map_openfigi_exch_code_to_mic("UA").mic == "XASE"  # type: ignore[union-attr]
    assert map_openfigi_exch_code_to_mic("UP").mic == "ARCX"  # type: ignore[union-attr]
    assert map_openfigi_exch_code_to_mic("UF").mic == "BATS"  # type: ignore[union-attr]
    assert map_openfigi_exch_code_to_mic("PQ").mic == "OTCM"  # type: ignore[union-attr]
    # Composite 'US' must NOT map to a venue Operating MIC.
    assert map_openfigi_exch_code_to_mic("US") is None

    assert map_sec_exchange_to_mic("Nasdaq").mic == "XNAS"  # type: ignore[union-attr]
    assert map_sec_exchange_to_mic("NYSE").mic == "XNYS"  # type: ignore[union-attr]
    assert map_sec_exchange_to_mic("NYSE American").mic == "XASE"  # type: ignore[union-attr]
    assert map_sec_exchange_to_mic("NYSE Arca").mic == "ARCX"  # type: ignore[union-attr]
    assert map_sec_exchange_to_mic("CBOE").mic == "BATS"  # type: ignore[union-attr]
    assert map_sec_exchange_to_mic("OTC").mic == "OTCM"  # type: ignore[union-attr]
    assert map_sec_exchange_to_mic("UNKNOWN_VENUE") is None


def test_sec_to_openfigi_ticker_symbology() -> None:
    assert normalize_sec_ticker(" brk-b ") == "BRK-B"
    assert sec_ticker_to_openfigi_candidates("AAPL") == ["AAPL"]
    assert sec_ticker_to_openfigi_candidates("BRK-B") == ["BRK/B", "BRK.B", "BRK-B"]
    assert sec_ticker_to_openfigi_candidates("BRK.B") == ["BRK/B", "BRK.B"]
    assert sec_ticker_to_openfigi_candidates("BAC-PL") == ["BAC PR L", "BAC/PL", "BAC-PL"]
    assert sec_ticker_to_openfigi_candidates("SPAC-WT") == ["SPAC WS", "SPAC/WS", "SPAC-WT"]


def test_openfigi_security_type_mapping_and_share_class() -> None:
    assert classify_openfigi_security_type("Common Stock").security_type == SecurityType.COMMON_STOCK
    assert classify_openfigi_security_type("REIT").security_type == SecurityType.COMMON_STOCK
    assert classify_openfigi_security_type("Tracking Stk").security_type == SecurityType.COMMON_STOCK
    assert (
        classify_openfigi_security_type("Preferred Stock").security_type
        == SecurityType.PREFERRED_STOCK
    )
    assert classify_openfigi_security_type("ADR").security_type == SecurityType.ADR
    assert classify_openfigi_security_type("ETP").security_type == SecurityType.ETF
    assert classify_openfigi_security_type("Bond").security_type == SecurityType.DEBT

    for unsupported in ("Warrant", "Right", "Unit", "Closed-End Fund", "Equity WRT"):
        res = classify_openfigi_security_type(unsupported)
        assert not res.is_supported
        assert res.security_type is None
        assert res.unsupported_reason is not None

    assert extract_share_class(name="ALPHABET INC-CL A") == "Class A"
    assert extract_share_class(name="BERKSHIRE HATHAWAY INC-CLASS B") == "Class B"
    assert extract_share_class(ticker="BRK-B") == "Class B"
    assert extract_share_class(name="APPLE INC", ticker="AAPL") is None


def test_former_names_clamping_dedup_and_zero_length_drop() -> None:
    former = [
        {"name": "ZERO DAY CORP", "from": "1995-05-01T00:00:00.000Z", "to": "1995-05-01T00:00:00.000Z"},
        {"name": "INVERTED CORP", "from": "1998-01-01", "to": "1997-01-01"},
        {"name": "APPLE COMPUTER INC", "from": "1996-01-01T00:00:00.000Z", "to": "2002-01-01T00:00:00.000Z"},
        {"name": "APPLE COMPUTER INC", "from": "2001-06-01T00:00:00.000Z", "to": "2007-01-09T00:00:00.000Z"},
        {"name": "APPLE COMPUTER HOLDINGS", "from": "2006-01-01", "to": "2007-06-01"},
    ]
    segments, current_start = normalize_former_names(
        former,
        current_legal_name="Apple Inc.",
        earliest_filing_date=date(1994, 1, 26),
        as_of_date=date(2025, 1, 1),
    )
    assert len(segments) == 2
    # Earliest segment anchored to earliest_filing_date (1994-01-26), clamped at overlap 2006-01-01.
    assert segments[0].legal_name == "APPLE COMPUTER INC"
    assert segments[0].valid_from == date(1994, 1, 26)
    assert segments[0].valid_to == date(2006, 1, 1)
    assert segments[1].legal_name == "APPLE COMPUTER HOLDINGS"
    assert segments[1].valid_from == date(2006, 1, 1)
    assert segments[1].valid_to == date(2007, 6, 1)
    assert current_start == date(2007, 6, 1)
    for seg in segments:
        assert seg.valid_from < seg.valid_to


def test_extract_earliest_filing_date_uses_paginated_filing_from() -> None:
    submissions = {
        "filings": {
            "recent": {
                "filingDate": ["2024-11-01", "2023-08-04", "2022-01-28"],
            },
            "files": [
                {
                    "name": "CIK0000320193-submissions-001.json",
                    "filingFrom": "2010-01-05",
                    "filingTo": "2021-12-31",
                },
                {
                    "name": "CIK0000320193-submissions-002.json",
                    "filingFrom": "1994-01-26",
                    "filingTo": "2010-01-04",
                },
            ],
        }
    }
    assert extract_earliest_filing_date(submissions) == date(1994, 1, 26)


def test_parse_sec_submissions_paginated_earliest_anchors_former_names_and_dedups_synthesized() -> None:
    """Paginated-only earliest filing date anchors formerNames, and duplicate accessions don't double-count."""
    submissions = {
        "cik": "0000320193",
        "name": "Apple Inc.",
        "stateOfIncorporation": "CA",
        "formerNames": [
            {"name": "APPLE COMPUTER INC", "from": "1996-01-01", "to": "2007-01-09"},
        ],
        "filings": {
            "recent": {
                "accessionNumber": ["0000320193-99-000001"],
                "form": ["10-K"],
                "filingDate": ["1999-12-22"],
                "reportDate": ["1999-09-25"],
                "acceptanceDateTime": [""],
                "primaryDocument": ["aapl-1999.txt"],
            },
            "files": [],  # Intentionally missing filingFrom metadata
        },
    }
    paginated_page = {
        "accessionNumber": ["0000320193-99-000001", "0000320193-94-000001"],
        "form": ["10-K", "10-K"],
        "filingDate": ["1999-12-22", "1994-01-26"],
        "reportDate": ["1999-09-25", "1993-09-24"],
        "acceptanceDateTime": ["", ""],
        "primaryDocument": ["aapl-1999.txt", "aapl-1994.txt"],
    }

    parsed = parse_sec_submissions(
        submissions,
        as_of_date=date(2025, 1, 15),
        paginated_payloads=[paginated_page],
        allowed_filing_types=DEFAULT_CORE_FILING_TYPES,
    )
    assert parsed.earliest_filing_date == date(1994, 1, 26)
    assert len(parsed.former_names) == 1
    # Must be anchored to the paginated-only earliest filing date (1994-01-26), not 1996-01-01!
    assert parsed.former_names[0].valid_from == date(1994, 1, 26)
    assert parsed.former_names[0].valid_to == date(2007, 1, 9)
    # 2 unique filings (1999 duplicate deduplicated) -> synthesized count must be 2, not 3!
    assert len(parsed.filings) == 2
    assert parsed.filings_synthesized_accepted_at == 2


def test_parse_filings_eod_et_fallback_vs_strict_mode() -> None:
    columnar = {
        "accessionNumber": [
            "0000320193-24-000001",
            "0000320193-99-000001",
            "0000320193-99-000002",
            "0000320193-24-000099",
        ],
        "form": ["10-K", "10-K", "10-Q", "4"],
        "filingDate": ["2024-11-01", "1999-12-22", "1999-07-15", "2024-11-02"],
        "reportDate": ["2024-09-28", "1999-09-25", "1999-06-26", ""],
        "acceptanceDateTime": ["2024-11-01T16:30:12.000Z", "", "", "2024-11-02T20:00:00.000Z"],
        "primaryDocument": ["aapl-20240928.htm", "aapl-1999.txt", "", "form4.xml"],
    }

    # Default mode: filters out Form 4, synthesizes EST (+5h) & EDT (+4h) EOD UTC timestamps.
    filings, syn_count = parse_filings_columnar(
        columnar,
        cik_10="0000320193",
        allowed_filing_types=DEFAULT_CORE_FILING_TYPES,
        require_accepted_at=False,
    )
    assert len(filings) == 3
    assert syn_count == 2
    assert filings[0].accepted_at == datetime(2024, 11, 1, 16, 30, 12, tzinfo=UTC)
    assert (
        filings[0].source_url
        == "https://www.sec.gov/Archives/edgar/data/320193/000032019324000001/aapl-20240928.htm"
    )
    # Dec 22, 1999 is EST (UTC-5) -> 1999-12-23 04:59:59 UTC
    assert filings[1].accepted_at == datetime(1999, 12, 23, 4, 59, 59, tzinfo=UTC)
    assert filings[1].synthesized_accepted_at is True
    # Jul 15, 1999 is EDT (UTC-4) -> 1999-07-16 03:59:59 UTC
    assert filings[2].accepted_at == datetime(1999, 7, 16, 3, 59, 59, tzinfo=UTC)

    # Strict mode: drops blanks and records MISSING_ACCEPTED_AT warnings.
    quarantine: list[QuarantineEvent] = []
    strict_filings, strict_syn = parse_filings_columnar(
        columnar,
        cik_10="0000320193",
        allowed_filing_types=None,
        require_accepted_at=True,
        quarantine_out=quarantine,
    )
    assert len(strict_filings) == 2  # 10-K + Form 4 (all forms enabled)
    assert strict_syn == 0
    assert len(quarantine) == 2
    assert all(ev.failure_code == "MISSING_ACCEPTED_AT" for ev in quarantine)


def test_parse_company_tickers_exchange_and_assembler_helpers() -> None:
    payload = {
        "fields": ["cik", "name", "ticker", "exchange"],
        "data": [
            [320193, "Apple Inc.", "AAPL", "Nasdaq"],
            [1067983, "BERKSHIRE HATHAWAY INC", "BRK-B", "NYSE"],
        ],
    }
    entries = parse_company_tickers_exchange(payload)
    assert len(entries) == 2
    assert entries[0].cik == "0000320193"
    assert entries[0].ticker == "AAPL"
    assert entries[1].cik == "0001067983"
    assert entries[1].ticker == "BRK-B"

    # lookup_key_for_ticker_entry maps SEC labels directly
    brk_key = lookup_key_for_ticker_entry(entries[1])
    assert brk_key.id_value == "BRK/B"
    assert brk_key.exch_code == "UN"

    # Fallback ticker extraction from submissions JSON deduplicates entries
    fallback = extract_fallback_ticker_entries_from_submissions(
        "0000320193",
        {"name": "Apple Inc.", "tickers": ["aapl", "AAPL"], "exchanges": ["Nasdaq", "Nasdaq"]},
    )
    assert fallback == [
        SecTickerEntry(cik="0000320193", name="Apple Inc.", ticker="AAPL", exchange="Nasdaq")
    ]

    fp1 = compute_issuer_input_fingerprint(
        parser_version="v1",
        submissions_sha256="abc",
        paginated_sha256s=["p2", "p1"],
        ticker_entries=fallback,
        skip_openfigi=False,
        openfigi_hashes=[("k", "h")],
        allowed_filing_types=DEFAULT_CORE_FILING_TYPES,
        require_accepted_at=False,
    )
    fp2 = compute_issuer_input_fingerprint(
        parser_version="v1",
        submissions_sha256="abc",
        paginated_sha256s=["p1", "p2"],
        ticker_entries=fallback,
        skip_openfigi=False,
        openfigi_hashes=[("k", "h")],
        allowed_filing_types=DEFAULT_CORE_FILING_TYPES,
        require_accepted_at=False,
    )
    assert fp1 == fp2
