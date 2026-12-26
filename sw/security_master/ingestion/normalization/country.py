"""Normalize SEC EDGAR stateOfIncorporation / stateOrCountry codes to ISO-3166-1 alpha-2."""

from __future__ import annotations

# US 50 states + DC + US territories (take precedence over overlapping ISO codes like DE, CA, IN).
_US_STATE_AND_TERRITORY_CODES: frozenset[str] = frozenset(
    {
        "AL", "AK", "AZ", "AR", "CA", "CO", "CT", "DE", "FL", "GA",
        "HI", "ID", "IL", "IN", "IA", "KS", "KY", "LA", "ME", "MD",
        "MA", "MI", "MN", "MS", "MO", "MT", "NE", "NV", "NH", "NJ",
        "NM", "NY", "NC", "ND", "OH", "OK", "OR", "PA", "RI", "SC",
        "SD", "TN", "TX", "UT", "VT", "VA", "WA", "WV", "WI", "WY",
        "DC", "PR", "VI", "GU", "AS", "MP", "US", "X1",
    }
)

# Official SEC EDGAR 2-char foreign state/country codes -> ISO-3166-1 alpha-2.
_SEC_FOREIGN_CODE_TO_ISO2: dict[str, str] = {
    # Canada (provinces + Federal)
    "A0": "CA", "A1": "CA", "A2": "CA", "A3": "CA", "A4": "CA",
    "A5": "CA", "A6": "CA", "A7": "CA", "A8": "CA", "A9": "CA",
    "B0": "CA", "Z4": "CA",
    # Major international issuer jurisdictions in SEC EDGAR
    "C1": "AR",  # Argentina
    "C3": "AU",  # Australia
    "C4": "AT",  # Austria
    "C5": "BS",  # Bahamas
    "B4": "BS",  # Bahamas (alt)
    "D0": "BM",  # Bermuda
    "D5": "BR",  # Brazil
    "D8": "VG",  # British Virgin Islands
    "C0": "VG",  # British Virgin Islands (alt)
    "D9": "BE",  # Belgium
    "E9": "KY",  # Cayman Islands
    "F2": "CL",  # Chile
    "F4": "CN",  # China
    "F5": "TW",  # Taiwan
    "F8": "CO",  # Colombia
    "G7": "DK",  # Denmark
    "I0": "FR",  # France
    "I8": "FI",  # Finland
    "2M": "DE",  # Germany
    "J3": "GR",  # Greece
    "K3": "HK",  # Hong Kong
    "K6": "IM",  # Isle of Man
    "K7": "IN",  # India
    "K8": "ID",  # Indonesia
    "L2": "IE",  # Ireland
    "L3": "IL",  # Israel
    "L6": "IT",  # Italy
    "M0": "JP",  # Japan
    "M5": "KR",  # South Korea
    "N0": "LR",  # Liberia
    "N1": "JE",  # Jersey
    "N4": "LU",  # Luxembourg
    "N8": "MY",  # Malaysia
    "O5": "MX",  # Mexico
    "P3": "MH",  # Marshall Islands
    "P7": "NL",  # Netherlands
    "Q2": "NZ",  # New Zealand
    "Q8": "NO",  # Norway
    "R1": "PA",  # Panama
    "R5": "PE",  # Peru
    "R6": "PH",  # Philippines
    "R9": "PL",  # Poland
    "S1": "PT",  # Portugal
    "U0": "SG",  # Singapore
    "T3": "ZA",  # South Africa
    "U3": "ES",  # Spain
    "V7": "SE",  # Sweden
    "V8": "CH",  # Switzerland
    "W1": "TH",  # Thailand
    "W8": "TR",  # Turkey
    "C9": "AE",  # United Arab Emirates
    "X0": "GB",  # United Kingdom
    "Y7": "GG",  # Guernsey
    "Y9": "CW",  # Curacao
}

# Unambiguous ISO-3166-1 alpha-2 codes that do not collide with US state abbreviations.
_UNAMBIGUOUS_ISO2_PASSTHROUGH: frozenset[str] = frozenset(
    {
        "AE", "AT", "AU", "BE", "BM", "BR", "BS", "CH", "CL", "CN",
        "CW", "DK", "ES", "FI", "FR", "GB", "GG", "GR", "HK", "IE",
        "IM", "IT", "JE", "JP", "KR", "KY", "LR", "LU", "MH", "MX",
        "MY", "NL", "NO", "NZ", "PE", "PH", "PL", "PT", "SE", "SG",
        "TH", "TR", "TW", "VG", "ZA",
    }
)


def normalize_sec_country(code: str | None) -> str | None:
    """Convert an SEC stateOfIncorporation or stateOrCountry code to ISO-3166-1 alpha-2."""
    if not code:
        return None
    cleaned = code.strip().upper()
    if not cleaned:
        return None
    if cleaned in _US_STATE_AND_TERRITORY_CODES:
        return "US"
    if cleaned in _SEC_FOREIGN_CODE_TO_ISO2:
        return _SEC_FOREIGN_CODE_TO_ISO2[cleaned]
    if cleaned in _UNAMBIGUOUS_ISO2_PASSTHROUGH:
        return cleaned
    return None
