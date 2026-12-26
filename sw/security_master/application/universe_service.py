"""Survivorship-bias-free point-in-time Universe application service (zero SQL / zero psycopg)."""

from __future__ import annotations

from datetime import date
from typing import Any, Self
from uuid import UUID

from sw.core.database.postgres import PostgresClient
from sw.security_master.application.dto import (
    UniverseDiff,
    UniverseExit,
    UniverseFilter,
    UniverseMember,
    UniverseRangeMember,
    UniverseSnapshot,
)
from sw.security_master.domain.enums import UniverseGrain
from sw.security_master.domain.exceptions import InvalidQueryError
from sw.security_master.persistence.queries.universe import ListingExitRow
from sw.security_master.persistence.unit_of_work import (
    SecurityMasterUnitOfWork,
    open_read_uow,
)


def _has_empty_filter_collection(filters: UniverseFilter) -> bool:
    for field in (
        filters.exchanges,
        filters.security_types,
        filters.currencies,
        filters.countries,
    ):
        if field is not None and len(field) == 0:
            return True
    return False


def _filter_kwargs(filters: UniverseFilter) -> dict[str, Any]:
    return {
        "exchanges": [str(e) for e in filters.exchanges] if filters.exchanges is not None else None,
        "security_types": (
            [str(st) for st in filters.security_types]
            if filters.security_types is not None
            else None
        ),
        "currencies": (
            [str(c) for c in filters.currencies] if filters.currencies is not None else None
        ),
        "countries": [str(c) for c in filters.countries] if filters.countries is not None else None,
        "grain": filters.grain,
        "require_active_ticker": filters.require_active_ticker,
        "preferred_exchanges": (
            [str(e) for e in filters.preferred_exchanges]
            if filters.preferred_exchanges is not None
            else None
        ),
    }


class UniverseService:
    """Query survivorship-bias-free active universes, range panels, and diffs as of any date.

    All queries filter strictly on lifecycle/validity date bounds (``listed_date``,
    ``delisted_date``, ``valid_from``/``valid_to``) and never on current-state ``status``
    or ``is_primary`` flags.
    """

    def __init__(
        self,
        postgres: PostgresClient | None = None,
        *,
        uow: SecurityMasterUnitOfWork | None = None,
        conn: Any | None = None,
        timeout: float = 5.0,
        statement_timeout_ms: int | None = None,
    ) -> None:
        if sum(x is not None for x in (postgres, uow, conn)) != 1:
            raise ValueError("Provide exactly one of 'postgres', 'uow', or 'conn'")
        self._postgres = postgres
        self._external_uow = uow
        self._external_conn = conn
        self._timeout = timeout
        self._statement_timeout_ms = statement_timeout_ms

    @classmethod
    def from_uow(cls, uow: SecurityMasterUnitOfWork) -> Self:
        """Bind the service to an active SecurityMasterUnitOfWork."""
        return cls(uow=uow)

    @classmethod
    def from_connection(cls, conn: Any) -> Self:
        """Bind the service to an existing caller-managed database connection."""
        return cls(conn=conn)

    def _read_uow(self, *, repeatable_read: bool = True) -> Any:
        return open_read_uow(
            postgres=self._postgres,
            uow=self._external_uow,
            conn=self._external_conn,
            timeout=self._timeout,
            repeatable_read=repeatable_read,
            statement_timeout_ms=self._statement_timeout_ms,
        )

    async def get_active_universe(
        self,
        as_of_date: date,
        filters: UniverseFilter | None = None,
    ) -> UniverseSnapshot:
        """Return all active listings or instruments as of ``as_of_date`` without survivorship bias."""
        effective_filters = filters or UniverseFilter()
        if _has_empty_filter_collection(effective_filters):
            return UniverseSnapshot(
                as_of_date=as_of_date,
                filters=effective_filters,
                members=(),
            )

        async with self._read_uow() as uow:
            rows = await uow.universe_queries.query_active_universe(
                as_of_date,
                **_filter_kwargs(effective_filters),
            )
        members = tuple(UniverseMember.model_validate(row) for row in rows)
        return UniverseSnapshot(
            as_of_date=as_of_date,
            filters=effective_filters,
            members=members,
        )

    async def get_universe_over_range(
        self,
        start_date: date,
        end_date: date,
        filters: UniverseFilter | None = None,
    ) -> list[UniverseRangeMember]:
        """Return all listings/instruments active on at least one day in ``[start_date, end_date]``.

        Delisting metadata is masked to ``None`` if ``delisted_date > end_date`` to prevent
        look-ahead bias beyond the requested window.
        """
        if start_date > end_date:
            raise InvalidQueryError(
                f"start_date ({start_date}) cannot be after end_date ({end_date})"
            )

        effective_filters = filters or UniverseFilter()
        if _has_empty_filter_collection(effective_filters):
            return []

        async with self._read_uow() as uow:
            rows = await uow.universe_queries.query_universe_over_range(
                start_date,
                end_date,
                **_filter_kwargs(effective_filters),
            )
        return [UniverseRangeMember.model_validate(row) for row in rows]

    async def diff_universe(
        self,
        from_date: date,
        to_date: date,
        filters: UniverseFilter | None = None,
    ) -> UniverseDiff:
        """Compute universe additions and exits (with delisting metadata) from ``from_date`` to ``to_date``."""
        if from_date > to_date:
            raise InvalidQueryError(
                f"from_date ({from_date}) cannot be after to_date ({to_date})"
            )

        effective_filters = filters or UniverseFilter()
        if _has_empty_filter_collection(effective_filters):
            return UniverseDiff(
                from_date=from_date,
                to_date=to_date,
                filters=effective_filters,
            )

        kwargs = _filter_kwargs(effective_filters)
        async with self._read_uow(repeatable_read=True) as uow:
            from_rows = await uow.universe_queries.query_active_universe(from_date, **kwargs)
            to_rows = await uow.universe_queries.query_active_universe(to_date, **kwargs)
            from_members = [UniverseMember.model_validate(r) for r in from_rows]
            to_members = [UniverseMember.model_validate(r) for r in to_rows]

            def _key(member: UniverseMember) -> UUID:
                if effective_filters.grain == UniverseGrain.INSTRUMENT:
                    return member.instrument_id
                return member.listing_id

            from_map = {_key(m): m for m in from_members}
            to_map = {_key(m): m for m in to_members}

            added = tuple(m for m in to_members if _key(m) not in from_map)
            removed_members = [m for m in from_members if _key(m) not in to_map]
            retained_count = sum(1 for k in from_map if k in to_map)

            exit_info_by_listing: dict[UUID, ListingExitRow] = {}
            if removed_members:
                exit_rows = await uow.universe_queries.fetch_listing_exits(
                    [m.listing_id for m in removed_members],
                    to_date=to_date,
                )
                exit_info_by_listing = {row.listing_id: row for row in exit_rows}

            removed = tuple(
                UniverseExit(
                    member=m,
                    delisted_date=(
                        exit_info_by_listing[m.listing_id].delisted_date
                        if m.listing_id in exit_info_by_listing
                        else None
                    ),
                    delisting_reason=(
                        exit_info_by_listing[m.listing_id].delisting_reason
                        if m.listing_id in exit_info_by_listing
                        else None
                    ),
                )
                for m in removed_members
            )

        return UniverseDiff(
            from_date=from_date,
            to_date=to_date,
            filters=effective_filters,
            added=added,
            removed=removed,
            retained_count=retained_count,
        )
