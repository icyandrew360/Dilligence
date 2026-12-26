"""Pure assembly of normalized instruments, fallback tickers, and composite fingerprints."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from sw.core.hashing import canonical_json_sha256
from sw.core.ingestion.enums import QuarantineSeverity, QuarantineStage
from sw.core.ingestion.models import QuarantineEvent
from sw.security_master.domain.enums import SecurityType
from sw.security_master.ingestion.models import (
    NormalizedInstrument,
    NormalizedListing,
    SecTickerEntry,
)
from sw.security_master.ingestion.normalization.mic import (
    PRIMARY_MIC_RANK,
    map_openfigi_exch_code_to_mic,
    map_sec_exchange_to_mic,
)
from sw.security_master.ingestion.normalization.openfigi_matcher import (
    OpenFigiLookupKey,
    OpenFigiLookupResult,
    build_openfigi_lookup_key,
    select_best_openfigi_match,
)
from sw.security_master.ingestion.normalization.security_type import (
    classify_openfigi_security_type,
    extract_share_class,
)
from sw.security_master.ingestion.normalization.ticker import normalize_sec_ticker


def compute_issuer_input_fingerprint(
    *,
    parser_version: str,
    submissions_sha256: str,
    paginated_sha256s: Sequence[str],
    ticker_entries: Sequence[SecTickerEntry],
    skip_openfigi: bool,
    openfigi_hashes: Sequence[tuple[str, str]],
    allowed_filing_types: frozenset[str] | None,
    require_accepted_at: bool,
) -> str:
    """Compute a deterministic composite SHA-256 fingerprint spanning all inputs for an issuer."""
    fingerprint_doc = {
        "parser_version": parser_version,
        "submissions_sha256": submissions_sha256,
        "paginated_sha256s": sorted(paginated_sha256s),
        "tickers": sorted((e.ticker, e.exchange or "") for e in ticker_entries),
        "skip_openfigi": skip_openfigi,
        "openfigi_hashes": sorted(openfigi_hashes),
        "allowed_filing_types": (
            sorted(allowed_filing_types) if allowed_filing_types is not None else "ALL"
        ),
        "require_accepted_at": require_accepted_at,
    }
    return canonical_json_sha256(fingerprint_doc)


def extract_fallback_ticker_entries_from_submissions(
    cik_10: str,
    submissions_json: dict[str, Any],
) -> list[SecTickerEntry]:
    """Derive SecTickerEntry rows from submissions.tickers/exchanges when company_tickers lacks them."""
    tickers = submissions_json.get("tickers")
    exchanges = submissions_json.get("exchanges")
    legal_name = " ".join(str(submissions_json.get("name") or "").strip().split())
    if not isinstance(tickers, list) or not legal_name:
        return []
    entries: list[SecTickerEntry] = []
    seen: set[tuple[str, str]] = set()
    for i, raw_ticker in enumerate(tickers):
        if not raw_ticker:
            continue
        try:
            ticker = normalize_sec_ticker(str(raw_ticker))
        except ValueError:
            continue
        raw_exch = exchanges[i] if (isinstance(exchanges, list) and i < len(exchanges)) else None
        exch_str = str(raw_exch).strip() if raw_exch else None
        key = (ticker, exch_str or "")
        if key in seen:
            continue
        seen.add(key)
        entries.append(
            SecTickerEntry(cik=cik_10, name=legal_name, ticker=ticker, exchange=exch_str)
        )
    return entries


def resolve_effective_ticker_entries(
    cik_10: str,
    explicit_entries: Sequence[SecTickerEntry],
    submissions_json: dict[str, Any],
) -> list[SecTickerEntry]:
    """Return explicit ticker entries when present, falling back to submissions.tickers/exchanges."""
    if explicit_entries:
        return list(explicit_entries)
    return extract_fallback_ticker_entries_from_submissions(cik_10, submissions_json)


def build_normalized_instruments(
    *,
    cik_10: str,
    legal_name: str,
    ticker_entries: Sequence[SecTickerEntry],
    openfigi_results: dict[OpenFigiLookupKey, OpenFigiLookupResult],
    skip_openfigi: bool,
    quarantine_out: list[QuarantineEvent],
) -> tuple[NormalizedInstrument, ...]:
    """Assemble NormalizedInstrument + NormalizedListing tuples from SEC tickers + OpenFIGI hits."""
    if not ticker_entries:
        return ()

    # Group OpenFIGI-resolved listings by instrument identity (share_class_figi or composite_figi).
    openfigi_groups: dict[str, dict[str, Any]] = {}
    fallback_instruments: list[NormalizedInstrument] = []
    seen_fallback_keys: set[str] = set()

    for entry in ticker_entries:
        sec_mic_info = map_sec_exchange_to_mic(entry.exchange)
        sec_mic = sec_mic_info.mic if sec_mic_info is not None else None

        best_match: dict[str, Any] | None = None
        if not skip_openfigi:
            lookup_key = build_openfigi_lookup_key(entry.ticker, sec_mic)
            res = openfigi_results.get(lookup_key)
            if res is not None:
                best_match = select_best_openfigi_match(
                    res.response_json,
                    expected_ticker=entry.ticker,
                    target_operating_mic=sec_mic,
                    issuer_legal_name=legal_name,
                )

        if best_match is not None:
            classification = classify_openfigi_security_type(
                best_match.get("securityType"),
                best_match.get("securityType2"),
            )
            if not classification.is_supported or classification.security_type is None:
                quarantine_out.append(
                    QuarantineEvent(
                        source="openfigi",
                        entity_key=f"{cik_10}:{entry.ticker}",
                        stage=QuarantineStage.PARSE,
                        severity=QuarantineSeverity.INFO,
                        failure_code="UNSUPPORTED_SECURITY_TYPE",
                        detail=classification.unsupported_reason or "Unsupported security type",
                        payload_json={
                            "cik": cik_10,
                            "ticker": entry.ticker,
                            "securityType": best_match.get("securityType"),
                            "securityType2": best_match.get("securityType2"),
                            "figi": best_match.get("figi"),
                        },
                    )
                )
                continue

            figi_mic_info = map_openfigi_exch_code_to_mic(best_match.get("exchCode"))
            effective_mic_info = figi_mic_info or sec_mic_info
            if effective_mic_info is None:
                quarantine_out.append(
                    QuarantineEvent(
                        source="openfigi",
                        entity_key=f"{cik_10}:{entry.ticker}",
                        stage=QuarantineStage.PARSE,
                        severity=QuarantineSeverity.WARNING,
                        failure_code="UNMAPPED_EXCHANGE",
                        detail=(
                            f"Unmapped exchange for {entry.ticker}: "
                            f"sec={entry.exchange!r}, openfigi={best_match.get('exchCode')!r}"
                        ),
                        payload_json={
                            "cik": cik_10,
                            "ticker": entry.ticker,
                            "sec_exchange": entry.exchange,
                            "openfigi_exchCode": best_match.get("exchCode"),
                        },
                    )
                )
                continue

            share_class_figi = (
                str(best_match["shareClassFIGI"]).strip().upper()
                if best_match.get("shareClassFIGI")
                else None
            )
            composite_figi = (
                str(best_match["compositeFIGI"]).strip().upper()
                if best_match.get("compositeFIGI")
                else None
            )
            figi_exchange = (
                str(best_match["figi"]).strip().upper() if best_match.get("figi") else None
            )
            share_class = extract_share_class(
                name=best_match.get("name"),
                security_description=best_match.get("securityDescription"),
                ticker=entry.ticker,
            )
            group_key = share_class_figi or composite_figi or f"figi:{figi_exchange}:{entry.ticker}"
            grp = openfigi_groups.setdefault(
                group_key,
                {
                    "security_type": classification.security_type,
                    "share_class": share_class,
                    "share_class_figi": share_class_figi,
                    "figi_composite": composite_figi,
                    "listings_by_mic": {},
                },
            )
            if grp["share_class"] is None and share_class is not None:
                grp["share_class"] = share_class

            # Deduplicate deterministically when multiple hits map to the same Operating MIC.
            existing_lst: NormalizedListing | None = grp["listings_by_mic"].get(
                effective_mic_info.mic
            )
            candidate_lst = NormalizedListing(
                ticker=entry.ticker,
                exchange=effective_mic_info.mic,
                currency=effective_mic_info.currency,
                figi_exchange=figi_exchange,
                sec_exchange_raw=entry.exchange,
            )
            if existing_lst is None or (
                (candidate_lst.figi_exchange or "") < (existing_lst.figi_exchange or "")
            ):
                grp["listings_by_mic"][effective_mic_info.mic] = candidate_lst
            continue

        # SEC-only fallback (when --skip-openfigi or OpenFIGI returned no usable hit)
        if sec_mic_info is None:
            if entry.exchange:
                quarantine_out.append(
                    QuarantineEvent(
                        source="sec_edgar",
                        entity_key=f"{cik_10}:{entry.ticker}",
                        stage=QuarantineStage.PARSE,
                        severity=QuarantineSeverity.WARNING,
                        failure_code="UNMAPPED_EXCHANGE",
                        detail=f"Unmapped SEC exchange label {entry.exchange!r} for {entry.ticker}",
                        payload_json={
                            "cik": cik_10,
                            "ticker": entry.ticker,
                            "sec_exchange": entry.exchange,
                        },
                    )
                )
            continue

        fallback_key = f"{cik_10}:{sec_mic_info.mic}:{entry.ticker}"
        if fallback_key in seen_fallback_keys:
            continue
        seen_fallback_keys.add(fallback_key)

        fallback_instruments.append(
            NormalizedInstrument(
                security_type=SecurityType.COMMON_STOCK,
                share_class=extract_share_class(ticker=entry.ticker),
                share_class_figi=None,
                figi_composite=None,
                listings=(
                    NormalizedListing(
                        ticker=entry.ticker,
                        exchange=sec_mic_info.mic,
                        currency=sec_mic_info.currency,
                        figi_exchange=None,
                        sec_exchange_raw=entry.exchange,
                    ),
                ),
                sec_fallback_key=fallback_key,
                from_openfigi=False,
            )
        )

    assembled: list[NormalizedInstrument] = []
    for key in sorted(openfigi_groups):
        grp = openfigi_groups[key]
        listings = tuple(
            sorted(
                grp["listings_by_mic"].values(),
                key=lambda lst: (PRIMARY_MIC_RANK.get(lst.exchange, 99), lst.exchange, lst.ticker),
            )
        )
        assembled.append(
            NormalizedInstrument(
                security_type=grp["security_type"],
                share_class=grp["share_class"],
                share_class_figi=grp["share_class_figi"],
                figi_composite=grp["figi_composite"],
                listings=listings,
                sec_fallback_key=None,
                from_openfigi=True,
            )
        )

    assembled.extend(fallback_instruments)
    return tuple(assembled)
