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


class ResolutionIdentifierType(StrEnum):
    """Unified identifier schemes supported by point-in-time resolution."""

    ISIN = "ISIN"
    CUSIP = "CUSIP"
    FIGI_COMPOSITE = "FIGI_COMPOSITE"
    SHARE_CLASS_FIGI = "SHARE_CLASS_FIGI"
    SEDOL = "SEDOL"
    RIC = "RIC"
    BBG_TICKER = "BBG_TICKER"
    FIGI_EXCHANGE = "FIGI_EXCHANGE"


class LineageDirection(StrEnum):
    """Traversal direction over reference.instrument_lineage."""

    FORWARD = "forward"
    BACKWARD = "backward"
    BOTH = "both"


class UniverseGrain(StrEnum):
    """Granularity of point-in-time universe queries."""

    LISTING = "listing"
    INSTRUMENT = "instrument"


class CorporateActionType(StrEnum):
    """Supported corporate action & lifecycle maintenance event types."""

    TICKER_CHANGE = "ticker_change"
    IDENTIFIER_CHANGE = "identifier_change"
    DELISTING = "delisting"
    MERGER = "merger"
    ACQUISITION = "acquisition"
    SPINOFF = "spinoff"
    CONVERSION = "conversion"
    BANKRUPTCY = "bankruptcy"
    EXCHANGE_TRANSFER = "exchange_transfer"
    ISSUER_RENAME = "issuer_rename"
    PRIMARY_UPDATE = "primary_update"
    STATUS_UPDATE = "status_update"


class CorporateActionStatus(StrEnum):
    """Processing status of an event in ingestion.corporate_action_event."""

    PENDING = "pending"
    APPLIED = "applied"
    SKIPPED_NOOP = "skipped_noop"
    QUARANTINED = "quarantined"
    FAILED = "failed"
    SUPERSEDED = "superseded"


class CorporateActionRunStatus(StrEnum):
    """Execution status of a corporate action replay run."""

    RUNNING = "running"
    SUCCEEDED = "succeeded"
    PARTIAL_SUCCESS = "partial_success"
    FAILED = "failed"


class AffectedEntityType(StrEnum):
    """Entity kind recorded in ingestion.corporate_action_affected_entity."""

    ISSUER = "issuer"
    INSTRUMENT = "instrument"
    LISTING = "listing"
    LINEAGE = "lineage"


class AffectedEntityRole(StrEnum):
    """Role played by an entity in a corporate action audit record."""

    TARGET = "target"
    PREDECESSOR = "predecessor"
    SUCCESSOR = "successor"
    CREATED = "created"
    CASCADED = "cascaded"
    PROMOTED_PRIMARY = "promoted_primary"
