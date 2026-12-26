"""SEC EDGAR to OpenFIGI/Bloomberg ticker symbology translation."""

from __future__ import annotations

import re

# Preferred share patterns in SEC tickers: e.g. BAC-PL, WFC-PY, JPM-PC, BAC-P
_SEC_PREFERRED_RE = re.compile(r"^([A-Z0-9]+)-P([A-Z]{0,2})$")
# Share class patterns in SEC tickers: e.g. BRK-B, BF-B, HEI-A, AGM-A
_SEC_CLASS_HYPHEN_RE = re.compile(r"^([A-Z0-9]+)-([A-Z])$")
# Dotted class patterns: e.g. BRK.B
_SEC_CLASS_DOT_RE = re.compile(r"^([A-Z0-9]+)\.([A-Z])$")
# Warrant / unit / right suffixes: e.g. XYZ-WT, XYZ-WS, XYZ-UN, XYZ-RT
_SEC_DERIVATIVE_RE = re.compile(r"^([A-Z0-9]+)-(WT|WS|W|UN|U|RT|R)$")


def normalize_sec_ticker(ticker: str) -> str:
    """Normalize an SEC ticker symbol for canonical storage in reference.listing_ticker."""
    cleaned = ticker.strip().upper()
    if not cleaned:
        raise ValueError("Ticker symbol must not be empty")
    return cleaned


def sec_ticker_to_openfigi_candidates(ticker: str) -> list[str]:
    """Translate an SEC ticker into ordered OpenFIGI/Bloomberg query candidates.

    Examples:
        - ``AAPL`` -> ``["AAPL"]``
        - ``BRK-B`` -> ``["BRK/B", "BRK.B", "BRK-B"]``
        - ``BRK.B`` -> ``["BRK/B", "BRK.B"]``
        - ``BAC-PL`` -> ``["BAC PR L", "BAC/PL", "BAC-PL"]``
        - ``XYZ-WT`` -> ``["XYZ WS", "XYZ/WS", "XYZ-WT"]``
    """
    normalized = normalize_sec_ticker(ticker)
    candidates: list[str] = []

    def _add(val: str) -> None:
        if val not in candidates:
            candidates.append(val)

    pref_match = _SEC_PREFERRED_RE.match(normalized)
    if pref_match:
        root, series = pref_match.groups()
        if series:
            _add(f"{root} PR {series}")
            _add(f"{root}/P{series}")
        else:
            _add(f"{root} PR")
            _add(f"{root}/P")
        _add(normalized)
        return candidates

    deriv_match = _SEC_DERIVATIVE_RE.match(normalized)
    if deriv_match:
        root, suffix = deriv_match.groups()
        if suffix in ("WT", "WS", "W"):
            _add(f"{root} WS")
            _add(f"{root}/WS")
        elif suffix in ("UN", "U"):
            _add(f"{root} U")
            _add(f"{root}/U")
        elif suffix in ("RT", "R"):
            _add(f"{root} R")
            _add(f"{root}/R")
        _add(normalized)
        return candidates

    class_match = _SEC_CLASS_HYPHEN_RE.match(normalized)
    if class_match:
        root, share_class = class_match.groups()
        _add(f"{root}/{share_class}")
        _add(f"{root}.{share_class}")
        _add(normalized)
        return candidates

    dot_match = _SEC_CLASS_DOT_RE.match(normalized)
    if dot_match:
        root, share_class = dot_match.groups()
        _add(f"{root}/{share_class}")
        _add(normalized)
        return candidates

    _add(normalized)
    return candidates
