"""Declarative MarketWorld & corporate-action file builders for security_master acceptance."""

from __future__ import annotations

import csv
import io
import json
from dataclasses import dataclass, field
from typing import Any

from sw.security_master.acceptance.fakes import FakeOpenFigiServer, FakeSecEdgarServer
from sw.security_master.ingestion.normalization.cik import normalize_cik
from sw.security_master.ingestion.normalization.ticker import sec_ticker_to_openfigi_candidates


@dataclass(frozen=True)
class FilingSpec:
    """Declarative SEC filing row used to build submissions JSON."""

    accession_number: str
    form: str
    filing_date: str
    report_date: str = ""
    accepted_at: str = ""
    primary_document: str = "filing.htm"


@dataclass(frozen=True)
class FormerNameSpec:
    """Declarative SEC formerNames interval."""

    name: str
    from_date: str
    to_date: str


@dataclass(frozen=True)
class PaginatedFilingsSpec:
    """Declarative SEC paginated historical archive (CIK{cik}-submissions-{nnn}.json)."""

    filename: str
    filing_from: str
    filing_to: str
    filings: tuple[FilingSpec, ...] = ()


@dataclass(frozen=True)
class TickerListingSpec:
    """Declarative ticker/exchange row plus optional OpenFIGI mapping response items."""

    ticker: str
    sec_exchange: str
    openfigi_items: tuple[dict[str, Any], ...] = ()
    openfigi_exch_code: str | None = None
    in_company_tickers: bool = True
    in_submissions_fallback: bool = False


@dataclass
class CompanySpec:
    """Mutable declarative company state published to FakeSecEdgarServer & FakeOpenFigiServer."""

    cik: str
    legal_name: str
    state_of_incorporation: str = "DE"
    former_names: list[FormerNameSpec] = field(default_factory=list)
    recent_filings: list[FilingSpec] = field(default_factory=list)
    paginated_pages: list[PaginatedFilingsSpec] = field(default_factory=list)
    listings: list[TickerListingSpec] = field(default_factory=list)

    def __post_init__(self) -> None:
        self.cik = normalize_cik(self.cik)


def make_openfigi_item(
    *,
    ticker: str,
    name: str,
    exch_code: str,
    figi: str,
    composite_figi: str,
    share_class_figi: str,
    security_type: str = "Common Stock",
    security_type2: str | None = None,
) -> dict[str, Any]:
    """Construct a realistic OpenFIGI /v3/mapping data entry."""
    item: dict[str, Any] = {
        "figi": figi,
        "compositeFIGI": composite_figi,
        "shareClassFIGI": share_class_figi,
        "ticker": ticker,
        "name": name,
        "exchCode": exch_code,
        "securityType": security_type,
    }
    if security_type2 is not None:
        item["securityType2"] = security_type2
    return item


def _build_columnar_filings(filings: list[FilingSpec] | tuple[FilingSpec, ...]) -> dict[str, list[str]]:
    return {
        "accessionNumber": [f.accession_number for f in filings],
        "form": [f.form for f in filings],
        "filingDate": [f.filing_date for f in filings],
        "reportDate": [f.report_date for f in filings],
        "acceptanceDateTime": [f.accepted_at for f in filings],
        "primaryDocument": [f.primary_document for f in filings],
    }


class MarketWorld:
    """Stateful synthetic market universe compiled into fake SEC EDGAR & OpenFIGI servers."""

    def __init__(self) -> None:
        self._companies: dict[str, CompanySpec] = {}
        self._raw_overrides: dict[str, bytes] = {}
        self._extra_openfigi: dict[tuple[str, str | None], list[dict[str, Any]]] = {}

    def add_company(self, company: CompanySpec) -> CompanySpec:
        self._companies[company.cik] = company
        return company

    def company(self, cik: str) -> CompanySpec:
        return self._companies[normalize_cik(cik)]

    def set_raw_submissions_override(self, cik: str, raw_bytes: bytes) -> None:
        """Override a CIK's submissions endpoint with arbitrary raw bytes (e.g., corrupt JSON)."""
        self._raw_overrides[normalize_cik(cik)] = raw_bytes

    def add_filing(self, cik: str, filing: FilingSpec) -> None:
        self.company(cik).recent_filings.insert(0, filing)

    def rename_company(
        self,
        cik: str,
        new_legal_name: str,
        *,
        previous_from: str,
        previous_to: str,
    ) -> None:
        comp = self.company(cik)
        comp.former_names.append(
            FormerNameSpec(name=comp.legal_name, from_date=previous_from, to_date=previous_to)
        )
        comp.legal_name = new_legal_name

    def remove_from_company_tickers(self, cik: str) -> None:
        comp = self.company(cik)
        comp.listings = [
            TickerListingSpec(
                ticker=lst.ticker,
                sec_exchange=lst.sec_exchange,
                openfigi_items=lst.openfigi_items,
                openfigi_exch_code=lst.openfigi_exch_code,
                in_company_tickers=False,
                in_submissions_fallback=lst.in_submissions_fallback,
            )
            for lst in comp.listings
        ]

    def register_openfigi_items(
        self,
        sec_ticker: str,
        items: list[dict[str, Any]],
        *,
        exch_code: str | None = None,
    ) -> None:
        bbg_ticker = sec_ticker_to_openfigi_candidates(sec_ticker)[0]
        self._extra_openfigi[(bbg_ticker, exch_code)] = list(items)

    def build_submissions_json(self, company: CompanySpec) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "cik": company.cik,
            "name": company.legal_name,
            "stateOfIncorporation": company.state_of_incorporation,
            "formerNames": [
                {"name": fn.name, "from": fn.from_date, "to": fn.to_date}
                for fn in company.former_names
            ],
            "filings": {
                "recent": _build_columnar_filings(company.recent_filings),
                "files": [
                    {
                        "name": page.filename,
                        "filingFrom": page.filing_from,
                        "filingTo": page.filing_to,
                    }
                    for page in company.paginated_pages
                ],
            },
        }
        fallback_listings = [lst for lst in company.listings if lst.in_submissions_fallback]
        if fallback_listings:
            payload["tickers"] = [lst.ticker for lst in fallback_listings]
            payload["exchanges"] = [lst.sec_exchange for lst in fallback_listings]
        return payload

    def sync_to_servers(
        self,
        sec: FakeSecEdgarServer,
        figi: FakeOpenFigiServer,
    ) -> None:
        """Publish all companies, paginated filings, and OpenFIGI records to fake servers."""
        ticker_rows: list[list[Any]] = []

        for cik_10 in sorted(self._companies):
            comp = self._companies[cik_10]
            if cik_10 in self._raw_overrides:
                sec.set_submissions(cik_10, self._raw_overrides[cik_10])
            else:
                sec.set_submissions(cik_10, self.build_submissions_json(comp))

            for page in comp.paginated_pages:
                sec.set_submissions_page(page.filename, _build_columnar_filings(page.filings))

            for lst in comp.listings:
                if lst.in_company_tickers:
                    ticker_rows.append([int(cik_10), comp.legal_name, lst.ticker, lst.sec_exchange])
                if lst.openfigi_items:
                    bbg_ticker = sec_ticker_to_openfigi_candidates(lst.ticker)[0]
                    figi.register_mapping(
                        bbg_ticker,
                        list(lst.openfigi_items),
                        exch_code=lst.openfigi_exch_code,
                    )

        for cik_10, raw in self._raw_overrides.items():
            if cik_10 not in self._companies:
                sec.set_submissions(cik_10, raw)

        for (bbg_ticker, exch_code), items in self._extra_openfigi.items():
            figi.register_mapping(bbg_ticker, items, exch_code=exch_code)

        sec.set_company_tickers(ticker_rows)


def serialize_corporate_actions(
    events: list[dict[str, Any]],
    *,
    fmt: str = "ndjson",
) -> str:
    """Serialize corporate action event dicts to JSON, NDJSON, or CSV drop-file format."""
    lower = fmt.strip().lower()
    if lower == "ndjson":
        return "\n".join(json.dumps(ev, sort_keys=True) for ev in events) + "\n"
    if lower == "json":
        return json.dumps({"events": events}, indent=2, sort_keys=True)
    if lower == "csv":
        buf = io.StringIO()
        writer = csv.DictWriter(
            buf,
            fieldnames=["source", "external_event_id", "action_type", "effective_date", "payload_json"],
        )
        writer.writeheader()
        for ev in events:
            writer.writerow(
                {
                    "source": ev.get("source", ""),
                    "external_event_id": ev.get("external_event_id", ""),
                    "action_type": ev.get("action_type", ""),
                    "effective_date": ev.get("effective_date", ""),
                    "payload_json": json.dumps(ev, sort_keys=True),
                }
            )
        return buf.getvalue()
    raise ValueError(f"Unsupported corporate actions format: {fmt!r}")
