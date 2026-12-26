"""SEC EDGAR JSON parsers (company_tickers_exchange, submissions, formerNames, filings)."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, time
from typing import Any
from zoneinfo import ZoneInfo

from sw.core.ingestion.enums import QuarantineSeverity, QuarantineStage
from sw.core.ingestion.models import QuarantineEvent
from sw.security_master.ingestion.models import (
    FormerNameSegment,
    NormalizedFiling,
    NormalizedIssuer,
    SecTickerEntry,
)
from sw.security_master.ingestion.normalization.cik import normalize_cik
from sw.security_master.ingestion.normalization.country import normalize_sec_country
from sw.security_master.ingestion.normalization.ticker import normalize_sec_ticker

_US_EASTERN = ZoneInfo("America/New_York")


def _parse_iso_date(value: Any) -> date | None:
    if not value or not isinstance(value, str):
        return None
    raw = value.strip()
    if not raw:
        return None
    # Handle full timestamps like '2007-01-09T00:00:00.000Z' as well as 'YYYY-MM-DD'.
    date_part = raw[:10]
    try:
        return date.fromisoformat(date_part)
    except ValueError:
        return None


def _parse_acceptance_datetime(value: Any) -> datetime | None:
    if not value or not isinstance(value, str):
        return None
    raw = value.strip()
    if not raw:
        return None
    try:
        parsed = datetime.fromisoformat(raw)
    except ValueError:
        return None
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        return parsed.replace(tzinfo=UTC)
    return parsed.astimezone(UTC)


@dataclass
class _MutableSegment:
    """Internal mutable interval used while clamping overlapping formerNames."""

    start: date
    end: date
    name: str


def synthesize_conservative_accepted_at(filing_date: date) -> datetime:
    """Synthesize a conservative 23:59:59 America/New_York -> UTC timestamp to avoid look-ahead bias."""
    et_eod = datetime.combine(filing_date, time(23, 59, 59), tzinfo=_US_EASTERN)
    return et_eod.astimezone(UTC)


def parse_company_tickers_exchange(payload: dict[str, Any]) -> list[SecTickerEntry]:
    """Parse SEC company_tickers_exchange.json into normalized SecTickerEntry records."""
    fields = payload.get("fields")
    rows = payload.get("data")
    if not isinstance(fields, list) or not isinstance(rows, list):
        raise TypeError("company_tickers_exchange payload missing 'fields' or 'data' lists")

    idx_map = {str(name).lower(): i for i, name in enumerate(fields)}
    for required in ("cik", "name", "ticker"):
        if required not in idx_map:
            raise ValueError(f"company_tickers_exchange missing required field {required!r}")

    cik_i = idx_map["cik"]
    name_i = idx_map["name"]
    ticker_i = idx_map["ticker"]
    exch_i = idx_map.get("exchange")

    entries: list[SecTickerEntry] = []
    for row in rows:
        if not isinstance(row, list):
            continue
        raw_cik = row[cik_i] if cik_i < len(row) else None
        raw_name = row[name_i] if name_i < len(row) else None
        raw_ticker = row[ticker_i] if ticker_i < len(row) else None
        raw_exch = row[exch_i] if (exch_i is not None and exch_i < len(row)) else None
        if raw_cik is None or not raw_ticker or not raw_name:
            continue
        try:
            cik_10 = normalize_cik(raw_cik)
            ticker = normalize_sec_ticker(str(raw_ticker))
        except ValueError:
            continue
        legal_name = " ".join(str(raw_name).strip().split())
        if not legal_name:
            continue
        exchange = str(raw_exch).strip() if raw_exch else None
        entries.append(
            SecTickerEntry(
                cik=cik_10,
                name=legal_name,
                ticker=ticker,
                exchange=exchange or None,
            )
        )
    return entries


def extract_earliest_filing_date(submissions_json: dict[str, Any]) -> date | None:
    """Compute true earliest SEC filing_date across filings.recent AND filings.files[].filingFrom."""
    filings = submissions_json.get("filings")
    if not isinstance(filings, dict):
        return None

    dates: list[date] = []
    recent = filings.get("recent")
    if isinstance(recent, dict):
        raw_dates = recent.get("filingDate")
        if isinstance(raw_dates, list):
            for raw in raw_dates:
                parsed = _parse_iso_date(raw)
                if parsed is not None:
                    dates.append(parsed)

    archive_files = filings.get("files")
    if isinstance(archive_files, list):
        for entry in archive_files:
            if isinstance(entry, dict):
                parsed = _parse_iso_date(entry.get("filingFrom"))
                if parsed is not None:
                    dates.append(parsed)

    return min(dates) if dates else None


def normalize_former_names(
    former_names: Sequence[dict[str, Any]] | None,
    *,
    current_legal_name: str,
    earliest_filing_date: date | None,
    as_of_date: date,
) -> tuple[list[FormerNameSegment], date]:
    """Normalize SEC formerNames into strictly half-open [valid_from, valid_to) segments.

    Returns ``(segments, current_valid_from)`` where:
    - All segments are non-overlapping with ``valid_from < valid_to <= current_valid_from``.
    - Adjacent duplicate names are collapsed.
    - Zero-length (``from == to``) or inverted segments are dropped after clamping.
    - The earliest segment is anchored to ``min(earliest formerNames.from, earliest_filing_date)``.
    """
    raw_items: list[tuple[date, date, str]] = []
    for entry in former_names or ():
        if not isinstance(entry, dict):
            continue
        name = " ".join(str(entry.get("name") or "").strip().split())
        if not name:
            continue
        start = _parse_iso_date(entry.get("from"))
        end = _parse_iso_date(entry.get("to"))
        if start is None or end is None:
            continue
        if end <= start:
            # Drop zero-length or inverted SEC metadata intervals.
            continue
        raw_items.append((start, end, name))

    if not raw_items:
        anchor = earliest_filing_date or as_of_date
        return [], anchor

    raw_items.sort(key=lambda item: (item[0], item[1]))

    # Clamp overlapping intervals and collapse adjacent duplicate names.
    clamped: list[_MutableSegment] = []
    for start, end, name in raw_items:
        if clamped:
            prev = clamped[-1]
            if prev.name.casefold() == name.casefold() and start <= prev.end:
                # Merge contiguous or overlapping duplicate name intervals.
                prev.end = max(prev.end, end)
                continue
            if start < prev.end:
                # Clamp previous interval end to new interval's start if valid; else advance start.
                if start > prev.start:
                    prev.end = start
                else:
                    start = prev.end
        if end <= start:
            continue
        clamped.append(_MutableSegment(start=start, end=end, name=name))

    # Drop trailing segments whose name already matches current_legal_name (they belong to current).
    while clamped and clamped[-1].name.casefold() == current_legal_name.casefold():
        popped = clamped.pop()
        if not clamped:
            anchor = min(popped.start, earliest_filing_date) if earliest_filing_date else popped.start
            return [], anchor

    if not clamped:
        anchor = earliest_filing_date or as_of_date
        return [], anchor

    # Anchor earliest historical segment to min(earliest formerNames.from, earliest_filing_date).
    if earliest_filing_date is not None and earliest_filing_date < clamped[0].start:
        clamped[0].start = earliest_filing_date

    # Cap end dates at as_of_date if SEC has a future-dated metadata artifact.
    segments: list[FormerNameSegment] = []
    for seg in clamped:
        capped_end = min(seg.end, as_of_date) if seg.end > as_of_date else seg.end
        if capped_end <= seg.start:
            continue
        segments.append(
            FormerNameSegment(legal_name=seg.name, valid_from=seg.start, valid_to=capped_end)
        )

    if not segments:
        anchor = earliest_filing_date or as_of_date
        return [], anchor

    current_valid_from = segments[-1].valid_to
    return segments, current_valid_from


def _build_sec_filing_url(cik_10: str, accession_number: str, primary_document: str | None) -> str | None:
    if not primary_document:
        return None
    doc = primary_document.strip()
    if not doc:
        return None
    cik_int = int(cik_10)
    acc_nodash = accession_number.replace("-", "")
    return f"https://www.sec.gov/Archives/edgar/data/{cik_int}/{acc_nodash}/{doc}"


def parse_filings_columnar(
    columnar: dict[str, Any],
    *,
    cik_10: str,
    allowed_filing_types: frozenset[str] | None,
    require_accepted_at: bool = False,
    quarantine_out: list[QuarantineEvent] | None = None,
) -> tuple[list[NormalizedFiling], int]:
    """Parse SEC columnar filing arrays (filings.recent or submissions-NNN.json)."""
    accessions = columnar.get("accessionNumber")
    forms = columnar.get("form")
    filing_dates = columnar.get("filingDate")
    if not (isinstance(accessions, list) and isinstance(forms, list) and isinstance(filing_dates, list)):
        return [], 0

    report_dates = columnar.get("reportDate") or []
    accepted_times = columnar.get("acceptanceDateTime") or []
    primary_docs = columnar.get("primaryDocument") or []

    count = min(len(accessions), len(forms), len(filing_dates))
    parsed_filings: list[NormalizedFiling] = []
    synthesized_count = 0

    for i in range(count):
        raw_acc = accessions[i]
        raw_form = forms[i]
        raw_fdate = filing_dates[i]
        if not raw_acc or not raw_form or not raw_fdate:
            continue

        filing_type = str(raw_form).strip().upper()
        if not filing_type:
            continue
        if allowed_filing_types is not None and filing_type not in allowed_filing_types:
            continue

        accession = str(raw_acc).strip()
        if not accession:
            continue

        filing_date = _parse_iso_date(raw_fdate)
        if filing_date is None:
            continue

        period_end = _parse_iso_date(report_dates[i]) if i < len(report_dates) else None
        raw_accepted = accepted_times[i] if i < len(accepted_times) else None
        accepted_at = _parse_acceptance_datetime(raw_accepted)
        synthesized = False

        if accepted_at is None:
            if require_accepted_at:
                if quarantine_out is not None:
                    quarantine_out.append(
                        QuarantineEvent(
                            source="sec_edgar",
                            entity_key=f"{cik_10}:{accession}",
                            stage=QuarantineStage.PARSE,
                            severity=QuarantineSeverity.WARNING,
                            failure_code="MISSING_ACCEPTED_AT",
                            detail=(
                                f"Filing {accession} ({filing_type}, {filing_date}) missing "
                                "acceptanceDateTime under --require-accepted-at"
                            ),
                            payload_json={
                                "cik": cik_10,
                                "accession_number": accession,
                                "filing_type": filing_type,
                                "filing_date": filing_date.isoformat(),
                            },
                        )
                    )
                continue
            accepted_at = synthesize_conservative_accepted_at(filing_date)
            synthesized = True
            synthesized_count += 1

        primary_doc = primary_docs[i] if i < len(primary_docs) else None
        source_url = _build_sec_filing_url(
            cik_10,
            accession,
            str(primary_doc) if primary_doc is not None else None,
        )

        parsed_filings.append(
            NormalizedFiling(
                accession_number=accession,
                filing_type=filing_type,
                period_end_date=period_end,
                filing_date=filing_date,
                accepted_at=accepted_at,
                source_url=source_url,
                synthesized_accepted_at=synthesized,
            )
        )

    return parsed_filings, synthesized_count


def _extract_country_from_submissions(submissions_json: dict[str, Any]) -> str | None:
    """Resolve issuer ISO-3166-1 alpha-2 country from stateOfIncorporation or addresses."""
    state_inc = submissions_json.get("stateOfIncorporation")
    country = normalize_sec_country(state_inc if isinstance(state_inc, str) else None)
    if country is not None:
        return country

    addresses = submissions_json.get("addresses")
    if isinstance(addresses, dict):
        for key in ("business", "mailing"):
            addr = addresses.get(key)
            if isinstance(addr, dict):
                code = addr.get("stateOrCountry")
                country = normalize_sec_country(code if isinstance(code, str) else None)
                if country is not None:
                    return country
    return None


def parse_sec_submissions(
    submissions_json: dict[str, Any],
    *,
    as_of_date: date,
    paginated_payloads: Sequence[dict[str, Any]] = (),
    allowed_filing_types: frozenset[str] | None = None,
    require_accepted_at: bool = False,
    quarantine_out: list[QuarantineEvent] | None = None,
    filings_backfilled: bool = False,
) -> NormalizedIssuer:
    """Parse primary SEC submissions JSON (+ optional paginated archives) into NormalizedIssuer."""
    raw_cik = submissions_json.get("cik")
    if raw_cik is None:
        raise ValueError("SEC submissions payload missing 'cik'")
    cik_10 = normalize_cik(raw_cik)

    raw_name = submissions_json.get("name")
    legal_name = " ".join(str(raw_name or "").strip().split())
    if not legal_name:
        raise ValueError(f"SEC submissions payload for CIK {cik_10} missing 'name'")

    country = _extract_country_from_submissions(submissions_json)
    earliest_filing_date = extract_earliest_filing_date(submissions_json)

    all_filings_by_acc: dict[str, NormalizedFiling] = {}

    filings_node = submissions_json.get("filings")
    if isinstance(filings_node, dict) and isinstance(filings_node.get("recent"), dict):
        recent_filings, _ = parse_filings_columnar(
            filings_node["recent"],
            cik_10=cik_10,
            allowed_filing_types=allowed_filing_types,
            require_accepted_at=require_accepted_at,
            quarantine_out=quarantine_out,
        )
        for filing in recent_filings:
            all_filings_by_acc.setdefault(filing.accession_number, filing)

    for page_payload in paginated_payloads:
        if not isinstance(page_payload, dict):
            continue
        page_filings, _ = parse_filings_columnar(
            page_payload,
            cik_10=cik_10,
            allowed_filing_types=allowed_filing_types,
            require_accepted_at=require_accepted_at,
            quarantine_out=quarantine_out,
        )
        for filing in page_filings:
            all_filings_by_acc.setdefault(filing.accession_number, filing)

    # Update earliest_filing_date before normalizing formerNames so paginated-only earliest dates
    # anchor the first historical name segment.
    if all_filings_by_acc:
        parsed_min = min(f.filing_date for f in all_filings_by_acc.values())
        if earliest_filing_date is None or parsed_min < earliest_filing_date:
            earliest_filing_date = parsed_min

    former_segments, _ = normalize_former_names(
        submissions_json.get("formerNames"),
        current_legal_name=legal_name,
        earliest_filing_date=earliest_filing_date,
        as_of_date=as_of_date,
    )

    synthesized_total = sum(
        1 for filing in all_filings_by_acc.values() if filing.synthesized_accepted_at
    )

    return NormalizedIssuer(
        cik=cik_10,
        legal_name=legal_name,
        country=country,
        former_names=tuple(former_segments),
        earliest_filing_date=earliest_filing_date,
        instruments=(),
        filings=tuple(all_filings_by_acc.values()),
        filings_synthesized_accepted_at=synthesized_total,
        filings_backfilled=filings_backfilled,
    )
