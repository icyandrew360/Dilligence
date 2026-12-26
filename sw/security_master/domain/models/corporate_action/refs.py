"""Target selectors, successor bootstrap specs, and identifier-change items for corporate actions."""

from __future__ import annotations

from typing import Annotated, Literal
from uuid import UUID

from pydantic import AfterValidator, model_validator

from sw.security_master.domain.enums import (
    ListingIdentifierType,
    SecurityIdentifierType,
    SecurityType,
)
from sw.security_master.domain.models.base import DomainModel, NonEmptyStr, UpperCodeStr
from sw.security_master.domain.models.issuer import canonicalize_cik

CanonicalCikStr = Annotated[NonEmptyStr, AfterValidator(canonicalize_cik)]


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
