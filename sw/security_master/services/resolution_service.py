"""Point-in-Time (PIT) resolution service for tickers, security/listing identifiers, and CIKs."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Sequence
from datetime import date
from typing import Any
from uuid import UUID

from psycopg import AsyncConnection
from psycopg.rows import BaseRowFactory, RowMaker, dict_row

from sw.security_master.domain.enums import (
    ListingIdentifierType,
    ResolutionIdentifierType,
    SecurityIdentifierType,
)
from sw.security_master.domain.exceptions import AmbiguousResolutionError
from sw.security_master.domain.models.base import (
    DomainModel,
    normalize_code,
)
from sw.security_master.domain.models.issuer import cik_lookup_variants
from sw.security_master.persistence.errors import translate_pg_errors
from sw.security_master.persistence.repositories.instrument import InstrumentRepository
from sw.security_master.services._base import BaseReadService
from sw.security_master.services.models import (
    IdentifierLookupKey,
    ResolvedIssuer,
    ResolvedSecurity,
    TickerLookupKey,
)

_LISTING_IDENTIFIER_SCHEMES = frozenset(
    {
        ResolutionIdentifierType.SEDOL,
        ResolutionIdentifierType.RIC,
        ResolutionIdentifierType.BBG_TICKER,
        ResolutionIdentifierType.FIGI_EXCHANGE,
    }
)
_SECURITY_IDENTIFIER_SCHEMES = frozenset(
    {
        ResolutionIdentifierType.ISIN,
        ResolutionIdentifierType.CUSIP,
        ResolutionIdentifierType.FIGI_COMPOSITE,
    }
)


def _indexed_resolved_security_row() -> BaseRowFactory[tuple[int, ResolvedSecurity]]:
    """Row factory that extracts batch index ``idx`` and validates ResolvedSecurity once."""

    def factory(cursor: Any) -> RowMaker[tuple[int, ResolvedSecurity]]:
        make_dict = dict_row(cursor)

        def make_row(values: Sequence[Any]) -> tuple[int, ResolvedSecurity]:
            raw = make_dict(values)
            idx = int(raw.pop("idx"))
            return idx, ResolvedSecurity.model_validate(raw)

        return make_row

    return factory


class _IssuerHistoryRow(DomainModel):
    issuer_id: UUID
    legal_name: str
    cik: str
    country: str | None = None
    valid_from: date
    valid_to: date | None = None


def _normalize_identifier_type(
    identifier_type: ResolutionIdentifierType | SecurityIdentifierType | ListingIdentifierType | str,
) -> ResolutionIdentifierType:
    if isinstance(identifier_type, ResolutionIdentifierType):
        return identifier_type
    return ResolutionIdentifierType(normalize_code(str(identifier_type)))


def _normalize_preferred_exchanges(
    preferred_exchanges: Sequence[str] | None,
) -> list[str] | None:
    if preferred_exchanges is None:
        return None
    return [normalize_code(ex) for ex in preferred_exchanges]


class ResolutionService(BaseReadService):
    """Resolve external tickers and identifiers point-in-time to canonical Security Master IDs."""

    async def resolve_ticker_matches(
        self,
        ticker: str,
        as_of_date: date,
        *,
        exchange: str | None = None,
    ) -> list[ResolvedSecurity]:
        """Return all listings holding ``ticker`` on ``as_of_date`` (optionally scoped by venue)."""
        normalized_ticker = normalize_code(ticker)
        normalized_exchange = normalize_code(exchange) if exchange is not None else None
        params: dict[str, Any] = {
            "ticker": normalized_ticker,
            "as_of": as_of_date,
        }
        exchange_clause = ""
        if normalized_exchange is not None:
            params["exchange"] = normalized_exchange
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
        async with self._connection() as conn:
            return await self._fetch_all(conn, query, params, ResolvedSecurity)

    async def resolve_ticker(
        self,
        ticker: str,
        as_of_date: date,
        *,
        exchange: str | None = None,
    ) -> ResolvedSecurity | None:
        """Resolve ``(ticker, exchange, as_of_date)`` to a single canonical security or ``None``.

        Raises ``AmbiguousResolutionError`` if ``exchange`` is omitted and multiple venues
        held ``ticker`` on ``as_of_date``.
        """
        matches = await self.resolve_ticker_matches(ticker, as_of_date, exchange=exchange)
        if not matches:
            return None
        if len(matches) > 1:
            exchanges = ", ".join(str(m.exchange) for m in matches)
            raise AmbiguousResolutionError(
                f"Ticker '{normalize_code(ticker)}' on {as_of_date} matched multiple exchanges "
                f"({exchanges}); specify exchange to disambiguate",
                matches=matches,
            )
        return matches[0]

    async def resolve_tickers_batch(
        self,
        keys: Sequence[TickerLookupKey],
    ) -> list[ResolvedSecurity | None]:
        """Resolve a batch of ticker lookups in a single SQL query, preserving input order."""
        if not keys:
            return []

        indices = list(range(len(keys)))
        tickers = [str(k.ticker) for k in keys]
        exchanges = [str(k.exchange) if k.exchange is not None else None for k in keys]
        as_of_dates = [k.as_of_date for k in keys]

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
        async with self._connection() as conn:
            rows = await self._fetch_indexed_resolved(
                conn,
                query,
                {
                    "indices": indices,
                    "tickers": tickers,
                    "exchanges": exchanges,
                    "as_of_dates": as_of_dates,
                },
            )

        grouped: dict[int, list[ResolvedSecurity]] = defaultdict(list)
        for idx, resolved in rows:
            grouped[idx].append(resolved)

        results: list[ResolvedSecurity | None] = [None] * len(keys)
        for idx, matches in grouped.items():
            if len(matches) > 1:
                key = keys[idx]
                ex_list = ", ".join(str(m.exchange) for m in matches)
                raise AmbiguousResolutionError(
                    f"Batch item {idx}: ticker '{key.ticker}' on {key.as_of_date} matched "
                    f"multiple exchanges ({ex_list}); specify exchange to disambiguate",
                    matches=matches,
                    item_index=idx,
                )
            results[idx] = matches[0]
        return results

    async def resolve_identifier(
        self,
        identifier_type: (
            ResolutionIdentifierType | SecurityIdentifierType | ListingIdentifierType | str
        ),
        identifier_value: str,
        as_of_date: date,
        *,
        exchange: str | None = None,
        resolve_canonical_listing: bool = False,
        preferred_exchanges: Sequence[str] | None = None,
    ) -> ResolvedSecurity | None:
        """Resolve ``(identifier_type, value, as_of_date)`` across listing & instrument schemes."""
        scheme = _normalize_identifier_type(identifier_type)
        normalized_value = normalize_code(identifier_value)
        normalized_exchange = normalize_code(exchange) if exchange is not None else None
        pref_exchanges = _normalize_preferred_exchanges(preferred_exchanges)

        async with self._connection() as conn:
            if scheme in _LISTING_IDENTIFIER_SCHEMES:
                return await self._resolve_listing_identifier(
                    conn,
                    scheme,
                    normalized_value,
                    as_of_date,
                    exchange=normalized_exchange,
                )
            if scheme in _SECURITY_IDENTIFIER_SCHEMES:
                return await self._resolve_security_identifier(
                    conn,
                    scheme,
                    normalized_value,
                    as_of_date,
                    exchange=normalized_exchange,
                    resolve_canonical_listing=resolve_canonical_listing,
                    preferred_exchanges=pref_exchanges,
                )
            return await self._resolve_share_class_figi(
                conn,
                normalized_value,
                as_of_date,
                exchange=normalized_exchange,
                resolve_canonical_listing=resolve_canonical_listing,
                preferred_exchanges=pref_exchanges,
            )

    async def resolve_identifiers_batch(
        self,
        keys: Sequence[IdentifierLookupKey],
        *,
        resolve_canonical_listing: bool = False,
        preferred_exchanges: Sequence[str] | None = None,
    ) -> list[ResolvedSecurity | None]:
        """Resolve mixed identifier keys in batched SQL queries while preserving input order."""
        if not keys:
            return []

        pref_exchanges = _normalize_preferred_exchanges(preferred_exchanges)
        listing_batch: list[tuple[int, IdentifierLookupKey]] = []
        security_batch: list[tuple[int, IdentifierLookupKey]] = []
        figi_batch: list[tuple[int, IdentifierLookupKey]] = []

        for idx, key in enumerate(keys):
            if key.identifier_type in _LISTING_IDENTIFIER_SCHEMES:
                listing_batch.append((idx, key))
            elif key.identifier_type in _SECURITY_IDENTIFIER_SCHEMES:
                security_batch.append((idx, key))
            else:
                figi_batch.append((idx, key))

        results: list[ResolvedSecurity | None] = [None] * len(keys)
        async with self._connection(repeatable_read=True) as conn:
            if listing_batch:
                for idx, resolved in await self._resolve_listing_identifiers_batch(
                    conn, listing_batch
                ):
                    results[idx] = resolved
            if security_batch:
                for idx, resolved in await self._resolve_security_identifiers_batch(
                    conn,
                    security_batch,
                    resolve_canonical_listing=resolve_canonical_listing,
                    preferred_exchanges=pref_exchanges,
                ):
                    results[idx] = resolved
            if figi_batch:
                for idx, resolved in await self._resolve_share_class_figis_batch(
                    conn,
                    figi_batch,
                    resolve_canonical_listing=resolve_canonical_listing,
                    preferred_exchanges=pref_exchanges,
                ):
                    results[idx] = resolved
        return results

    async def resolve_issuer_by_cik(
        self,
        cik: str,
        as_of_date: date,
        *,
        include_instruments: bool = False,
    ) -> ResolvedIssuer | None:
        """Resolve an SEC CIK point-in-time to its canonical issuer (and optional instruments)."""
        variants = cik_lookup_variants(cik)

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
        async with self._connection(repeatable_read=include_instruments) as conn:
            rows = await self._fetch_all(
                conn,
                query,
                {"cik_variants": variants, "as_of": as_of_date},
                _IssuerHistoryRow,
            )
            if not rows:
                return None
            if len(rows) > 1:
                raise AmbiguousResolutionError(
                    f"CIK '{cik.strip()}' on {as_of_date} matched multiple issuers",
                    matches=rows,
                )
            row = rows[0]
            instruments = ()
            if include_instruments:
                instruments = tuple(
                    await InstrumentRepository(conn).list_by_issuer(row.issuer_id)
                )
            return ResolvedIssuer(
                issuer_id=row.issuer_id,
                legal_name=row.legal_name,
                cik=row.cik,
                country=row.country,
                valid_from=row.valid_from,
                valid_to=row.valid_to,
                instruments=instruments,
            )

    # ------------------------------------------------------------------
    # Internal single & batch SQL helpers
    # ------------------------------------------------------------------

    async def _resolve_listing_identifier(
        self,
        conn: AsyncConnection[Any],
        scheme: ResolutionIdentifierType,
        identifier_value: str,
        as_of_date: date,
        *,
        exchange: str | None,
    ) -> ResolvedSecurity | None:
        params: dict[str, Any] = {
            "identifier_type": str(scheme),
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
        return await self._fetch_one(conn, query, params, ResolvedSecurity)

    async def _resolve_security_identifier(
        self,
        conn: AsyncConnection[Any],
        scheme: ResolutionIdentifierType,
        identifier_value: str,
        as_of_date: date,
        *,
        exchange: str | None,
        resolve_canonical_listing: bool,
        preferred_exchanges: list[str] | None,
    ) -> ResolvedSecurity | None:
        listing_join_sql = self._build_instrument_listing_join(
            as_of_expr="%(as_of)s::date",
            exchange_expr="%(exchange)s::text",
            require_exchange_match=exchange is not None,
            include_listing=exchange is not None or resolve_canonical_listing,
        )
        select_listing_cols = (
            """
                l.listing_id,
                l.exchange,
                l.currency,
                l.ticker,
                l.listed_date,
                l.delisted_date,
            """
            if (exchange is not None or resolve_canonical_listing)
            else """
                NULL::uuid AS listing_id,
                NULL::text AS exchange,
                NULL::text AS currency,
                NULL::text AS ticker,
                NULL::date AS listed_date,
                NULL::date AS delisted_date,
            """
        )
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
        return await self._fetch_one(
            conn,
            query,
            {
                "identifier_type": str(scheme),
                "identifier_value": identifier_value,
                "as_of": as_of_date,
                "exchange": exchange,
                "preferred_exchanges": preferred_exchanges,
            },
            ResolvedSecurity,
        )

    async def _resolve_share_class_figi(
        self,
        conn: AsyncConnection[Any],
        figi: str,
        as_of_date: date,
        *,
        exchange: str | None,
        resolve_canonical_listing: bool,
        preferred_exchanges: list[str] | None,
    ) -> ResolvedSecurity | None:
        listing_join_sql = self._build_instrument_listing_join(
            as_of_expr="%(as_of)s::date",
            exchange_expr="%(exchange)s::text",
            require_exchange_match=exchange is not None,
            include_listing=exchange is not None or resolve_canonical_listing,
        )
        select_listing_cols = (
            """
                l.listing_id,
                l.exchange,
                l.currency,
                l.ticker,
                l.listed_date,
                l.delisted_date,
            """
            if (exchange is not None or resolve_canonical_listing)
            else """
                NULL::uuid AS listing_id,
                NULL::text AS exchange,
                NULL::text AS currency,
                NULL::text AS ticker,
                NULL::date AS listed_date,
                NULL::date AS delisted_date,
            """
        )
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
        return await self._fetch_one(
            conn,
            query,
            {
                "share_class_figi": figi,
                "as_of": as_of_date,
                "exchange": exchange,
                "preferred_exchanges": preferred_exchanges,
            },
            ResolvedSecurity,
        )

    async def _fetch_indexed_resolved(
        self,
        conn: AsyncConnection[Any],
        query: str,
        params: dict[str, Any],
    ) -> list[tuple[int, ResolvedSecurity]]:
        async with (
            translate_pg_errors(),
            conn.cursor(row_factory=_indexed_resolved_security_row()) as cur,
        ):
            await cur.execute(query, params)
            return await cur.fetchall()

    async def _resolve_listing_identifiers_batch(
        self,
        conn: AsyncConnection[Any],
        batch: list[tuple[int, IdentifierLookupKey]],
    ) -> list[tuple[int, ResolvedSecurity]]:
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
        return await self._fetch_indexed_resolved(
            conn,
            query,
            {
                "indices": [idx for idx, _ in batch],
                "types": [str(k.identifier_type) for _, k in batch],
                "values": [str(k.identifier_value) for _, k in batch],
                "exchanges": [
                    str(k.exchange) if k.exchange is not None else None for _, k in batch
                ],
                "as_of_dates": [k.as_of_date for _, k in batch],
            },
        )

    async def _resolve_security_identifiers_batch(
        self,
        conn: AsyncConnection[Any],
        batch: list[tuple[int, IdentifierLookupKey]],
        *,
        resolve_canonical_listing: bool,
        preferred_exchanges: list[str] | None,
    ) -> list[tuple[int, ResolvedSecurity]]:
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
        return await self._fetch_indexed_resolved(
            conn,
            query,
            {
                "indices": [idx for idx, _ in batch],
                "types": [str(k.identifier_type) for _, k in batch],
                "values": [str(k.identifier_value) for _, k in batch],
                "exchanges": [
                    str(k.exchange) if k.exchange is not None else None for _, k in batch
                ],
                "as_of_dates": [k.as_of_date for _, k in batch],
                "resolve_canonical": resolve_canonical_listing,
                "preferred_exchanges": preferred_exchanges,
            },
        )

    async def _resolve_share_class_figis_batch(
        self,
        conn: AsyncConnection[Any],
        batch: list[tuple[int, IdentifierLookupKey]],
        *,
        resolve_canonical_listing: bool,
        preferred_exchanges: list[str] | None,
    ) -> list[tuple[int, ResolvedSecurity]]:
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
        return await self._fetch_indexed_resolved(
            conn,
            query,
            {
                "indices": [idx for idx, _ in batch],
                "values": [str(k.identifier_value) for _, k in batch],
                "exchanges": [
                    str(k.exchange) if k.exchange is not None else None for _, k in batch
                ],
                "as_of_dates": [k.as_of_date for _, k in batch],
                "resolve_canonical": resolve_canonical_listing,
                "preferred_exchanges": preferred_exchanges,
            },
        )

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
