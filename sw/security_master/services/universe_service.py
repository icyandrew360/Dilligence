"""Survivorship-bias-free point-in-time Universe Service."""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any
from uuid import UUID

from psycopg import AsyncConnection

from sw.security_master.domain.enums import DelistingReason, UniverseGrain
from sw.security_master.domain.exceptions import InvalidQueryError
from sw.security_master.domain.models.base import DomainModel
from sw.security_master.services._base import BaseReadService
from sw.security_master.services.models import (
    UniverseDiff,
    UniverseExit,
    UniverseFilter,
    UniverseMember,
    UniverseRangeMember,
    UniverseSnapshot,
)


class _ListingExitRow(DomainModel):
    listing_id: UUID
    delisted_date: date | None = None
    delisting_reason: DelistingReason | None = None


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


class UniverseService(BaseReadService):
    """Query survivorship-bias-free active universes, range panels, and diffs as of any date.

    All queries filter strictly on lifecycle/validity date bounds (``listed_date``,
    ``delisted_date``, ``valid_from``/``valid_to``) and never on current-state ``status``
    or ``is_primary`` flags.
    """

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

        async with self._connection() as conn:
            members = await self._query_active_universe(conn, as_of_date, effective_filters)
        return UniverseSnapshot(
            as_of_date=as_of_date,
            filters=effective_filters,
            members=tuple(members),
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

        window_end_exclusive = end_date + timedelta(days=1)
        params: dict[str, Any] = {
            "start_date": start_date,
            "end_date": end_date,
            "window_end_excl": window_end_exclusive,
            "preferred_exchanges": (
                [str(e) for e in effective_filters.preferred_exchanges]
                if effective_filters.preferred_exchanges is not None
                else None
            ),
        }

        where_clauses = [
            "l.listed_date IS NOT NULL",
            "l.listed_date <= %(end_date)s::date",
            "(l.delisted_date IS NULL OR l.delisted_date > %(start_date)s::date)",
            "(l.delisted_date IS NULL OR l.listed_date < l.delisted_date)",
        ]
        if effective_filters.exchanges is not None:
            params["exchanges"] = [str(e) for e in effective_filters.exchanges]
            where_clauses.append("l.exchange = ANY(%(exchanges)s::text[])")
        if effective_filters.security_types is not None:
            params["security_types"] = [str(st) for st in effective_filters.security_types]
            where_clauses.append("i.security_type = ANY(%(security_types)s::text[])")
        if effective_filters.currencies is not None:
            params["currencies"] = [str(c) for c in effective_filters.currencies]
            where_clauses.append("l.currency = ANY(%(currencies)s::text[])")
        if effective_filters.countries is not None:
            params["countries"] = [str(c) for c in effective_filters.countries]
            where_clauses.append(
                """
                EXISTS (
                    SELECT 1
                    FROM reference.issuer_history ih_f
                    WHERE ih_f.issuer_id = i.issuer_id
                      AND ih_f.country = ANY(%(countries)s::text[])
                      AND daterange(ih_f.valid_from, ih_f.valid_to, '[)')
                          && daterange(%(start_date)s::date, %(window_end_excl)s::date, '[)')
                )
                """
            )
        if effective_filters.require_active_ticker:
            where_clauses.append(
                """
                EXISTS (
                    SELECT 1
                    FROM reference.listing_ticker lt_f
                    WHERE lt_f.listing_id = l.listing_id
                      AND lt_f.exchange = l.exchange
                      AND daterange(lt_f.valid_from, lt_f.valid_to, '[)')
                          && daterange(%(start_date)s::date, %(window_end_excl)s::date, '[)')
                )
                """
            )

        where_sql = " AND ".join(where_clauses)
        # Representative PIT date within [start_date, end_date] that is guaranteed active
        # for the listing: the last day in the window before delisting.
        rep_date_expr = "LEAST(%(end_date)s::date, COALESCE(l.delisted_date - 1, %(end_date)s::date))"

        base_select = f"""
            SELECT
                l.listing_id,
                i.instrument_id,
                i.issuer_id,
                l.exchange,
                l.currency,
                lt.ticker,
                i.security_type,
                i.share_class,
                i.share_class_figi,
                ih.legal_name,
                ih.cik,
                ih.country,
                l.listed_date,
                CASE
                    WHEN l.delisted_date IS NOT NULL AND l.delisted_date <= %(end_date)s::date
                    THEN l.delisted_date
                    ELSE NULL
                END AS delisted_date,
                CASE
                    WHEN l.delisted_date IS NOT NULL AND l.delisted_date <= %(end_date)s::date
                    THEN l.delisting_reason
                    ELSE NULL
                END AS delisting_reason
            FROM reference.listing l
            JOIN reference.instrument i
              ON i.instrument_id = l.instrument_id
            LEFT JOIN reference.listing_ticker lt
              ON lt.listing_id = l.listing_id
             AND lt.exchange = l.exchange
             AND daterange(lt.valid_from, lt.valid_to, '[)') @> ({rep_date_expr})
            LEFT JOIN reference.issuer_history ih
              ON ih.issuer_id = i.issuer_id
             AND daterange(ih.valid_from, ih.valid_to, '[)') @> ({rep_date_expr})
            WHERE {where_sql}
        """

        if effective_filters.grain == UniverseGrain.INSTRUMENT:
            query = f"""
                SELECT *
                FROM (
                    SELECT DISTINCT ON (sub.instrument_id) sub.*
                    FROM ({base_select}) sub
                    ORDER BY
                        sub.instrument_id ASC,
                        COALESCE(
                            array_position(%(preferred_exchanges)s::text[], sub.exchange),
                            2147483647
                        ) ASC,
                        sub.listed_date ASC,
                        sub.exchange ASC,
                        sub.listing_id ASC
                ) dedup
                ORDER BY dedup.exchange ASC, dedup.ticker ASC NULLS LAST, dedup.instrument_id ASC
            """
        else:
            query = f"""
                {base_select}
                ORDER BY l.exchange ASC, lt.ticker ASC NULLS LAST, l.listing_id ASC
            """

        async with self._connection() as conn:
            return await self._fetch_all(conn, query, params, UniverseRangeMember)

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

        async with self._connection(repeatable_read=True) as conn:
            from_members = await self._query_active_universe(conn, from_date, effective_filters)
            to_members = await self._query_active_universe(conn, to_date, effective_filters)

            def _key(member: UniverseMember) -> UUID:
                if effective_filters.grain == UniverseGrain.INSTRUMENT:
                    return member.instrument_id
                return member.listing_id

            from_map = {_key(m): m for m in from_members}
            to_map = {_key(m): m for m in to_members}

            added = tuple(m for m in to_members if _key(m) not in from_map)
            removed_members = [m for m in from_members if _key(m) not in to_map]
            retained_count = sum(1 for k in from_map if k in to_map)

            exit_info_by_listing: dict[UUID, _ListingExitRow] = {}
            if removed_members:
                exit_rows = await self._fetch_listing_exits(
                    conn,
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

    # ------------------------------------------------------------------
    # Internal SQL helpers
    # ------------------------------------------------------------------

    async def _query_active_universe(
        self,
        conn: AsyncConnection[Any],
        as_of_date: date,
        filters: UniverseFilter,
    ) -> list[UniverseMember]:
        ticker_join = "JOIN" if filters.require_active_ticker else "LEFT JOIN"
        params: dict[str, Any] = {
            "as_of": as_of_date,
            "preferred_exchanges": (
                [str(e) for e in filters.preferred_exchanges]
                if filters.preferred_exchanges is not None
                else None
            ),
        }

        where_clauses = [
            "l.listed_date IS NOT NULL",
            "l.listed_date <= %(as_of)s::date",
            "(l.delisted_date IS NULL OR %(as_of)s::date < l.delisted_date)",
        ]
        if filters.exchanges is not None:
            params["exchanges"] = [str(e) for e in filters.exchanges]
            where_clauses.append("l.exchange = ANY(%(exchanges)s::text[])")
        if filters.security_types is not None:
            params["security_types"] = [str(st) for st in filters.security_types]
            where_clauses.append("i.security_type = ANY(%(security_types)s::text[])")
        if filters.currencies is not None:
            params["currencies"] = [str(c) for c in filters.currencies]
            where_clauses.append("l.currency = ANY(%(currencies)s::text[])")
        if filters.countries is not None:
            params["countries"] = [str(c) for c in filters.countries]
            where_clauses.append("ih.country = ANY(%(countries)s::text[])")

        where_sql = " AND ".join(where_clauses)
        base_select = f"""
            SELECT
                l.listing_id,
                i.instrument_id,
                i.issuer_id,
                l.exchange,
                l.currency,
                lt.ticker,
                i.security_type,
                i.share_class,
                i.share_class_figi,
                ih.legal_name,
                ih.cik,
                ih.country,
                l.listed_date
            FROM reference.listing l
            JOIN reference.instrument i
              ON i.instrument_id = l.instrument_id
            {ticker_join} reference.listing_ticker lt
              ON lt.listing_id = l.listing_id
             AND lt.exchange = l.exchange
             AND daterange(lt.valid_from, lt.valid_to, '[)') @> %(as_of)s::date
            LEFT JOIN reference.issuer_history ih
              ON ih.issuer_id = i.issuer_id
             AND daterange(ih.valid_from, ih.valid_to, '[)') @> %(as_of)s::date
            WHERE {where_sql}
        """

        if filters.grain == UniverseGrain.INSTRUMENT:
            query = f"""
                SELECT *
                FROM (
                    SELECT DISTINCT ON (sub.instrument_id) sub.*
                    FROM ({base_select}) sub
                    ORDER BY
                        sub.instrument_id ASC,
                        COALESCE(
                            array_position(%(preferred_exchanges)s::text[], sub.exchange),
                            2147483647
                        ) ASC,
                        sub.listed_date ASC,
                        sub.exchange ASC,
                        sub.listing_id ASC
                ) dedup
                ORDER BY dedup.exchange ASC, dedup.ticker ASC NULLS LAST, dedup.instrument_id ASC
            """
        else:
            query = f"""
                {base_select}
                ORDER BY l.exchange ASC, lt.ticker ASC NULLS LAST, l.listing_id ASC
            """

        return await self._fetch_all(conn, query, params, UniverseMember)

    async def _fetch_listing_exits(
        self,
        conn: AsyncConnection[Any],
        listing_ids: list[UUID],
        *,
        to_date: date,
    ) -> list[_ListingExitRow]:
        query = """
            SELECT
                listing_id,
                CASE
                    WHEN delisted_date IS NOT NULL AND delisted_date <= %(to_date)s::date
                    THEN delisted_date
                    ELSE NULL
                END AS delisted_date,
                CASE
                    WHEN delisted_date IS NOT NULL AND delisted_date <= %(to_date)s::date
                    THEN delisting_reason
                    ELSE NULL
                END AS delisting_reason
            FROM reference.listing
            WHERE listing_id = ANY(%(listing_ids)s::uuid[])
        """
        return await self._fetch_all(
            conn,
            query,
            {"listing_ids": listing_ids, "to_date": to_date},
            _ListingExitRow,
        )
