"""Pydantic domain models for Story 6 Corporate Actions & Lifecycle Maintenance."""

from __future__ import annotations

import hashlib
import json
from datetime import date
from decimal import Decimal
from typing import Annotated, Any, Literal
from uuid import UUID

from pydantic import AfterValidator, Field, TypeAdapter, model_validator

from sw.security_master.domain.enums import (
    AffectedEntityRole,
    AffectedEntityType,
    CorporateActionStatus,
    CorporateActionType,
    DelistingReason,
    InstrumentStatus,
    IssuerStatus,
    ListingIdentifierType,
    ListingStatus,
    SecurityIdentifierType,
    SecurityType,
)
from sw.security_master.domain.models.base import (
    DomainModel,
    NonEmptyStr,
    UpperCodeStr,
)
from sw.security_master.domain.models.issuer import canonicalize_cik

CanonicalCikStr = Annotated[NonEmptyStr, AfterValidator(canonicalize_cik)]


def _canonicalize_decimal_str(value: Decimal) -> str:
    """Normalize Decimal values so '0.5' and '0.50' (and '-0.0') hash identically."""
    normalized = value.normalize()
    if normalized == 0:
        return "0"
    return format(normalized, "f")


def _normalize_payload_decimals(raw_python: Any, json_ready: Any) -> Any:
    if isinstance(raw_python, Decimal):
        return _canonicalize_decimal_str(raw_python)
    if isinstance(raw_python, dict) and isinstance(json_ready, dict):
        return {
            k: _normalize_payload_decimals(raw_python[k], json_ready[k])
            for k in json_ready
        }
    if isinstance(raw_python, (list, tuple)) and isinstance(json_ready, list):
        return [
            _normalize_payload_decimals(r, j)
            for r, j in zip(raw_python, json_ready, strict=True)
        ]
    return json_ready


class CorporateActionAffectedEntity(DomainModel):
    """Audit link tying a corporate action event to an affected Security Master entity."""

    entity_type: AffectedEntityType
    entity_id: UUID
    role: AffectedEntityRole


# ----------------------------------------------------------------------
# Point-in-Time Target Selectors (UUID or Natural Keys)
# ----------------------------------------------------------------------


class IssuerRef(DomainModel):
    """Identifies a target issuer by UUID or SEC CIK."""

    issuer_id: UUID | None = None
    cik: CanonicalCikStr | None = None

    @model_validator(mode="after")
    def _validate_ref(self) -> IssuerRef:
        modes = sum(x is not None for x in (self.issuer_id, self.cik))
        if modes != 1:
            raise ValueError("IssuerRef requires exactly one of 'issuer_id' or 'cik'")
        return self


class InstrumentRef(DomainModel):
    """Identifies a target instrument by UUID, Share Class FIGI, security identifier, or CIK."""

    instrument_id: UUID | None = None
    share_class_figi: UpperCodeStr | None = None
    identifier_type: SecurityIdentifierType | None = None
    identifier_value: UpperCodeStr | None = None
    cik: CanonicalCikStr | None = None
    security_type: SecurityType | None = None
    share_class: NonEmptyStr | None = None

    @model_validator(mode="after")
    def _validate_ref(self) -> InstrumentRef:
        has_ident = self.identifier_type is not None or self.identifier_value is not None
        if has_ident and (self.identifier_type is None or self.identifier_value is None):
            raise ValueError(
                "InstrumentRef requires both 'identifier_type' and 'identifier_value' together"
            )
        modes = sum(
            bool(flag)
            for flag in (
                self.instrument_id is not None,
                self.share_class_figi is not None,
                has_ident,
                self.cik is not None,
            )
        )
        if modes != 1:
            raise ValueError(
                "InstrumentRef requires exactly one lookup mode: 'instrument_id', "
                "'share_class_figi', '(identifier_type, identifier_value)', or 'cik'"
            )
        if (self.security_type is not None or self.share_class is not None) and self.cik is None:
            raise ValueError("'security_type' and 'share_class' filters require 'cik'")
        return self


class ListingRef(DomainModel):
    """Identifies a target listing by UUID, (exchange, ticker), listing ID, or (instrument, exchange)."""

    listing_id: UUID | None = None
    exchange: UpperCodeStr | None = None
    ticker: UpperCodeStr | None = None
    identifier_type: ListingIdentifierType | None = None
    identifier_value: UpperCodeStr | None = None
    instrument: InstrumentRef | None = None

    @model_validator(mode="after")
    def _validate_ref(self) -> ListingRef:
        has_ident = self.identifier_type is not None or self.identifier_value is not None
        if has_ident and (self.identifier_type is None or self.identifier_value is None):
            raise ValueError(
                "ListingRef requires both 'identifier_type' and 'identifier_value' together"
            )
        is_id = self.listing_id is not None
        is_ticker = self.ticker is not None and self.instrument is None
        is_inst_venue = self.instrument is not None
        modes = sum(bool(flag) for flag in (is_id, is_ticker, has_ident, is_inst_venue))
        if modes != 1:
            raise ValueError(
                "ListingRef requires exactly one lookup mode: 'listing_id', "
                "'(exchange, ticker)', '(identifier_type, identifier_value)', "
                "or '(instrument, exchange)'"
            )
        if is_ticker and self.exchange is None:
            raise ValueError("ListingRef with 'ticker' also requires 'exchange'")
        if is_inst_venue and self.exchange is None:
            raise ValueError("ListingRef with 'instrument' also requires 'exchange'")
        if (is_id or has_ident) and self.exchange is not None:
            raise ValueError("Do not combine 'exchange' with 'listing_id' or listing identifier")
        return self


# ----------------------------------------------------------------------
# Successor / Creation & Identifier Change Specs
# ----------------------------------------------------------------------


class NewSecurityIdentifierSpec(DomainModel):
    identifier_type: SecurityIdentifierType
    identifier_value: UpperCodeStr


class NewListingIdentifierSpec(DomainModel):
    identifier_type: ListingIdentifierType
    identifier_value: UpperCodeStr


class NewListingSpec(DomainModel):
    exchange: UpperCodeStr
    currency: UpperCodeStr = "USD"
    ticker: UpperCodeStr
    is_primary: bool = True
    identifiers: tuple[NewListingIdentifierSpec, ...] = ()


class NewIssuerSpec(DomainModel):
    legal_name: NonEmptyStr
    cik: CanonicalCikStr | None = None
    country: UpperCodeStr | None = None


class SuccessorEntitySpec(DomainModel):
    """Specification for bootstrapping a new successor/spinoff instrument (and optional issuer/listings)."""

    issuer: IssuerRef | None = None
    new_issuer: NewIssuerSpec | None = None
    security_type: SecurityType = SecurityType.COMMON_STOCK
    share_class: NonEmptyStr | None = None
    share_class_figi: UpperCodeStr | None = None
    is_primary: bool = True
    security_identifiers: tuple[NewSecurityIdentifierSpec, ...] = ()
    listings: tuple[NewListingSpec, ...] = ()

    @model_validator(mode="after")
    def _validate_issuer_source(self) -> SuccessorEntitySpec:
        if (self.issuer is None) == (self.new_issuer is None):
            raise ValueError("SuccessorEntitySpec requires exactly one of 'issuer' or 'new_issuer'")
        return self


class SecurityIdentifierChangeItem(DomainModel):
    identifier_type: SecurityIdentifierType
    new_value: UpperCodeStr | None = None
    previous_value: UpperCodeStr | None = None
    previous_identifier_id: UUID | None = None
    mode: Literal["transition", "add", "close"] = "transition"

    @model_validator(mode="after")
    def _validate_item(self) -> SecurityIdentifierChangeItem:
        if self.mode in ("transition", "add") and self.new_value is None:
            raise ValueError(f"mode='{self.mode}' requires 'new_value'")
        if self.previous_identifier_id is not None and self.previous_value is not None:
            raise ValueError("Specify at most one of 'previous_identifier_id' or 'previous_value'")
        return self


class ListingIdentifierChangeItem(DomainModel):
    identifier_type: ListingIdentifierType
    new_value: UpperCodeStr | None = None
    mode: Literal["transition", "add", "close"] = "transition"

    @model_validator(mode="after")
    def _validate_item(self) -> ListingIdentifierChangeItem:
        if self.mode in ("transition", "add") and self.new_value is None:
            raise ValueError(f"mode='{self.mode}' requires 'new_value'")
        return self


# ----------------------------------------------------------------------
# Discriminated Union of Corporate Action Event Inputs
# ----------------------------------------------------------------------


class BaseCorporateActionEvent(DomainModel):
    """Shared envelope fields for every corporate action / lifecycle maintenance event."""

    source: NonEmptyStr = "manual"
    external_event_id: NonEmptyStr | None = None
    effective_date: date
    announced_date: date | None = None
    sequence_no: int = 0
    notes: str | None = None

    @model_validator(mode="after")
    def _validate_dates(self) -> BaseCorporateActionEvent:
        if self.announced_date is not None and self.announced_date > self.effective_date:
            raise ValueError(
                f"announced_date ({self.announced_date}) cannot be after "
                f"effective_date ({self.effective_date})"
            )
        return self

    def canonical_payload_dict(self) -> dict[str, Any]:
        """Serialize semantic event fields (excluding ledger identity metadata) for fingerprinting."""
        raw_python = self.model_dump(mode="python", exclude={"source", "external_event_id"})
        json_ready = self.model_dump(mode="json", exclude={"source", "external_event_id"})
        return _normalize_payload_decimals(raw_python, json_ready)

    def fingerprint_sha256(self) -> str:
        """Compute deterministic SHA-256 hex digest over canonical payload fields."""
        raw = json.dumps(
            self.canonical_payload_dict(),
            sort_keys=True,
            separators=(",", ":"),
        ).encode("utf-8")
        return hashlib.sha256(raw).hexdigest()

    def resolved_external_event_id(self) -> str:
        """Return explicit external_event_id or a deterministic auto-generated key."""
        if self.external_event_id is not None:
            return self.external_event_id
        return f"auto:{self.fingerprint_sha256()[:24]}"


class TickerChangeEvent(BaseCorporateActionEvent):
    action_type: Literal[CorporateActionType.TICKER_CHANGE] = CorporateActionType.TICKER_CHANGE
    listing: ListingRef
    new_ticker: UpperCodeStr
    old_ticker: UpperCodeStr | None = None


class IdentifierChangeEvent(BaseCorporateActionEvent):
    action_type: Literal[CorporateActionType.IDENTIFIER_CHANGE] = (
        CorporateActionType.IDENTIFIER_CHANGE
    )
    instrument: InstrumentRef | None = None
    listing: ListingRef | None = None
    security_identifiers: tuple[SecurityIdentifierChangeItem, ...] = ()
    listing_identifiers: tuple[ListingIdentifierChangeItem, ...] = ()

    @model_validator(mode="after")
    def _validate_targets_and_items(self) -> IdentifierChangeEvent:
        if not self.security_identifiers and not self.listing_identifiers:
            raise ValueError(
                "IdentifierChangeEvent requires at least one security_identifiers or "
                "listing_identifiers item"
            )
        if self.security_identifiers and self.instrument is None:
            raise ValueError("security_identifiers changes require 'instrument'")
        if self.listing_identifiers and self.listing is None:
            raise ValueError("listing_identifiers changes require 'listing'")
        return self


class DelistingEvent(BaseCorporateActionEvent):
    action_type: Literal[CorporateActionType.DELISTING] = CorporateActionType.DELISTING
    listing: ListingRef | None = None
    instrument: InstrumentRef | None = None
    delist_all_listings: bool = False
    reason: DelistingReason | None = None
    cascade_instrument: bool = True
    cascade_issuer: bool = True
    close_issuer_history: bool = False
    auto_reelect_primary: bool = True
    promote_listing: ListingRef | None = None
    promote_instrument: InstrumentRef | None = None

    @model_validator(mode="after")
    def _validate_scope(self) -> DelistingEvent:
        if (self.listing is None) == (self.instrument is None):
            raise ValueError("DelistingEvent requires exactly one of 'listing' or 'instrument'")
        if self.instrument is not None and not self.delist_all_listings:
            # Targeting an instrument implicitly means delisting all its active listings.
            object.__setattr__(self, "delist_all_listings", True)
        return self


class _CombinationBaseEvent(BaseCorporateActionEvent):
    predecessor: InstrumentRef
    successor: InstrumentRef | None = None
    successor_spec: SuccessorEntitySpec | None = None
    ratio: Decimal | None = Field(default=None, ge=Decimal(0))
    cascade_issuer: bool = True
    close_issuer_history: bool = False
    auto_reelect_primary: bool = True
    promote_instrument: InstrumentRef | None = None

    @model_validator(mode="after")
    def _validate_successor_exclusivity(self) -> _CombinationBaseEvent:
        if self.successor is not None and self.successor_spec is not None:
            raise ValueError("Specify at most one of 'successor' or 'successor_spec'")
        return self


class MergerEvent(_CombinationBaseEvent):
    action_type: Literal[CorporateActionType.MERGER] = CorporateActionType.MERGER


class AcquisitionEvent(_CombinationBaseEvent):
    action_type: Literal[CorporateActionType.ACQUISITION] = CorporateActionType.ACQUISITION


class SpinoffEvent(BaseCorporateActionEvent):
    action_type: Literal[CorporateActionType.SPINOFF] = CorporateActionType.SPINOFF
    parent: InstrumentRef
    child: InstrumentRef | None = None
    child_spec: SuccessorEntitySpec | None = None
    ratio: Decimal | None = Field(default=None, ge=Decimal(0))

    @model_validator(mode="after")
    def _validate_child(self) -> SpinoffEvent:
        if (self.child is None) == (self.child_spec is None):
            raise ValueError("SpinoffEvent requires exactly one of 'child' or 'child_spec'")
        return self


class ConversionEvent(BaseCorporateActionEvent):
    action_type: Literal[CorporateActionType.CONVERSION] = CorporateActionType.CONVERSION
    predecessor: InstrumentRef
    successor: InstrumentRef | None = None
    successor_spec: SuccessorEntitySpec | None = None
    ratio: Decimal | None = Field(default=None, ge=Decimal(0))
    terminates_predecessor: bool = True
    predecessor_terminal_status: Literal[
        InstrumentStatus.DELISTED,
        InstrumentStatus.MATURED,
        InstrumentStatus.MERGED,
    ] = InstrumentStatus.DELISTED
    promote_successor_primary: bool = False
    cascade_issuer: bool = False
    close_issuer_history: bool = False
    auto_reelect_primary: bool = True

    @model_validator(mode="after")
    def _validate_successor(self) -> ConversionEvent:
        if (self.successor is None) == (self.successor_spec is None):
            raise ValueError("ConversionEvent requires exactly one of 'successor' or 'successor_spec'")
        return self


class BankruptcyEvent(_CombinationBaseEvent):
    action_type: Literal[CorporateActionType.BANKRUPTCY] = CorporateActionType.BANKRUPTCY


class ExchangeTransferEvent(BaseCorporateActionEvent):
    action_type: Literal[CorporateActionType.EXCHANGE_TRANSFER] = (
        CorporateActionType.EXCHANGE_TRANSFER
    )
    listing: ListingRef
    new_exchange: UpperCodeStr
    new_ticker: UpperCodeStr | None = None
    new_currency: UpperCodeStr | None = None
    new_listing_identifiers: tuple[NewListingIdentifierSpec, ...] = ()
    preserve_primary: bool = True


class IssuerRenameEvent(BaseCorporateActionEvent):
    action_type: Literal[CorporateActionType.ISSUER_RENAME] = CorporateActionType.ISSUER_RENAME
    issuer: IssuerRef
    legal_name: NonEmptyStr
    cik: CanonicalCikStr | None = None
    country: UpperCodeStr | None = None


class PrimaryUpdateEvent(BaseCorporateActionEvent):
    action_type: Literal[CorporateActionType.PRIMARY_UPDATE] = CorporateActionType.PRIMARY_UPDATE
    instrument: InstrumentRef | None = None
    listing: ListingRef | None = None

    @model_validator(mode="after")
    def _validate_target(self) -> PrimaryUpdateEvent:
        if (self.instrument is None) == (self.listing is None):
            raise ValueError(
                "PrimaryUpdateEvent requires exactly one of 'instrument' or 'listing'"
            )
        return self


class StatusUpdateEvent(BaseCorporateActionEvent):
    action_type: Literal[CorporateActionType.STATUS_UPDATE] = CorporateActionType.STATUS_UPDATE
    issuer: IssuerRef | None = None
    instrument: InstrumentRef | None = None
    listing: ListingRef | None = None
    issuer_status: IssuerStatus | None = None
    instrument_status: InstrumentStatus | None = None
    listing_status: ListingStatus | None = None
    delisting_reason: DelistingReason | None = None
    close_active_windows: bool = True
    close_issuer_history: bool = False
    auto_reelect_primary: bool = True

    @model_validator(mode="after")
    def _validate_target_and_status(self) -> StatusUpdateEvent:
        targets = sum(x is not None for x in (self.issuer, self.instrument, self.listing))
        if targets != 1:
            raise ValueError(
                "StatusUpdateEvent requires exactly one of 'issuer', 'instrument', or 'listing'"
            )
        if self.issuer is not None:
            if self.issuer_status is None:
                raise ValueError("StatusUpdateEvent with 'issuer' requires 'issuer_status'")
            if self.instrument_status is not None or self.listing_status is not None:
                raise ValueError(
                    "StatusUpdateEvent with 'issuer' must not specify 'instrument_status' "
                    "or 'listing_status'"
                )
            if self.delisting_reason is not None:
                raise ValueError(
                    "StatusUpdateEvent with 'issuer' must not specify 'delisting_reason'"
                )
        elif self.instrument is not None:
            if self.instrument_status is None:
                raise ValueError(
                    "StatusUpdateEvent with 'instrument' requires 'instrument_status'"
                )
            if self.issuer_status is not None or self.listing_status is not None:
                raise ValueError(
                    "StatusUpdateEvent with 'instrument' must not specify 'issuer_status' "
                    "or 'listing_status'"
                )
            if self.delisting_reason is not None:
                raise ValueError(
                    "StatusUpdateEvent with 'instrument' must not specify 'delisting_reason'"
                )
            if self.close_issuer_history:
                raise ValueError(
                    "StatusUpdateEvent 'close_issuer_history' is only valid when targeting 'issuer'"
                )
        else:
            if self.listing_status is None:
                raise ValueError("StatusUpdateEvent with 'listing' requires 'listing_status'")
            if self.issuer_status is not None or self.instrument_status is not None:
                raise ValueError(
                    "StatusUpdateEvent with 'listing' must not specify 'issuer_status' "
                    "or 'instrument_status'"
                )
            if self.delisting_reason is not None and self.listing_status != ListingStatus.DELISTED:
                raise ValueError(
                    "StatusUpdateEvent 'delisting_reason' requires listing_status='delisted'"
                )
            if self.close_issuer_history:
                raise ValueError(
                    "StatusUpdateEvent 'close_issuer_history' is only valid when targeting 'issuer'"
                )
        return self


CorporateActionEventInput = Annotated[
    TickerChangeEvent
    | IdentifierChangeEvent
    | DelistingEvent
    | MergerEvent
    | AcquisitionEvent
    | SpinoffEvent
    | ConversionEvent
    | BankruptcyEvent
    | ExchangeTransferEvent
    | IssuerRenameEvent
    | PrimaryUpdateEvent
    | StatusUpdateEvent,
    Field(discriminator="action_type"),
]

CORPORATE_ACTION_EVENT_ADAPTER: TypeAdapter[CorporateActionEventInput] = TypeAdapter(
    CorporateActionEventInput
)


# ----------------------------------------------------------------------
# Execution Options & Results
# ----------------------------------------------------------------------


class CorporateActionApplyOptions(DomainModel):
    """Execution flags controlling single-event or replay behavior."""

    dry_run: bool = False
    allow_historical_splice: bool = False


class CorporateActionOutcome(DomainModel):
    """Structured outcome returned by CorporateActionService and replay runs."""

    event_id: UUID | None = None
    source: str
    external_event_id: str
    event_fingerprint_sha256: str
    action_type: CorporateActionType
    effective_date: date
    status: CorporateActionStatus
    changed: bool
    dry_run: bool = False
    summary: dict[str, Any] = Field(default_factory=dict)
    affected_entities: tuple[CorporateActionAffectedEntity, ...] = ()
    lineage_edge_id: UUID | None = None
    error_code: str | None = None
    error_detail: str | None = None
