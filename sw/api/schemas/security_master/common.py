"""Shared Security Master API schema type aliases and validators."""

from __future__ import annotations

from typing import Annotated

from pydantic import BeforeValidator

from sw.security_master.domain.enums import (
    ListingIdentifierType,
    ResolutionIdentifierType,
    SecurityIdentifierType,
)


def _uppercase_if_str(value: object) -> object:
    if isinstance(value, str):
        return value.strip().upper()
    return value


CaseInsensitiveResolutionIdentifierType = Annotated[
    ResolutionIdentifierType,
    BeforeValidator(_uppercase_if_str),
]
CaseInsensitiveSecurityIdentifierType = Annotated[
    SecurityIdentifierType,
    BeforeValidator(_uppercase_if_str),
]
CaseInsensitiveListingIdentifierType = Annotated[
    ListingIdentifierType,
    BeforeValidator(_uppercase_if_str),
]

