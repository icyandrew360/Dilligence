"""Point-in-Time (PIT) resolution application service (zero SQL / zero psycopg)."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Sequence
from datetime import date
from typing import Any, Self

from sw.core.database.postgres import PostgresClient
from sw.security_master.application.dto import (
    IdentifierLookupKey,
    ResolvedIssuer,
    ResolvedSecurity,
    TickerLookupKey,
)
from sw.security_master.domain.enums import (
    ListingIdentifierType,
    ResolutionIdentifierType,
    SecurityIdentifierType,
)
from sw.security_master.domain.exceptions import AmbiguousResolutionError
from sw.security_master.domain.models.base import normalize_code
from sw.security_master.domain.models.issuer import cik_lookup_variants
from sw.security_master.persistence.unit_of_work import (
    SecurityMasterUnitOfWork,
    open_read_uow,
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


class ResolutionService:
    """Resolve external tickers and identifiers point-in-time to canonical Security Master IDs."""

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
        async with self._read_uow() as uow:
            rows = await uow.resolution_queries.fetch_ticker_matches(
                normalized_ticker,
                as_of_date,
                exchange=normalized_exchange,
            )
        return [ResolvedSecurity.model_validate(row) for row in rows]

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

        query_keys = [
            (
                idx,
                str(k.ticker),
                str(k.exchange) if k.exchange is not None else None,
                k.as_of_date,
            )
            for idx, k in enumerate(keys)
        ]
        async with self._read_uow() as uow:
            rows = await uow.resolution_queries.fetch_tickers_batch(query_keys)

        grouped: dict[int, list[ResolvedSecurity]] = defaultdict(list)
        for idx, raw in rows:
            grouped[idx].append(ResolvedSecurity.model_validate(raw))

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

        async with self._read_uow() as uow:
            if scheme in _LISTING_IDENTIFIER_SCHEMES:
                raw = await uow.resolution_queries.fetch_listing_identifier(
                    str(scheme),
                    normalized_value,
                    as_of_date,
                    exchange=normalized_exchange,
                )
            elif scheme in _SECURITY_IDENTIFIER_SCHEMES:
                raw = await uow.resolution_queries.fetch_security_identifier(
                    str(scheme),
                    normalized_value,
                    as_of_date,
                    exchange=normalized_exchange,
                    resolve_canonical_listing=resolve_canonical_listing,
                    preferred_exchanges=pref_exchanges,
                )
            else:
                raw = await uow.resolution_queries.fetch_share_class_figi(
                    normalized_value,
                    as_of_date,
                    exchange=normalized_exchange,
                    resolve_canonical_listing=resolve_canonical_listing,
                    preferred_exchanges=pref_exchanges,
                )
        return ResolvedSecurity.model_validate(raw) if raw is not None else None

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
        listing_batch: list[tuple[int, str, str, str | None, date]] = []
        security_batch: list[tuple[int, str, str, str | None, date]] = []
        figi_batch: list[tuple[int, str, str | None, date]] = []

        for idx, key in enumerate(keys):
            ex = str(key.exchange) if key.exchange is not None else None
            if key.identifier_type in _LISTING_IDENTIFIER_SCHEMES:
                listing_batch.append(
                    (idx, str(key.identifier_type), str(key.identifier_value), ex, key.as_of_date)
                )
            elif key.identifier_type in _SECURITY_IDENTIFIER_SCHEMES:
                security_batch.append(
                    (idx, str(key.identifier_type), str(key.identifier_value), ex, key.as_of_date)
                )
            else:
                figi_batch.append((idx, str(key.identifier_value), ex, key.as_of_date))

        results: list[ResolvedSecurity | None] = [None] * len(keys)
        async with self._read_uow(repeatable_read=True) as uow:
            if listing_batch:
                for idx, raw in await uow.resolution_queries.fetch_listing_identifiers_batch(
                    listing_batch
                ):
                    results[idx] = ResolvedSecurity.model_validate(raw)
            if security_batch:
                for idx, raw in await uow.resolution_queries.fetch_security_identifiers_batch(
                    security_batch,
                    resolve_canonical_listing=resolve_canonical_listing,
                    preferred_exchanges=pref_exchanges,
                ):
                    results[idx] = ResolvedSecurity.model_validate(raw)
            if figi_batch:
                for idx, raw in await uow.resolution_queries.fetch_share_class_figis_batch(
                    figi_batch,
                    resolve_canonical_listing=resolve_canonical_listing,
                    preferred_exchanges=pref_exchanges,
                ):
                    results[idx] = ResolvedSecurity.model_validate(raw)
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

        async with self._read_uow(repeatable_read=True) as uow:
            rows = await uow.resolution_queries.fetch_issuer_history_by_cik_variants(
                variants,
                as_of_date,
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
                instruments = tuple(await uow.instruments.list_by_issuer(row.issuer_id))
            return ResolvedIssuer(
                issuer_id=row.issuer_id,
                legal_name=row.legal_name,
                cik=row.cik,
                country=row.country,
                valid_from=row.valid_from,
                valid_to=row.valid_to,
                instruments=instruments,
            )
