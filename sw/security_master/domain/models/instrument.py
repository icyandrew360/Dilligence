"""Pydantic domain models for reference.instrument."""

from __future__ import annotations

from typing import ClassVar
from uuid import UUID

from sw.security_master.domain.enums import InstrumentStatus, SecurityType
from sw.security_master.domain.models.base import (
    AuditTimestampsMixin,
    DomainModel,
    NonEmptyStr,
    UpdateModel,
    UpperCodeStr,
)


class Instrument(AuditTimestampsMixin):
    instrument_id: UUID
    issuer_id: UUID
    security_type: SecurityType
    share_class: NonEmptyStr | None = None
    share_class_figi: UpperCodeStr | None = None
    is_primary: bool
    status: InstrumentStatus


class InstrumentCreate(DomainModel):
    issuer_id: UUID
    security_type: SecurityType
    share_class: NonEmptyStr | None = None
    share_class_figi: UpperCodeStr | None = None
    is_primary: bool = False
    status: InstrumentStatus = InstrumentStatus.ACTIVE


class InstrumentUpdate(UpdateModel):
    _non_nullable_fields: ClassVar[frozenset[str]] = frozenset(
        {"security_type", "is_primary", "status"}
    )

    security_type: SecurityType | None = None
    share_class: NonEmptyStr | None = None
    share_class_figi: UpperCodeStr | None = None
    is_primary: bool | None = None
    status: InstrumentStatus | None = None
