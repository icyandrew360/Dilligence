"""PostgreSQL point-in-time resolution SQL query gateway."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import date
from typing import Any
from uuid import UUID

from psycopg import AsyncConnection
from psycopg.rows import dict_row

from sw.core.database.rows import pydantic_row
from sw.security_master.domain.models.base import DomainModel
from sw.security_master.persistence.errors import translate_pg_errors


class IssuerHistorySnapshotRow(DomainModel):
    """Point-in-time row from reference.issuer_history matched during CIK resolution."""

    issuer_id: UUID
    legal_name: str
    cik: str
    country: str | None = None
    valid_from: date
    valid_to: date | None = None


class ResolutionQueryGateway:
    """Read-only SQL gateway executing single and batched PIT resolution queries."""

    def __init__(self, conn: AsyncConnection[Any]) -> None:
        self._conn = conn

    async def fetch_ticker_matches(
        self,
        ticker: str,
        as_of_date: date,
        *,
        exchange: str | None = None,
    ) -> list[dict[str, Any]]:
        """Return all active listing rows holding ``ticker`` on ``as_of_date``."""
        params: dict[str, Any] = {
            "ticker": ticker,
            "as_of": as_of_date,
        }
        exchange_clause = ""
        if exchange is not None:
            params["exchange"] = exchange
            exchange_clause = "AND lt.exchange = %(exchange)s"

        query = f"""
            SELECT
                i.issuer_id,
                i.instrument_id,
                l.listing_id,
                'TICKER' AS matched_scheme,
                lt.ticker AS matched_value,
                lt.valid_from,
                lt.valid_to,
                l.exchange,
                l.currency,
                lt.ticker,
                l.listed_date,
                l.delisted_date,
                i.security_type,
                i.share_class,
                i.share_class_figi,
                ih.legal_name,
                ih.cik,
                ih.country
            FROM reference.listing_ticker lt
            JOIN reference.listing l
              ON l.listing_id = lt.listing_id
             AND l.exchange = lt.exchange
            JOIN reference.instrument i
              ON i.instrument_id = l.instrument_id
            LEFT JOIN reference.issuer_history ih
              ON ih.issuer_id = i.issuer_id
             AND daterange(ih.valid_from, ih.valid_to, '[)') @> %(as_of)s::date
            WHERE lt.ticker = %(ticker)s
              {exchange_clause}
              AND daterange(lt.valid_from, lt.valid_to, '[)') @> %(as_of)s::date
              AND (l.delisted_date IS NULL OR %(as_of)s::date < l.delisted_date)
            ORDER BY l.exchange ASC, l.listing_id ASC
        """
        return await self._fetch_dict_all(query, params)

    async def fetch_tickers_batch(
        self,
        keys: Sequence[tuple[int, str, str | None, date]],
    ) -> list[tuple[int, dict[str, Any]]]:
        """Resolve a batch of ``(idx, ticker, exchange, as_of_date)`` tuples in one SQL query."""
        if not keys:
            return []

        query = """
            WITH input_keys AS (
                SELECT *
                FROM UNNEST(
                    %(indices)s::int[],
                    %(tickers)s::text[],
                    %(exchanges)s::text[],
                    %(as_of_dates)s::date[]
                ) AS q(idx, ticker, exchange, as_of_date)
            )
            SELECT
                q.idx,
                i.issuer_id,
                i.instrument_id,
                l.listing_id,
                'TICKER' AS matched_scheme,
                lt.ticker AS matched_value,
                lt.valid_from,
                lt.valid_to,
                l.exchange,
                l.currency,
                lt.ticker,
                l.listed_date,
                l.delisted_date,
                i.security_type,
                i.share_class,
                i.share_class_figi,
                ih.legal_name,
                ih.cik,
                ih.country
            FROM input_keys q
            JOIN reference.listing_ticker lt
              ON lt.ticker = q.ticker
             AND (q.exchange IS NULL OR lt.exchange = q.exchange)
             AND daterange(lt.valid_from, lt.valid_to, '[)') @> q.as_of_date
            JOIN reference.listing l
              ON l.listing_id = lt.listing_id
             AND l.exchange = lt.exchange
             AND (l.delisted_date IS NULL OR q.as_of_date < l.delisted_date)
            JOIN reference.instrument i
              ON i.instrument_id = l.instrument_id
            LEFT JOIN reference.issuer_history ih
              ON ih.issuer_id = i.issuer_id
             AND daterange(ih.valid_from, ih.valid_to, '[)') @> q.as_of_date
            ORDER BY q.idx ASC, l.exchange ASC, l.listing_id ASC
        """
        return await self._fetch_indexed_dicts(
            query,
            {
                "indices": [idx for idx, _, _, _ in keys],
                "tickers": [ticker for _, ticker, _, _ in keys],
                "exchanges": [exchange for _, _, exchange, _ in keys],
                "as_of_dates": [as_of for _, _, _, as_of in keys],
            },
        )

    async def fetch_listing_identifier(
        self,
        identifier_type: str,
        identifier_value: str,
        as_of_date: date,
        *,
        exchange: str | None = None,
    ) -> dict[str, Any] | None:
        """Resolve one listing-level identifier (SEDOL, RIC, BBG_TICKER, FIGI_EXCHANGE)."""
        params: dict[str, Any] = {
            "identifier_type": identifier_type,
            "identifier_value": identifier_value,
            "as_of": as_of_date,
        }
        exchange_clause = ""
        if exchange is not None:
            params["exchange"] = exchange
            exchange_clause = "AND l.exchange = %(exchange)s"

        query = f"""
            SELECT
                i.issuer_id,
                i.instrument_id,
                l.listing_id,
                li.identifier_type AS matched_scheme,
                li.identifier_value AS matched_value,
                li.valid_from,
                li.valid_to,
                l.exchange,
                l.currency,
                lt.ticker,
                l.listed_date,
                l.delisted_date,
                i.security_type,
                i.share_class,
                i.share_class_figi,
                ih.legal_name,
                ih.cik,
                ih.country
            FROM reference.listing_identifier li
            JOIN reference.listing l
              ON l.listing_id = li.listing_id
            JOIN reference.instrument i
              ON i.instrument_id = l.instrument_id
            LEFT JOIN reference.listing_ticker lt
              ON lt.listing_id = l.listing_id
             AND lt.exchange = l.exchange
             AND daterange(lt.valid_from, lt.valid_to, '[)') @> %(as_of)s::date
            LEFT JOIN reference.issuer_history ih
              ON ih.issuer_id = i.issuer_id
             AND daterange(ih.valid_from, ih.valid_to, '[)') @> %(as_of)s::date
            WHERE li.identifier_type = %(identifier_type)s
              AND li.identifier_value = %(identifier_value)s
              AND daterange(li.valid_from, li.valid_to, '[)') @> %(as_of)s::date
              AND (l.delisted_date IS NULL OR %(as_of)s::date < l.delisted_date)
              {exchange_clause}
        """
        return await self._fetch_dict_one(query, params)

    async def fetch_security_identifier(
        self,
        identifier_type: str,
        identifier_value: str,
        as_of_date: date,
        *,
        exchange: str | None = None,
        resolve_canonical_listing: bool = False,
        preferred_exchanges: list[str] | None = None,
    ) -> dict[str, Any] | None:
        """Resolve one instrument-level identifier (ISIN, CUSIP, FIGI_COMPOSITE)."""
        include_listing = exchange is not None or resolve_canonical_listing
        listing_join_sql = self._build_instrument_listing_join(
            as_of_expr="%(as_of)s::date",
            exchange_expr="%(exchange)s::text",
            require_exchange_match=exchange is not None,
            include_listing=include_listing,
        )
        select_listing_cols = self._select_listing_columns(include_listing)
        query = f"""
            SELECT
                i.issuer_id,
                i.instrument_id,
                {select_listing_cols}
                si.identifier_type AS matched_scheme,
                si.identifier_value AS matched_value,
                si.valid_from,
                si.valid_to,
                i.security_type,
                i.share_class,
                i.share_class_figi,
                ih.legal_name,
                ih.cik,
                ih.country
            FROM reference.security_identifier si
            JOIN reference.instrument i
              ON i.instrument_id = si.instrument_id
            {listing_join_sql}
            LEFT JOIN reference.issuer_history ih
              ON ih.issuer_id = i.issuer_id
             AND daterange(ih.valid_from, ih.valid_to, '[)') @> %(as_of)s::date
            WHERE si.identifier_type = %(identifier_type)s
              AND si.identifier_value = %(identifier_value)s
              AND daterange(si.valid_from, si.valid_to, '[)') @> %(as_of)s::date
        """
        return await self._fetch_dict_one(
            query,
            {
                "identifier_type": identifier_type,
                "identifier_value": identifier_value,
                "as_of": as_of_date,
                "exchange": exchange,
                "preferred_exchanges": preferred_exchanges,
            },
        )

    async def fetch_share_class_figi(
        self,
        figi: str,
        as_of_date: date,
        *,
        exchange: str | None = None,
        resolve_canonical_listing: bool = False,
        preferred_exchanges: list[str] | None = None,
    ) -> dict[str, Any] | None:
        """Resolve an instrument by Share Class FIGI with optional PIT listing projection."""
        include_listing = exchange is not None or resolve_canonical_listing
        listing_join_sql = self._build_instrument_listing_join(
            as_of_expr="%(as_of)s::date",
            exchange_expr="%(exchange)s::text",
            require_exchange_match=exchange is not None,
            include_listing=include_listing,
        )
        select_listing_cols = self._select_listing_columns(include_listing)
        query = f"""
            SELECT
                i.issuer_id,
                i.instrument_id,
                {select_listing_cols}
                'SHARE_CLASS_FIGI' AS matched_scheme,
                i.share_class_figi AS matched_value,
                NULL::date AS valid_from,
                NULL::date AS valid_to,
                i.security_type,
                i.share_class,
                i.share_class_figi,
                ih.legal_name,
                ih.cik,
                ih.country
            FROM reference.instrument i
            {listing_join_sql}
            LEFT JOIN reference.issuer_history ih
              ON ih.issuer_id = i.issuer_id
             AND daterange(ih.valid_from, ih.valid_to, '[)') @> %(as_of)s::date
            WHERE i.share_class_figi = %(share_class_figi)s
        """
        return await self._fetch_dict_one(
            query,
            {
                "share_class_figi": figi,
                "as_of": as_of_date,
                "exchange": exchange,
                "preferred_exchanges": preferred_exchanges,
            },
        )

    async def fetch_listing_identifiers_batch(
        self,
        batch: Sequence[tuple[int, str, str, str | None, date]],
    ) -> list[tuple[int, dict[str, Any]]]:
        """Resolve a batch of ``(idx, type, value, exchange, as_of_date)`` listing identifiers."""
        if not batch:
            return []
        query = """
            WITH input_keys AS (
                SELECT *
                FROM UNNEST(
                    %(indices)s::int[],
                    %(types)s::text[],
                    %(values)s::text[],
                    %(exchanges)s::text[],
                    %(as_of_dates)s::date[]
                ) AS q(idx, identifier_type, identifier_value, exchange, as_of_date)
            )
            SELECT
                q.idx,
                i.issuer_id,
                i.instrument_id,
                l.listing_id,
                li.identifier_type AS matched_scheme,
                li.identifier_value AS matched_value,
                li.valid_from,
                li.valid_to,
                l.exchange,
                l.currency,
                lt.ticker,
                l.listed_date,
                l.delisted_date,
                i.security_type,
                i.share_class,
                i.share_class_figi,
                ih.legal_name,
                ih.cik,
                ih.country
            FROM input_keys q
            JOIN reference.listing_identifier li
              ON li.identifier_type = q.identifier_type
             AND li.identifier_value = q.identifier_value
             AND daterange(li.valid_from, li.valid_to, '[)') @> q.as_of_date
            JOIN reference.listing l
              ON l.listing_id = li.listing_id
             AND (q.exchange IS NULL OR l.exchange = q.exchange)
             AND (l.delisted_date IS NULL OR q.as_of_date < l.delisted_date)
            JOIN reference.instrument i
              ON i.instrument_id = l.instrument_id
            LEFT JOIN reference.listing_ticker lt
              ON lt.listing_id = l.listing_id
             AND lt.exchange = l.exchange
             AND daterange(lt.valid_from, lt.valid_to, '[)') @> q.as_of_date
            LEFT JOIN reference.issuer_history ih
              ON ih.issuer_id = i.issuer_id
             AND daterange(ih.valid_from, ih.valid_to, '[)') @> q.as_of_date
            ORDER BY q.idx ASC
        """
        return await self._fetch_indexed_dicts(
            query,
            {
                "indices": [idx for idx, _, _, _, _ in batch],
                "types": [id_type for _, id_type, _, _, _ in batch],
                "values": [id_val for _, _, id_val, _, _ in batch],
                "exchanges": [ex for _, _, _, ex, _ in batch],
                "as_of_dates": [as_of for _, _, _, _, as_of in batch],
            },
        )

    async def fetch_security_identifiers_batch(
        self,
        batch: Sequence[tuple[int, str, str, str | None, date]],
        *,
        resolve_canonical_listing: bool = False,
        preferred_exchanges: list[str] | None = None,
    ) -> list[tuple[int, dict[str, Any]]]:
        """Resolve a batch of ``(idx, type, value, exchange, as_of_date)`` security identifiers."""
        if not batch:
            return []
        query = """
            WITH input_keys AS (
                SELECT *
                FROM UNNEST(
                    %(indices)s::int[],
                    %(types)s::text[],
                    %(values)s::text[],
                    %(exchanges)s::text[],
                    %(as_of_dates)s::date[]
                ) AS q(idx, identifier_type, identifier_value, exchange, as_of_date)
            )
            SELECT
                q.idx,
                i.issuer_id,
                i.instrument_id,
                l.listing_id,
                si.identifier_type AS matched_scheme,
                si.identifier_value AS matched_value,
                si.valid_from,
                si.valid_to,
                l.exchange,
                l.currency,
                l.ticker,
                l.listed_date,
                l.delisted_date,
                i.security_type,
                i.share_class,
                i.share_class_figi,
                ih.legal_name,
                ih.cik,
                ih.country
            FROM input_keys q
            JOIN reference.security_identifier si
              ON si.identifier_type = q.identifier_type
             AND si.identifier_value = q.identifier_value
             AND daterange(si.valid_from, si.valid_to, '[)') @> q.as_of_date
            JOIN reference.instrument i
              ON i.instrument_id = si.instrument_id
            LEFT JOIN LATERAL (
                SELECT
                    lst.listing_id,
                    lst.exchange,
                    lst.currency,
                    lt.ticker,
                    lst.listed_date,
                    lst.delisted_date
                FROM reference.listing lst
                LEFT JOIN reference.listing_ticker lt
                  ON lt.listing_id = lst.listing_id
                 AND lt.exchange = lst.exchange
                 AND daterange(lt.valid_from, lt.valid_to, '[)') @> q.as_of_date
                WHERE lst.instrument_id = i.instrument_id
                  AND (q.exchange IS NOT NULL OR %(resolve_canonical)s::boolean)
                  AND (q.exchange IS NULL OR lst.exchange = q.exchange)
                  AND (lst.listed_date IS NULL OR lst.listed_date <= q.as_of_date)
                  AND (lst.delisted_date IS NULL OR q.as_of_date < lst.delisted_date)
                ORDER BY
                    COALESCE(
                        array_position(%(preferred_exchanges)s::text[], lst.exchange),
                        2147483647
                    ) ASC,
                    lst.listed_date ASC NULLS LAST,
                    lst.exchange ASC,
                    lst.listing_id ASC
                LIMIT 1
            ) l ON TRUE
            LEFT JOIN reference.issuer_history ih
              ON ih.issuer_id = i.issuer_id
             AND daterange(ih.valid_from, ih.valid_to, '[)') @> q.as_of_date
            WHERE q.exchange IS NULL OR l.listing_id IS NOT NULL
            ORDER BY q.idx ASC
        """
        return await self._fetch_indexed_dicts(
            query,
            {
                "indices": [idx for idx, _, _, _, _ in batch],
                "types": [id_type for _, id_type, _, _, _ in batch],
                "values": [id_val for _, _, id_val, _, _ in batch],
                "exchanges": [ex for _, _, _, ex, _ in batch],
                "as_of_dates": [as_of for _, _, _, _, as_of in batch],
                "resolve_canonical": resolve_canonical_listing,
                "preferred_exchanges": preferred_exchanges,
            },
        )

    async def fetch_share_class_figis_batch(
        self,
        batch: Sequence[tuple[int, str, str | None, date]],
        *,
        resolve_canonical_listing: bool = False,
        preferred_exchanges: list[str] | None = None,
    ) -> list[tuple[int, dict[str, Any]]]:
        """Resolve a batch of ``(idx, figi, exchange, as_of_date)`` share-class FIGIs."""
        if not batch:
            return []
        query = """
            WITH input_keys AS (
                SELECT *
                FROM UNNEST(
                    %(indices)s::int[],
                    %(values)s::text[],
                    %(exchanges)s::text[],
                    %(as_of_dates)s::date[]
                ) AS q(idx, share_class_figi, exchange, as_of_date)
            )
            SELECT
                q.idx,
                i.issuer_id,
                i.instrument_id,
                l.listing_id,
                'SHARE_CLASS_FIGI' AS matched_scheme,
                i.share_class_figi AS matched_value,
                NULL::date AS valid_from,
                NULL::date AS valid_to,
                l.exchange,
                l.currency,
                l.ticker,
                l.listed_date,
                l.delisted_date,
                i.security_type,
                i.share_class,
                i.share_class_figi,
                ih.legal_name,
                ih.cik,
                ih.country
            FROM input_keys q
            JOIN reference.instrument i
              ON i.share_class_figi = q.share_class_figi
            LEFT JOIN LATERAL (
                SELECT
                    lst.listing_id,
                    lst.exchange,
                    lst.currency,
                    lt.ticker,
                    lst.listed_date,
                    lst.delisted_date
                FROM reference.listing lst
                LEFT JOIN reference.listing_ticker lt
                  ON lt.listing_id = lst.listing_id
                 AND lt.exchange = lst.exchange
                 AND daterange(lt.valid_from, lt.valid_to, '[)') @> q.as_of_date
                WHERE lst.instrument_id = i.instrument_id
                  AND (q.exchange IS NOT NULL OR %(resolve_canonical)s::boolean)
                  AND (q.exchange IS NULL OR lst.exchange = q.exchange)
                  AND (lst.listed_date IS NULL OR lst.listed_date <= q.as_of_date)
                  AND (lst.delisted_date IS NULL OR q.as_of_date < lst.delisted_date)
                ORDER BY
                    COALESCE(
                        array_position(%(preferred_exchanges)s::text[], lst.exchange),
                        2147483647
                    ) ASC,
                    lst.listed_date ASC NULLS LAST,
                    lst.exchange ASC,
                    lst.listing_id ASC
                LIMIT 1
            ) l ON TRUE
            LEFT JOIN reference.issuer_history ih
              ON ih.issuer_id = i.issuer_id
             AND daterange(ih.valid_from, ih.valid_to, '[)') @> q.as_of_date
            WHERE q.exchange IS NULL OR l.listing_id IS NOT NULL
            ORDER BY q.idx ASC
        """
        return await self._fetch_indexed_dicts(
            query,
            {
                "indices": [idx for idx, _, _, _ in batch],
                "values": [figi for _, figi, _, _ in batch],
                "exchanges": [ex for _, _, ex, _ in batch],
                "as_of_dates": [as_of for _, _, _, as_of in batch],
                "resolve_canonical": resolve_canonical_listing,
                "preferred_exchanges": preferred_exchanges,
            },
        )

    async def fetch_issuer_history_by_cik_variants(
        self,
        cik_variants: Sequence[str],
        as_of_date: date,
    ) -> list[IssuerHistorySnapshotRow]:
        """Fetch all issuer_history rows matching any normalized CIK variant on ``as_of_date``."""
        query = """
            SELECT
                ih.issuer_id,
                ih.legal_name,
                ih.cik,
                ih.country,
                ih.valid_from,
                ih.valid_to
            FROM reference.issuer_history ih
            WHERE ih.cik = ANY(%(cik_variants)s::text[])
              AND daterange(ih.valid_from, ih.valid_to, '[)') @> %(as_of)s::date
            ORDER BY ih.valid_from ASC, ih.issuer_history_id ASC
        """
        async with (
            translate_pg_errors(),
            self._conn.cursor(row_factory=pydantic_row(IssuerHistorySnapshotRow)) as cur,
        ):
            await cur.execute(
                query,
                {"cik_variants": list(cik_variants), "as_of": as_of_date},
            )
            return await cur.fetchall()

    # ------------------------------------------------------------------
    # Internal cursor and SQL helpers
    # ------------------------------------------------------------------

    async def _fetch_dict_one(
        self,
        query: str,
        params: dict[str, Any],
    ) -> dict[str, Any] | None:
        async with (
            translate_pg_errors(),
            self._conn.cursor(row_factory=dict_row) as cur,
        ):
            await cur.execute(query, params)
            return await cur.fetchone()

    async def _fetch_dict_all(
        self,
        query: str,
        params: dict[str, Any],
    ) -> list[dict[str, Any]]:
        async with (
            translate_pg_errors(),
            self._conn.cursor(row_factory=dict_row) as cur,
        ):
            await cur.execute(query, params)
            return await cur.fetchall()

    async def _fetch_indexed_dicts(
        self,
        query: str,
        params: dict[str, Any],
    ) -> list[tuple[int, dict[str, Any]]]:
        rows = await self._fetch_dict_all(query, params)
        indexed: list[tuple[int, dict[str, Any]]] = []
        for row in rows:
            idx = int(row.pop("idx"))
            indexed.append((idx, row))
        return indexed

    @staticmethod
    def _select_listing_columns(include_listing: bool) -> str:
        if include_listing:
            return """
                l.listing_id,
                l.exchange,
                l.currency,
                l.ticker,
                l.listed_date,
                l.delisted_date,
            """
        return """
                NULL::uuid AS listing_id,
                NULL::text AS exchange,
                NULL::text AS currency,
                NULL::text AS ticker,
                NULL::date AS listed_date,
                NULL::date AS delisted_date,
            """

    @staticmethod
    def _build_instrument_listing_join(
        *,
        as_of_expr: str,
        exchange_expr: str,
        require_exchange_match: bool,
        include_listing: bool,
    ) -> str:
        if not include_listing:
            return ""
        join_type = "JOIN LATERAL" if require_exchange_match else "LEFT JOIN LATERAL"
        return f"""
            {join_type} (
                SELECT
                    lst.listing_id,
                    lst.exchange,
                    lst.currency,
                    lt.ticker,
                    lst.listed_date,
                    lst.delisted_date
                FROM reference.listing lst
                LEFT JOIN reference.listing_ticker lt
                  ON lt.listing_id = lst.listing_id
                 AND lt.exchange = lst.exchange
                 AND daterange(lt.valid_from, lt.valid_to, '[)') @> {as_of_expr}
                WHERE lst.instrument_id = i.instrument_id
                  AND ({exchange_expr} IS NULL OR lst.exchange = {exchange_expr})
                  AND (lst.listed_date IS NULL OR lst.listed_date <= {as_of_expr})
                  AND (lst.delisted_date IS NULL OR {as_of_expr} < lst.delisted_date)
                ORDER BY
                    COALESCE(
                        array_position(%(preferred_exchanges)s::text[], lst.exchange),
                        2147483647
                    ) ASC,
                    lst.listed_date ASC NULLS LAST,
                    lst.exchange ASC,
                    lst.listing_id ASC
                LIMIT 1
            ) l ON TRUE
        """
