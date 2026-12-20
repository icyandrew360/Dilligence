"""Domain vocabulary enums mirroring PostgreSQL CHECK constraints in reference.*."""

from __future__ import annotations

from enum import StrEnum


class IssuerStatus(StrEnum):
    ACTIVE = "active"
    MERGED = "merged"
    BANKRUPT = "bankrupt"
    INACTIVE = "inactive"


class SecurityType(StrEnum):
    COMMON_STOCK = "common_stock"
    PREFERRED_STOCK = "preferred_stock"
    ADR = "adr"
    ETF = "etf"
    DEBT = "debt"


class InstrumentStatus(StrEnum):
    ACTIVE = "active"
    DELISTED = "delisted"
    MERGED = "merged"
    BANKRUPT = "bankrupt"
    MATURED = "matured"


class LineageEventType(StrEnum):
    MERGER = "merger"
    ACQUISITION = "acquisition"
    SPINOFF = "spinoff"
    CONVERSION = "conversion"
    BANKRUPTCY = "bankruptcy"


class ListingStatus(StrEnum):
    ACTIVE = "active"
    DELISTED = "delisted"
    SUSPENDED = "suspended"


class DelistingReason(StrEnum):
    MERGER = "merger"
    BANKRUPTCY = "bankruptcy"
    VOLUNTARY = "voluntary"
    NON_COMPLIANCE = "non_compliance"


class SecurityIdentifierType(StrEnum):
    ISIN = "ISIN"
    CUSIP = "CUSIP"
    FIGI_COMPOSITE = "FIGI_COMPOSITE"


class ListingIdentifierType(StrEnum):
    SEDOL = "SEDOL"
    RIC = "RIC"
    BBG_TICKER = "BBG_TICKER"
    FIGI_EXCHANGE = "FIGI_EXCHANGE"
