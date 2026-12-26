"""Table-driven OpenFIGI securityType mapping to canonical SecurityType enum."""

from __future__ import annotations

import re
from dataclasses import dataclass

from sw.security_master.domain.enums import SecurityType

_SUPPORTED_BY_PRIMARY: dict[str, SecurityType] = {
    # Common stock & common-like equity structures
    "COMMON STOCK": SecurityType.COMMON_STOCK,
    "REIT": SecurityType.COMMON_STOCK,
    "TRACKING STK": SecurityType.COMMON_STOCK,
    "NY REG SHRS": SecurityType.COMMON_STOCK,
    "LTD PART": SecurityType.COMMON_STOCK,
    "MLP": SecurityType.COMMON_STOCK,
    "ROYALTY TRST": SecurityType.COMMON_STOCK,
    "SAVINGS SHARE": SecurityType.COMMON_STOCK,
    "STAPLED SECURITY": SecurityType.COMMON_STOCK,
    # Preferred stock
    "PREFERRED STOCK": SecurityType.PREFERRED_STOCK,
    "PREFERENCE": SecurityType.PREFERRED_STOCK,
    "CONV PREFERRED": SecurityType.PREFERRED_STOCK,
    "PREF": SecurityType.PREFERRED_STOCK,
    # Depositary receipts
    "ADR": SecurityType.ADR,
    "GDR": SecurityType.ADR,
    "DEPOSITARY RECEIPT": SecurityType.ADR,
    "AMERICAN DEPOSITARY RECEIPT": SecurityType.ADR,
    # ETF / ETP
    "ETP": SecurityType.ETF,
    "ETF": SecurityType.ETF,
    "OPEN-END FUND": SecurityType.ETF,
    # Debt
    "BOND": SecurityType.DEBT,
    "CORPORATE": SecurityType.DEBT,
    "NOTE": SecurityType.DEBT,
    "DEBENTURE": SecurityType.DEBT,
    "DOMESTIC": SecurityType.DEBT,
    "GLOBAL": SecurityType.DEBT,
}

_EXPLICITLY_UNSUPPORTED: frozenset[str] = frozenset(
    {
        "WARRANT",
        "EQUITY WRT",
        "RIGHT",
        "RIGHTS",
        "UNIT",
        "CLOSED-END FUND",
        "PUBLIC",
        "STRUCTURED PRODUCT",
        "INDEX",
        "OPTION",
        "FUTURE",
    }
)

_SHARE_CLASS_RE = re.compile(r"\bCLASS\s+([A-Z0-9]+)\b|\bCL\s+([A-Z0-9]+)\b", re.IGNORECASE)
_SERIES_RE = re.compile(r"\bSERIES\s+([A-Z0-9]+)\b|\bSER\s+([A-Z0-9]+)\b", re.IGNORECASE)
_TICKER_CLASS_SUFFIX_RE = re.compile(r"[-/.]([A-Z])$")


@dataclass(frozen=True)
class SecurityTypeClassification:
    security_type: SecurityType | None
    unsupported_reason: str | None = None

    @property
    def is_supported(self) -> bool:
        return self.security_type is not None


def classify_openfigi_security_type(
    security_type: str | None,
    security_type2: str | None = None,
) -> SecurityTypeClassification:
    """Classify OpenFIGI (securityType, securityType2) into SecurityType or unsupported."""
    st1 = (security_type or "").strip().upper()
    st2 = (security_type2 or "").strip().upper()

    # Check explicit unsupported primary/secondary types first so e.g. Equity WRT / Unit
    # isn't misclassified as Common Stock.
    if st1 in _EXPLICITLY_UNSUPPORTED:
        return SecurityTypeClassification(
            security_type=None,
            unsupported_reason=f"Unsupported OpenFIGI securityType={security_type!r}",
        )
    if st1 in _SUPPORTED_BY_PRIMARY:
        return SecurityTypeClassification(security_type=_SUPPORTED_BY_PRIMARY[st1])

    if st2 in _EXPLICITLY_UNSUPPORTED:
        return SecurityTypeClassification(
            security_type=None,
            unsupported_reason=(
                f"Unsupported OpenFIGI securityType={security_type!r}, "
                f"securityType2={security_type2!r}"
            ),
        )
    if st2 in _SUPPORTED_BY_PRIMARY:
        return SecurityTypeClassification(security_type=_SUPPORTED_BY_PRIMARY[st2])

    return SecurityTypeClassification(
        security_type=None,
        unsupported_reason=(
            f"Unrecognized OpenFIGI securityType={security_type!r}, "
            f"securityType2={security_type2!r}"
        ),
    )


def extract_share_class(
    *,
    name: str | None = None,
    security_description: str | None = None,
    ticker: str | None = None,
) -> str | None:
    """Extract normalized share class label (e.g. 'Class A', 'Series B') when present."""
    for text in (name, security_description):
        if not text:
            continue
        match = _SHARE_CLASS_RE.search(text)
        if match:
            label = (match.group(1) or match.group(2)).upper()
            return f"Class {label}"
        series_match = _SERIES_RE.search(text)
        if series_match:
            label = (series_match.group(1) or series_match.group(2)).upper()
            return f"Series {label}"

    if ticker:
        cleaned = ticker.strip().upper()
        suffix = _TICKER_CLASS_SUFFIX_RE.search(cleaned)
        if suffix:
            return f"Class {suffix.group(1)}"

    return None
