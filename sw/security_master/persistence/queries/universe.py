"""PostgreSQL survivorship-bias-free point-in-time universe SQL query gateway."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import date, timedelta
from typing import Any
from uuid import UUID

from psycopg import AsyncConnection
from psycopg.rows import dict_row

from sw.core.database.rows import pydantic_row
from sw.security_master.domain.enums import DelistingReason, UniverseGrain
from sw.security_master.domain.models.base import DomainModel
from sw.security_master.persistence.errors import translate_pg_errors


class ListingExitRow(DomainModel):
    """Delisting metadata masked to a point-in-time upper bound ``to_date``."""

    listing_id: UUID
    delisted_date: date | None = None
    delisting_reason: DelistingReason | None = None


class UniverseQueryGateway:
    """Read-only SQL gateway executing PIT universe snapshot, range, and exit queries."""

    def __init__(self, conn: AsyncConnection[Any]) -> None:
        self._conn = conn

    async def query_active_universe(
        self,
        as_of_date: date,
        *,
        exchanges: Sequence[str] | None = None,
        security_types: Sequence[str] | None = None,
        currencies: Sequence[str] | None = None,
        countries: Sequence[str] | None = None,
        grain: UniverseGrain = UniverseGrain.LISTING,
        require_active_ticker: bool = False,
        preferred_exchanges: Sequence[str] | None = None,
    ) -> list[dict[str, Any]]:
        """Query all active listings/instruments as of ``as_of_date`` without survivorship bias."""
        ticker_join = "JOIN" if require_active_ticker else "LEFT JOIN"
        params: dict[str, Any] = {
            "as_of": as_of_date,
            "preferred_exchanges": (
                list(preferred_exchanges) if preferred_exchanges is not None else None
            ),
        }

        where_clauses = [
            "l.listed_date IS NOT NULL",
            "l.listed_date <= %(as_of)s::date",
            "(l.delisted_date IS NULL OR %(as_of)s::date < l.delisted_date)",
        ]
        if exchanges is not None:
            params["exchanges"] = list(exchanges)
            where_clauses.append("l.exchange = ANY(%(exchanges)s::text[])")
        if security_types is not None:
            params["security_types"] = list(security_types)
            where_clauses.append("i.security_type = ANY(%(security_types)s::text[])")
        if currencies is not None:
            params["currencies"] = list(currencies)
            where_clauses.append("l.currency = ANY(%(currencies)s::text[])")
        if countries is not None:
            params["countries"] = list(countries)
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

        if grain == UniverseGrain.INSTRUMENT:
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

        async with (
            translate_pg_errors(),
            self._conn.cursor(row_factory=dict_row) as cur,
        ):
            await cur.execute(query, params)
            return await cur.fetchall()

    async def query_universe_over_range(
        self,
        start_date: date,
        end_date: date,
        *,
        exchanges: Sequence[str] | None = None,
        security_types: Sequence[str] | None = None,
        currencies: Sequence[str] | None = None,
        countries: Sequence[str] | None = None,
        grain: UniverseGrain = UniverseGrain.LISTING,
        require_active_ticker: bool = False,
        preferred_exchanges: Sequence[str] | None = None,
    ) -> list[dict[str, Any]]:
        """Query listings/instruments active on at least one day in ``[start_date, end_date]``."""
        window_end_exclusive = end_date + timedelta(days=1)
        params: dict[str, Any] = {
            "start_date": start_date,
            "end_date": end_date,
            "window_end_excl": window_end_exclusive,
            "preferred_exchanges": (
                list(preferred_exchanges) if preferred_exchanges is not None else None
            ),
        }

        where_clauses = [
            "l.listed_date IS NOT NULL",
            "l.listed_date <= %(end_date)s::date",
            "(l.delisted_date IS NULL OR l.delisted_date > %(start_date)s::date)",
            "(l.delisted_date IS NULL OR l.listed_date < l.delisted_date)",
        ]
        if exchanges is not None:
            params["exchanges"] = list(exchanges)
            where_clauses.append("l.exchange = ANY(%(exchanges)s::text[])")
        if security_types is not None:
            params["security_types"] = list(security_types)
            where_clauses.append("i.security_type = ANY(%(security_types)s::text[])")
        if currencies is not None:
            params["currencies"] = list(currencies)
            where_clauses.append("l.currency = ANY(%(currencies)s::text[])")
        if countries is not None:
            params["countries"] = list(countries)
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
        if require_active_ticker:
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
        rep_date_expr = (
            "LEAST(%(end_date)s::date, COALESCE(l.delisted_date - 1, %(end_date)s::date))"
        )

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

        if grain == UniverseGrain.INSTRUMENT:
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

        async with (
            translate_pg_errors(),
            self._conn.cursor(row_factory=dict_row) as cur,
        ):
            await cur.execute(query, params)
            return await cur.fetchall()

    async def fetch_listing_exits(
        self,
        listing_ids: Sequence[UUID],
        *,
        to_date: date,
    ) -> list[ListingExitRow]:
        """Fetch delisting metadata for exited listings masked to ``to_date``."""
        if not listing_ids:
            return []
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
        async with (
            translate_pg_errors(),
            self._conn.cursor(row_factory=pydantic_row(ListingExitRow)) as cur,
        ):
            await cur.execute(
                query,
                {"listing_ids": list(listing_ids), "to_date": to_date},
            )
            return await cur.fetchall()
