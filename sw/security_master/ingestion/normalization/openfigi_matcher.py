"""Pure OpenFIGI lookup key construction and deterministic US venue disambiguation."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from sw.security_master.ingestion.models import SecTickerEntry
from sw.security_master.ingestion.normalization.mic import (
    PRIMARY_MIC_RANK,
    map_openfigi_exch_code_to_mic,
    map_sec_exchange_to_mic,
    openfigi_exch_codes_for_mic,
)
from sw.security_master.ingestion.normalization.security_type import classify_openfigi_security_type
from sw.security_master.ingestion.normalization.ticker import sec_ticker_to_openfigi_candidates

_NAME_TOKEN_RE = re.compile(r"[A-Z0-9]+")
_LEGAL_STOPWORDS = frozenset(
    {
        "INC",
        "INCORPORATED",
        "CORP",
        "CORPORATION",
        "CO",
        "COMPANY",
        "LTD",
        "LIMITED",
        "PLC",
        "LLC",
        "LP",
        "HOLDINGS",
        "HOLDING",
        "GROUP",
        "THE",
        "OF",
        "AND",
        "CLASS",
        "CL",
        "COM",
        "SHS",
    }
)


@dataclass(frozen=True)
class OpenFigiLookupKey:
    """Canonical per-request-item lookup key for OpenFIGI /v3/mapping and DB cache."""

    id_type: str
    id_value: str
    exchange_filter: str
    exch_code: str | None = None
    market_sec_des: str = "Equity"

    def to_mapping_job(self) -> dict[str, str]:
        job: dict[str, str] = {
            "idType": self.id_type,
            "idValue": self.id_value,
            "marketSecDes": self.market_sec_des,
        }
        if self.exch_code:
            job["exchCode"] = self.exch_code
        return job


@dataclass(frozen=True)
class OpenFigiLookupResult:
    """Cached or freshly fetched OpenFIGI response for a single lookup key."""

    key: OpenFigiLookupKey
    response_json: dict[str, Any]
    response_sha256: str
    from_cache: bool


def build_openfigi_lookup_key(
    sec_ticker: str,
    operating_mic: str | None = None,
) -> OpenFigiLookupKey:
    """Build a canonical per-item OpenFIGI mapping request key from SEC ticker + Operating MIC.

    For single-code venues (XNYS->UN, XASE->UA, ARCX->UP, BATS->UF), queries with ``exchCode``
    directly. For multi-tier venues (XNAS -> UW/UQ/UR, OTCM) or unknown venues, queries
    ``marketSecDes='Equity'`` in one job and filters locally to matching US venue ``exchCode``s,
    avoiding the composite-only ``exchCode='US'`` trap while keeping 1 job per ticker.
    """
    candidates = sec_ticker_to_openfigi_candidates(sec_ticker)
    bbg_ticker = candidates[0]

    if operating_mic:
        codes = openfigi_exch_codes_for_mic(operating_mic)
        if len(codes) == 1:
            exch_code = codes[0]
            return OpenFigiLookupKey(
                id_type="TICKER",
                id_value=bbg_ticker,
                exchange_filter=f"exch:{exch_code}",
                exch_code=exch_code,
                market_sec_des="Equity",
            )

    return OpenFigiLookupKey(
        id_type="TICKER",
        id_value=bbg_ticker,
        exchange_filter="market:Equity",
        exch_code=None,
        market_sec_des="Equity",
    )


def lookup_key_for_ticker_entry(entry: SecTickerEntry) -> OpenFigiLookupKey:
    """Build the canonical OpenFIGI lookup key for a normalized SEC ticker row."""
    mic_info = map_sec_exchange_to_mic(entry.exchange)
    return build_openfigi_lookup_key(entry.ticker, mic_info.mic if mic_info is not None else None)


def _name_tokens(text: str | None) -> set[str]:
    if not text:
        return set()
    return {tok for tok in _NAME_TOKEN_RE.findall(text.upper()) if tok not in _LEGAL_STOPWORDS}


def select_best_openfigi_match(
    response_json: dict[str, Any],
    *,
    expected_ticker: str,
    target_operating_mic: str | None = None,
    issuer_legal_name: str | None = None,
) -> dict[str, Any] | None:
    """Deterministically pick the best US venue OpenFIGI record from a mapping response.

    - Excludes composite ``exchCode='US'`` records so venue-specific ``FIGI_EXCHANGE`` is kept.
    - Prefers records matching ``target_operating_mic``, exact ticker match, supported
      ``SecurityType``, higher issuer-name token overlap, and deterministic ``figi`` tie-break.
    """
    items = response_json.get("data")
    if not isinstance(items, list) or not items:
        return None

    expected_candidates = {c.upper() for c in sec_ticker_to_openfigi_candidates(expected_ticker)}
    expected_candidates.add(expected_ticker.strip().upper())
    issuer_tokens = _name_tokens(issuer_legal_name)

    us_candidates: list[dict[str, Any]] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        mic_info = map_openfigi_exch_code_to_mic(item.get("exchCode"))
        if mic_info is None:
            continue
        if target_operating_mic and mic_info.mic != target_operating_mic:
            continue
        us_candidates.append(item)

    if not us_candidates and target_operating_mic is not None:
        # Fallback: accept any supported US venue if SEC's exchange label was stale.
        for item in items:
            if not isinstance(item, dict):
                continue
            if map_openfigi_exch_code_to_mic(item.get("exchCode")) is not None:
                us_candidates.append(item)

    if not us_candidates:
        return None

    def _rank_key(item: dict[str, Any]) -> tuple[int, int, int, int, int, str]:
        mic_info = map_openfigi_exch_code_to_mic(item.get("exchCode"))
        mic = mic_info.mic if mic_info else ""
        mic_match = 0 if (target_operating_mic and mic == target_operating_mic) else 1
        item_ticker = str(item.get("ticker") or "").strip().upper()
        ticker_match = 0 if item_ticker in expected_candidates else 1
        classification = classify_openfigi_security_type(
            item.get("securityType"), item.get("securityType2")
        )
        supported_rank = 0 if classification.is_supported else 1
        item_tokens = _name_tokens(item.get("name"))
        overlap = len(issuer_tokens & item_tokens) if (issuer_tokens and item_tokens) else 0
        primary_rank = PRIMARY_MIC_RANK.get(mic, 99)
        figi = str(item.get("figi") or "")
        return (mic_match, ticker_match, supported_rank, -overlap, primary_rank, figi)

    us_candidates.sort(key=_rank_key)
    return us_candidates[0]
