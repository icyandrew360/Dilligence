"""Thin CorporateActionService facade dispatching to cohesive workflow handlers."""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Sequence
from typing import Any
from uuid import UUID

from sw.security_master.domain.enums import CorporateActionStatus
from sw.security_master.domain.exceptions import DomainConstraintError
from sw.security_master.domain.models.corporate_action import (
    AcquisitionEvent,
    BankruptcyEvent,
    ConversionEvent,
    CorporateActionAffectedEntity,
    CorporateActionApplyOptions,
    CorporateActionEventInput,
    CorporateActionOutcome,
    DelistingEvent,
    ExchangeTransferEvent,
    IdentifierChangeEvent,
    IssuerRenameEvent,
    MergerEvent,
    PrimaryUpdateEvent,
    SpinoffEvent,
    StatusUpdateEvent,
    TickerChangeEvent,
)
from sw.security_master.domain.repositories.unit_of_work import SecurityMasterUnitOfWork
from sw.security_master.services.corporate_actions.handlers.delisting import apply_delisting
from sw.security_master.services.corporate_actions.handlers.identifiers import (
    apply_identifier_change,
    apply_ticker_change,
    apply_ticker_swap_group,
)
from sw.security_master.services.corporate_actions.handlers.lineage_events import (
    apply_bankruptcy,
    apply_combination,
    apply_conversion,
    apply_spinoff,
)
from sw.security_master.services.corporate_actions.handlers.maintenance import (
    apply_exchange_transfer,
    apply_issuer_rename,
    apply_primary_update,
    apply_status_update,
)
from sw.security_master.services.corporate_actions.lifecycle import dedupe_affected

_HandlerResult = tuple[bool, dict[str, Any], list[CorporateActionAffectedEntity], UUID | None]
_EventHandler = Callable[
    [SecurityMasterUnitOfWork, Any, CorporateActionApplyOptions],
    Awaitable[_HandlerResult],
]


def _without_options(
    fn: Callable[[SecurityMasterUnitOfWork, Any], Awaitable[_HandlerResult]],
) -> _EventHandler:
    async def _wrapped(
        uow: SecurityMasterUnitOfWork,
        event: Any,
        _options: CorporateActionApplyOptions,
    ) -> _HandlerResult:
        return await fn(uow, event)

    return _wrapped


_EVENT_HANDLERS: dict[type[Any], _EventHandler] = {
    TickerChangeEvent: apply_ticker_change,
    IdentifierChangeEvent: apply_identifier_change,
    DelistingEvent: _without_options(apply_delisting),
    MergerEvent: _without_options(apply_combination),
    AcquisitionEvent: _without_options(apply_combination),
    SpinoffEvent: _without_options(apply_spinoff),
    ConversionEvent: _without_options(apply_conversion),
    BankruptcyEvent: _without_options(apply_bankruptcy),
    ExchangeTransferEvent: _without_options(apply_exchange_transfer),
    IssuerRenameEvent: apply_issuer_rename,
    PrimaryUpdateEvent: _without_options(apply_primary_update),
    StatusUpdateEvent: _without_options(apply_status_update),
}


class CorporateActionService:
    """Executes atomic, multi-entity corporate action workflows over SecurityMasterUnitOfWork."""

    async def apply_event_in_uow(
        self,
        uow: SecurityMasterUnitOfWork,
        event: CorporateActionEventInput,
        *,
        options: CorporateActionApplyOptions | None = None,
    ) -> CorporateActionOutcome:
        """Apply a single corporate action event inside an active SecurityMasterUnitOfWork."""
        opts = options or CorporateActionApplyOptions()
        handler = _EVENT_HANDLERS.get(type(event))
        if handler is None:
            raise DomainConstraintError(f"Unsupported action_type: {event.action_type}")

        changed, summary, affected, lineage_id = await handler(uow, event, opts)
        status = CorporateActionStatus.APPLIED if changed else CorporateActionStatus.SKIPPED_NOOP
        return CorporateActionOutcome(
            source=event.source,
            external_event_id=event.resolved_external_event_id(),
            event_fingerprint_sha256=event.fingerprint_sha256(),
            action_type=event.action_type,
            effective_date=event.effective_date,
            status=status,
            changed=changed,
            dry_run=opts.dry_run,
            summary=summary,
            affected_entities=dedupe_affected(affected),
            lineage_edge_id=lineage_id,
        )

    async def apply_ticker_swap_group_in_uow(
        self,
        uow: SecurityMasterUnitOfWork,
        events: Sequence[TickerChangeEvent],
        *,
        options: CorporateActionApplyOptions | None = None,
    ) -> list[CorporateActionOutcome]:
        """Atomically apply a same-day circular ticker swap cycle via two-phase close-then-open."""
        return await apply_ticker_swap_group(uow, events, options=options)

