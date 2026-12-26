"""Pure corporate-action error classification and syntactic causal-barrier key extraction."""

from __future__ import annotations

from sw.security_master.domain.exceptions import (
    AmbiguousResolutionError,
    DomainConstraintError,
    DuplicateEntityError,
    EntityNotFoundError,
    ForeignKeyViolationError,
    TemporalOverlapError,
    TemporalValidationError,
)
from sw.security_master.domain.models.corporate_action import (
    AcquisitionEvent,
    BankruptcyEvent,
    ConversionEvent,
    CorporateActionEventInput,
    DelistingEvent,
    ExchangeTransferEvent,
    IdentifierChangeEvent,
    InstrumentRef,
    IssuerRef,
    IssuerRenameEvent,
    ListingRef,
    MergerEvent,
    PrimaryUpdateEvent,
    SpinoffEvent,
    StatusUpdateEvent,
    SuccessorEntitySpec,
    TickerChangeEvent,
)


def classify_error_code(exc: Exception) -> str:
    """Map an exception to a stable machine-readable corporate action failure code."""
    explicit_code = getattr(exc, "error_code", None)
    if isinstance(explicit_code, str) and explicit_code:
        return explicit_code
    if isinstance(exc, EntityNotFoundError):
        return "TARGET_NOT_FOUND"
    if isinstance(exc, AmbiguousResolutionError):
        return "TARGET_AMBIGUOUS"
    if isinstance(exc, TemporalOverlapError):
        return "TEMPORAL_OVERLAP"
    if isinstance(exc, TemporalValidationError):
        return "TEMPORAL_VALIDATION_ERROR"
    if isinstance(exc, DuplicateEntityError):
        return "DUPLICATE_ENTITY"
    if isinstance(exc, ForeignKeyViolationError):
        return "FOREIGN_KEY_VIOLATION"
    if isinstance(exc, DomainConstraintError):
        return "DOMAIN_CONSTRAINT_VIOLATION"
    return "CORPORATE_ACTION_ERROR"


def _issuer_ref_key(ref: IssuerRef) -> str:
    if ref.issuer_id is not None:
        return f"issuer:id:{ref.issuer_id}"
    return f"issuer:cik:{ref.cik}"


def _instrument_ref_key(ref: InstrumentRef) -> str:
    if ref.instrument_id is not None:
        return f"instrument:id:{ref.instrument_id}"
    if ref.share_class_figi is not None:
        return f"instrument:scfigi:{ref.share_class_figi}"
    if ref.identifier_type is not None and ref.identifier_value is not None:
        return f"instrument:{ref.identifier_type}:{ref.identifier_value}"
    return f"instrument:cik:{ref.cik}:{ref.security_type}:{ref.share_class}"


def _listing_ref_key(ref: ListingRef) -> str:
    if ref.listing_id is not None:
        return f"listing:id:{ref.listing_id}"
    if ref.exchange is not None and ref.ticker is not None:
        return f"listing:ticker:{ref.exchange}:{ref.ticker}"
    if ref.identifier_type is not None and ref.identifier_value is not None:
        return f"listing:{ref.identifier_type}:{ref.identifier_value}"
    assert ref.instrument is not None
    return f"listing:inst:{_instrument_ref_key(ref.instrument)}:{ref.exchange}"


def _successor_spec_keys(spec: SuccessorEntitySpec) -> set[str]:
    keys: set[str] = set()
    if spec.issuer is not None:
        keys.add(_issuer_ref_key(spec.issuer))
    if spec.new_issuer is not None and spec.new_issuer.cik is not None:
        keys.add(f"issuer:cik:{spec.new_issuer.cik}")
    if spec.share_class_figi is not None:
        keys.add(f"instrument:scfigi:{spec.share_class_figi}")
    for sec_id in spec.security_identifiers:
        keys.add(f"instrument:{sec_id.identifier_type}:{sec_id.identifier_value}")
    for lst in spec.listings:
        keys.add(f"listing:ticker:{lst.exchange}:{lst.ticker}")
        for li in lst.identifiers:
            keys.add(f"listing:{li.identifier_type}:{li.identifier_value}")
    return keys


def causal_keys_for_event(event: CorporateActionEventInput) -> set[str]:
    """Derive syntactic target and output identity keys for causal-barrier failure propagation."""
    keys: set[str] = set()
    if isinstance(event, TickerChangeEvent):
        keys.add(_listing_ref_key(event.listing))
        if event.listing.exchange is not None:
            keys.add(f"listing:ticker:{event.listing.exchange}:{event.new_ticker}")
            if event.old_ticker is not None:
                keys.add(f"listing:ticker:{event.listing.exchange}:{event.old_ticker}")
    elif isinstance(event, IdentifierChangeEvent):
        if event.instrument is not None:
            keys.add(_instrument_ref_key(event.instrument))
        if event.listing is not None:
            keys.add(_listing_ref_key(event.listing))
        for sec_item in event.security_identifiers:
            if sec_item.new_value is not None:
                keys.add(f"instrument:{sec_item.identifier_type}:{sec_item.new_value}")
            if sec_item.previous_value is not None:
                keys.add(f"instrument:{sec_item.identifier_type}:{sec_item.previous_value}")
        for lst_item in event.listing_identifiers:
            if lst_item.new_value is not None:
                keys.add(f"listing:{lst_item.identifier_type}:{lst_item.new_value}")
    elif isinstance(event, DelistingEvent):
        if event.listing is not None:
            keys.add(_listing_ref_key(event.listing))
        if event.instrument is not None:
            keys.add(_instrument_ref_key(event.instrument))
    elif isinstance(event, (MergerEvent, AcquisitionEvent, BankruptcyEvent, ConversionEvent)):
        keys.add(_instrument_ref_key(event.predecessor))
        if event.successor is not None:
            keys.add(_instrument_ref_key(event.successor))
        if event.successor_spec is not None:
            keys.update(_successor_spec_keys(event.successor_spec))
    elif isinstance(event, SpinoffEvent):
        keys.add(_instrument_ref_key(event.parent))
        if event.child is not None:
            keys.add(_instrument_ref_key(event.child))
        if event.child_spec is not None:
            keys.update(_successor_spec_keys(event.child_spec))
    elif isinstance(event, ExchangeTransferEvent):
        keys.add(_listing_ref_key(event.listing))
        dest_ticker = event.new_ticker or event.listing.ticker
        if dest_ticker is not None:
            keys.add(f"listing:ticker:{event.new_exchange}:{dest_ticker}")
        for li in event.new_listing_identifiers:
            keys.add(f"listing:{li.identifier_type}:{li.identifier_value}")
    elif isinstance(event, IssuerRenameEvent):
        keys.add(_issuer_ref_key(event.issuer))
        if event.cik is not None:
            keys.add(f"issuer:cik:{event.cik}")
    elif isinstance(event, PrimaryUpdateEvent):
        if event.instrument is not None:
            keys.add(_instrument_ref_key(event.instrument))
        if event.listing is not None:
            keys.add(_listing_ref_key(event.listing))
    elif isinstance(event, StatusUpdateEvent):
        if event.issuer is not None:
            keys.add(_issuer_ref_key(event.issuer))
        if event.instrument is not None:
            keys.add(_instrument_ref_key(event.instrument))
        if event.listing is not None:
            keys.add(_listing_ref_key(event.listing))
    return keys
