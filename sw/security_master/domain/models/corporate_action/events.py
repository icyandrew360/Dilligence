"""Discriminated union of corporate action and lifecycle maintenance event commands."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Annotated, Any, Literal

from pydantic import Field, TypeAdapter, model_validator

from sw.core.hashing import canonical_json_sha256
from sw.security_master.domain.enums import (
    CorporateActionType,
    DelistingReason,
    InstrumentStatus,
    IssuerStatus,
    ListingStatus,
)
from sw.security_master.domain.models.base import DomainModel, NonEmptyStr, UpperCodeStr
from sw.security_master.domain.models.corporate_action.refs import (
    CanonicalCikStr,
    InstrumentRef,
    IssuerRef,
    ListingIdentifierChangeItem,
    ListingRef,
    NewListingIdentifierSpec,
    SecurityIdentifierChangeItem,
    SuccessorEntitySpec,
)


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
        return canonical_json_sha256(self.canonical_payload_dict())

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
