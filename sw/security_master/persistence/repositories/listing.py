"""Async repository for reference.listing and reference.listing_ticker."""

from __future__ import annotations

from datetime import date
from typing import Any
from uuid import UUID

from sw.security_master.domain.enums import DelistingReason, ListingStatus
from sw.security_master.domain.exceptions import (
    EntityNotFoundError,
    TemporalValidationError,
)
from sw.security_master.domain.models.base import TemporalTransitionResult, normalize_code
from sw.security_master.domain.models.listing import (
    Listing,
    ListingCreate,
    ListingTicker,
    ListingTickerCreate,
    ListingTickerTransition,
    ListingUpdate,
)
from sw.security_master.persistence.errors import translate_pg_errors
from sw.security_master.persistence.repositories.base import BaseRepository, pydantic_row

_LISTING_COLUMNS = (
    "listing_id, instrument_id, exchange, currency, is_primary, status, "
    "listed_date, delisted_date, delisting_reason, created_at, updated_at"
)
_LISTING_UPDATE_COLUMNS = frozenset(
    {"currency", "is_primary", "status", "listed_date", "delisted_date", "delisting_reason"}
)

_LISTING_TICKER_COLUMNS = (
    "listing_ticker_id, listing_id, exchange, ticker, "
    "valid_from, valid_to, created_at, updated_at"
)


class ListingRepository(BaseRepository):
    """Data access layer for exchange listings and temporal ticker histories."""

    async def create_listing(
        self,
        data: ListingCreate,
        *,
        replace_primary: bool = False,
    ) -> Listing:
        query = f"""
            INSERT INTO reference.listing (
                instrument_id, exchange, currency, is_primary, status,
                listed_date, delisted_date, delisting_reason
            )
            VALUES (
                %(instrument_id)s, %(exchange)s, %(currency)s, %(is_primary)s, %(status)s,
                %(listed_date)s, %(delisted_date)s, %(delisting_reason)s
            )
            RETURNING {_LISTING_COLUMNS}
        """
        params = {
            "instrument_id": data.instrument_id,
            "exchange": data.exchange,
            "currency": data.currency,
            "is_primary": data.is_primary,
            "status": data.status,
            "listed_date": data.listed_date,
            "delisted_date": data.delisted_date,
            "delisting_reason": data.delisting_reason,
        }

        if replace_primary and data.is_primary:
            async with self._conn.transaction():
                async with translate_pg_errors(), self._conn.cursor() as cur:
                    await cur.execute(
                        """
                            SELECT instrument_id
                            FROM reference.instrument
                            WHERE instrument_id = %s
                            FOR UPDATE
                            """,
                        (data.instrument_id,),
                    )
                    if await cur.fetchone() is not None:
                        await cur.execute(
                            """
                                UPDATE reference.listing
                                SET is_primary = FALSE
                                WHERE instrument_id = %s AND is_primary = TRUE
                                """,
                            (data.instrument_id,),
                        )
                row = await self._fetch_one(query, params, Listing)
                assert row is not None
                return row

        row = await self._fetch_one(query, params, Listing)
        assert row is not None
        return row

    async def create_listing_with_ticker(
        self,
        listing: ListingCreate,
        ticker: str,
        *,
        valid_from: date | None = None,
        valid_to: date | None = None,
        replace_primary: bool = False,
    ) -> tuple[Listing, ListingTicker]:
        """Atomically create a listing together with its initial ticker interval."""
        effective_valid_from = valid_from or listing.listed_date
        if effective_valid_from is None:
            raise ValueError("valid_from must be provided when listing.listed_date is None")

        async with self._conn.transaction():
            created_listing = await self.create_listing(listing, replace_primary=replace_primary)
            ticker_payload = ListingTickerCreate(
                listing_id=created_listing.listing_id,
                ticker=ticker,
                valid_from=effective_valid_from,
                valid_to=valid_to,
            )
            created_ticker = await self.add_listing_ticker(ticker_payload)
            return created_listing, created_ticker

    async def get_listing(self, listing_id: UUID) -> Listing | None:
        query = f"""
            SELECT {_LISTING_COLUMNS}
            FROM reference.listing
            WHERE listing_id = %(listing_id)s
        """
        return await self._fetch_one(query, {"listing_id": listing_id}, Listing)

    async def list_by_instrument(self, instrument_id: UUID) -> list[Listing]:
        query = f"""
            SELECT {_LISTING_COLUMNS}
            FROM reference.listing
            WHERE instrument_id = %(instrument_id)s
            ORDER BY is_primary DESC, exchange ASC, listing_id ASC
        """
        return await self._fetch_all(query, {"instrument_id": instrument_id}, Listing)

    async def list_active_by_instrument(self, instrument_id: UUID) -> list[Listing]:
        query = f"""
            SELECT {_LISTING_COLUMNS}
            FROM reference.listing
            WHERE instrument_id = %(instrument_id)s
              AND status = 'active'
              AND delisted_date IS NULL
            ORDER BY is_primary DESC, listed_date ASC NULLS LAST, exchange ASC, listing_id ASC
        """
        return await self._fetch_all(query, {"instrument_id": instrument_id}, Listing)

    async def update_listing(self, listing_id: UUID, data: ListingUpdate) -> Listing:
        return await self._patch_by_pk(
            table="listing",
            pk_column="listing_id",
            pk_value=listing_id,
            columns_sql=_LISTING_COLUMNS,
            payload=data,
            allowed_columns=_LISTING_UPDATE_COLUMNS,
            model_cls=Listing,
            entity_label="Listing",
        )

    async def set_primary_listing(self, instrument_id: UUID, listing_id: UUID) -> Listing:
        """Atomically demote any existing primary listing for instrument_id and promote target."""
        async with self._conn.transaction(), translate_pg_errors():
            async with self._conn.cursor() as cur:
                await cur.execute(
                    """
                        SELECT instrument_id
                        FROM reference.instrument
                        WHERE instrument_id = %s
                        FOR UPDATE
                        """,
                    (instrument_id,),
                )
                if await cur.fetchone() is None:
                    raise EntityNotFoundError(f"Instrument {instrument_id} not found")

                await cur.execute(
                    """
                        SELECT listing_id
                        FROM reference.listing
                        WHERE listing_id = %s AND instrument_id = %s
                        FOR UPDATE
                        """,
                    (listing_id, instrument_id),
                )
                if await cur.fetchone() is None:
                    raise EntityNotFoundError(
                        f"Listing {listing_id} not found for instrument {instrument_id}"
                    )

                await cur.execute(
                    """
                        UPDATE reference.listing
                        SET is_primary = FALSE
                        WHERE instrument_id = %s
                          AND is_primary = TRUE
                          AND listing_id <> %s
                        """,
                    (instrument_id, listing_id),
                )

            async with self._conn.cursor(row_factory=pydantic_row(Listing)) as cur:
                await cur.execute(
                    f"""
                        UPDATE reference.listing
                        SET is_primary = TRUE
                        WHERE listing_id = %s
                        RETURNING {_LISTING_COLUMNS}
                        """,
                    (listing_id,),
                )
                promoted = await cur.fetchone()
                assert promoted is not None
                return promoted

    async def delist_listing(
        self,
        listing_id: UUID,
        delisted_date: date,
        reason: DelistingReason | None = None,
        *,
        close_active_tickers: bool = True,
        close_active_identifiers: bool = True,
    ) -> Listing:
        """Atomically delist a listing, unset is_primary, and close open temporal children."""
        async with self._conn.transaction(), translate_pg_errors():
            async with self._conn.cursor() as cur:
                await cur.execute(
                    "SELECT listing_id FROM reference.listing WHERE listing_id = %s FOR UPDATE",
                    (listing_id,),
                )
                if await cur.fetchone() is None:
                    raise EntityNotFoundError(f"Listing {listing_id} not found")

                if close_active_tickers:
                    await cur.execute(
                        """
                            SELECT listing_ticker_id, valid_from
                            FROM reference.listing_ticker
                            WHERE listing_id = %s AND valid_to IS NULL
                            FOR UPDATE
                            """,
                        (listing_id,),
                    )
                    active_tickers = await cur.fetchall()
                    for ticker_id, valid_from in active_tickers:
                        if delisted_date <= valid_from:
                            raise TemporalValidationError(
                                f"delisted_date ({delisted_date}) must be strictly after "
                                f"active ticker valid_from ({valid_from})"
                            )
                        await cur.execute(
                            """
                                UPDATE reference.listing_ticker
                                SET valid_to = %s
                                WHERE listing_ticker_id = %s
                                """,
                            (delisted_date, ticker_id),
                        )

                if close_active_identifiers:
                    await cur.execute(
                        """
                            SELECT listing_identifier_id, valid_from
                            FROM reference.listing_identifier
                            WHERE listing_id = %s AND valid_to IS NULL
                            FOR UPDATE
                            """,
                        (listing_id,),
                    )
                    active_identifiers = await cur.fetchall()
                    for ident_id, valid_from in active_identifiers:
                        if delisted_date <= valid_from:
                            raise TemporalValidationError(
                                f"delisted_date ({delisted_date}) must be strictly after "
                                f"active listing_identifier valid_from ({valid_from})"
                            )
                        await cur.execute(
                            """
                                UPDATE reference.listing_identifier
                                SET valid_to = %s
                                WHERE listing_identifier_id = %s
                                """,
                            (delisted_date, ident_id),
                        )

            async with self._conn.cursor(row_factory=pydantic_row(Listing)) as cur:
                await cur.execute(
                    f"""
                        UPDATE reference.listing
                        SET status = %s,
                            delisted_date = %s,
                            delisting_reason = %s,
                            is_primary = FALSE
                        WHERE listing_id = %s
                        RETURNING {_LISTING_COLUMNS}
                        """,
                    (ListingStatus.DELISTED, delisted_date, reason, listing_id),
                )
                updated = await cur.fetchone()
                assert updated is not None
                return updated

    async def add_listing_ticker(self, data: ListingTickerCreate) -> ListingTicker:
        """Insert a ticker interval, resolving exchange from reference.listing for FK safety."""
        async with self._conn.transaction(), translate_pg_errors():
            async with self._conn.cursor() as cur:
                await cur.execute(
                    "SELECT exchange FROM reference.listing WHERE listing_id = %s FOR SHARE",
                    (data.listing_id,),
                )
                listing_row = await cur.fetchone()
                if listing_row is None:
                    raise EntityNotFoundError(f"Listing {data.listing_id} not found")
                exchange = listing_row[0]

            async with self._conn.cursor(row_factory=pydantic_row(ListingTicker)) as cur:
                await cur.execute(
                    f"""
                        INSERT INTO reference.listing_ticker (
                            listing_id, exchange, ticker, valid_from, valid_to
                        )
                        VALUES (%s, %s, %s, %s, %s)
                        RETURNING {_LISTING_TICKER_COLUMNS}
                        """,
                    (
                        data.listing_id,
                        exchange,
                        data.ticker,
                        data.valid_from,
                        data.valid_to,
                    ),
                )
                created = await cur.fetchone()
                assert created is not None
                return created

    async def transition_listing_ticker(
        self,
        listing_id: UUID,
        data: ListingTickerTransition,
        *,
        require_active: bool = False,
    ) -> TemporalTransitionResult[ListingTicker]:
        """Atomically close the active ticker (valid_to=effective_date) and open the new ticker.

        Returns the existing active row with changed=False if the requested ticker is already
        active with an open-ended validity interval.
        """
        async with self._conn.transaction(), translate_pg_errors():
            async with self._conn.cursor() as cur:
                await cur.execute(
                    "SELECT exchange FROM reference.listing WHERE listing_id = %s FOR UPDATE",
                    (listing_id,),
                )
                listing_row = await cur.fetchone()
                if listing_row is None:
                    raise EntityNotFoundError(f"Listing {listing_id} not found")
                exchange = listing_row[0]

            async with self._conn.cursor(row_factory=pydantic_row(ListingTicker)) as cur:
                await cur.execute(
                    f"""
                        SELECT {_LISTING_TICKER_COLUMNS}
                        FROM reference.listing_ticker
                        WHERE listing_id = %s AND valid_to IS NULL
                        FOR UPDATE
                        """,
                    (listing_id,),
                )
                active = await cur.fetchone()

                if active is not None:
                    if active.ticker == data.ticker and data.valid_to is None:
                        return TemporalTransitionResult(
                            closed=None,
                            opened=active,
                            changed=False,
                        )
                    if data.effective_date <= active.valid_from:
                        raise TemporalValidationError(
                            f"effective_date ({data.effective_date}) must be strictly after "
                            f"active ticker valid_from ({active.valid_from})"
                        )
                    await cur.execute(
                        f"""
                            UPDATE reference.listing_ticker
                            SET valid_to = %s
                            WHERE listing_ticker_id = %s
                            RETURNING {_LISTING_TICKER_COLUMNS}
                            """,
                        (data.effective_date, active.listing_ticker_id),
                    )
                    closed = await cur.fetchone()
                else:
                    if require_active:
                        raise TemporalValidationError(
                            f"No active listing_ticker found for listing {listing_id}"
                        )
                    closed = None

                await cur.execute(
                    f"""
                        INSERT INTO reference.listing_ticker (
                            listing_id, exchange, ticker, valid_from, valid_to
                        )
                        VALUES (%s, %s, %s, %s, %s)
                        RETURNING {_LISTING_TICKER_COLUMNS}
                        """,
                    (
                        listing_id,
                        exchange,
                        data.ticker,
                        data.effective_date,
                        data.valid_to,
                    ),
                )
                opened = await cur.fetchone()
                assert opened is not None
                return TemporalTransitionResult(closed=closed, opened=opened, changed=True)

    async def close_active_listing_ticker(
        self,
        listing_id: UUID,
        valid_to: date,
    ) -> ListingTicker:
        """Close the currently active ticker for listing_id by setting its valid_to."""
        async with self._conn.transaction(), translate_pg_errors():
            async with self._conn.cursor() as cur:
                await cur.execute(
                    "SELECT listing_id FROM reference.listing WHERE listing_id = %s FOR UPDATE",
                    (listing_id,),
                )
                if await cur.fetchone() is None:
                    raise EntityNotFoundError(f"Listing {listing_id} not found")

            async with self._conn.cursor(row_factory=pydantic_row(ListingTicker)) as cur:
                await cur.execute(
                    f"""
                        SELECT {_LISTING_TICKER_COLUMNS}
                        FROM reference.listing_ticker
                        WHERE listing_id = %s AND valid_to IS NULL
                        FOR UPDATE
                        """,
                    (listing_id,),
                )
                active = await cur.fetchone()
                if active is None:
                    raise TemporalValidationError(
                        f"No active listing_ticker found for listing {listing_id}"
                    )
                if valid_to <= active.valid_from:
                    raise TemporalValidationError(
                        f"valid_to ({valid_to}) must be strictly after "
                        f"active ticker valid_from ({active.valid_from})"
                    )
                await cur.execute(
                    f"""
                        UPDATE reference.listing_ticker
                        SET valid_to = %s
                        WHERE listing_ticker_id = %s
                        RETURNING {_LISTING_TICKER_COLUMNS}
                        """,
                    (valid_to, active.listing_ticker_id),
                )
                closed = await cur.fetchone()
                assert closed is not None
                return closed

    async def close_listing_ticker_by_id(
        self,
        listing_ticker_id: UUID,
        valid_to: date,
    ) -> ListingTicker:
        """Close or truncate a specific listing_ticker row by primary key to valid_to."""
        async with (
            self._conn.transaction(),
            translate_pg_errors(),
            self._conn.cursor(row_factory=pydantic_row(ListingTicker)) as cur,
        ):
                await cur.execute(
                    f"""
                        SELECT {_LISTING_TICKER_COLUMNS}
                        FROM reference.listing_ticker
                        WHERE listing_ticker_id = %s
                        FOR UPDATE
                        """,
                    (listing_ticker_id,),
                )
                row = await cur.fetchone()
                if row is None:
                    raise EntityNotFoundError(f"ListingTicker {listing_ticker_id} not found")
                if valid_to <= row.valid_from:
                    raise TemporalValidationError(
                        f"valid_to ({valid_to}) must be strictly after "
                        f"ticker valid_from ({row.valid_from})",
                        error_code="OUT_OF_ORDER_EFFECTIVE_DATE",
                    )
                if row.valid_to is not None and valid_to > row.valid_to:
                    raise TemporalValidationError(
                        f"valid_to ({valid_to}) cannot exceed existing valid_to ({row.valid_to})"
                    )
                await cur.execute(
                    f"""
                        UPDATE reference.listing_ticker
                        SET valid_to = %s
                        WHERE listing_ticker_id = %s
                        RETURNING {_LISTING_TICKER_COLUMNS}
                        """,
                    (valid_to, listing_ticker_id),
                )
                closed = await cur.fetchone()
                assert closed is not None
                return closed

    async def splice_listing_ticker(
        self,
        listing_id: UUID,
        data: ListingTickerTransition,
    ) -> TemporalTransitionResult[ListingTicker]:
        """Atomically split the listing_ticker interval containing effective_date."""
        async with self._conn.transaction(), translate_pg_errors():
            async with self._conn.cursor() as cur:
                await cur.execute(
                    "SELECT exchange FROM reference.listing WHERE listing_id = %s FOR UPDATE",
                    (listing_id,),
                )
                listing_row = await cur.fetchone()
                if listing_row is None:
                    raise EntityNotFoundError(f"Listing {listing_id} not found")
                exchange = listing_row[0]

            async with self._conn.cursor(row_factory=pydantic_row(ListingTicker)) as cur:
                await cur.execute(
                    f"""
                        SELECT {_LISTING_TICKER_COLUMNS}
                        FROM reference.listing_ticker
                        WHERE listing_id = %s
                          AND daterange(valid_from, valid_to, '[)') @> %s::date
                        FOR UPDATE
                        """,
                    (listing_id, data.effective_date),
                )
                containing = await cur.fetchone()
                if containing is None:
                    raise TemporalValidationError(
                        f"No listing_ticker interval contains effective_date "
                        f"({data.effective_date}) for listing {listing_id}"
                    )

                if containing.ticker == data.ticker:
                    return TemporalTransitionResult(closed=None, opened=containing, changed=False)

                return await self._splice_interval_row(
                    cur,
                    table="listing_ticker",
                    pk_column="listing_ticker_id",
                    pk_value=containing.listing_ticker_id,
                    columns_sql=_LISTING_TICKER_COLUMNS,
                    insert_columns=(
                        "listing_id",
                        "exchange",
                        "ticker",
                        "valid_from",
                        "valid_to",
                    ),
                    effective_date=data.effective_date,
                    requested_valid_to=data.valid_to,
                    original_valid_from=containing.valid_from,
                    original_valid_to=containing.valid_to,
                    new_row_values=lambda vf, vt: (
                        listing_id,
                        exchange,
                        data.ticker,
                        vf,
                        vt,
                    ),
                    tail_row_values=lambda vf, vt: (
                        listing_id,
                        exchange,
                        containing.ticker,
                        vf,
                        vt,
                    ),
                )

    async def get_active_ticker(self, listing_id: UUID) -> ListingTicker | None:
        query = f"""
            SELECT {_LISTING_TICKER_COLUMNS}
            FROM reference.listing_ticker
            WHERE listing_id = %(listing_id)s AND valid_to IS NULL
        """
        return await self._fetch_one(query, {"listing_id": listing_id}, ListingTicker)

    async def list_tickers(
        self,
        listing_id: UUID,
        *,
        as_of: date | None = None,
    ) -> list[ListingTicker]:
        params: dict[str, Any] = {"listing_id": listing_id}
        if as_of is not None:
            params["as_of"] = as_of
            query = f"""
                SELECT {_LISTING_TICKER_COLUMNS}
                FROM reference.listing_ticker
                WHERE listing_id = %(listing_id)s
                  AND valid_from <= %(as_of)s
                  AND (valid_to IS NULL OR %(as_of)s < valid_to)
                ORDER BY valid_from ASC, listing_ticker_id ASC
            """
        else:
            query = f"""
                SELECT {_LISTING_TICKER_COLUMNS}
                FROM reference.listing_ticker
                WHERE listing_id = %(listing_id)s
                ORDER BY valid_from ASC, listing_ticker_id ASC
            """
        return await self._fetch_all(query, params, ListingTicker)

    async def resolve_by_ticker(
        self,
        ticker: str,
        *,
        exchange: str | None = None,
        as_of: date | None = None,
    ) -> list[ListingTicker]:
        """Resolve ticker symbol(s) point-in-time or across all historical intervals."""
        params: dict[str, Any] = {"ticker": normalize_code(ticker)}
        clauses = ["ticker = %(ticker)s"]
        if exchange is not None:
            params["exchange"] = normalize_code(exchange)
            clauses.append("exchange = %(exchange)s")
        if as_of is not None:
            params["as_of"] = as_of
            clauses.append("valid_from <= %(as_of)s AND (valid_to IS NULL OR %(as_of)s < valid_to)")
        where_sql = " AND ".join(clauses)
        query = f"""
            SELECT {_LISTING_TICKER_COLUMNS}
            FROM reference.listing_ticker
            WHERE {where_sql}
            ORDER BY valid_from ASC, exchange ASC, listing_ticker_id ASC
        """
        return await self._fetch_all(query, params, ListingTicker)

    async def find_active_by_issuer_exchange_ticker(
        self,
        issuer_id: UUID,
        exchange: str,
        ticker: str,
    ) -> Listing | None:
        """Return the listing owned by issuer_id holding an active (exchange, ticker) mapping."""
        prefixed_cols = ", ".join(f"l.{col.strip()}" for col in _LISTING_COLUMNS.split(","))
        query = f"""
            SELECT {prefixed_cols}
            FROM reference.listing l
            JOIN reference.instrument i
              ON i.instrument_id = l.instrument_id
            JOIN reference.listing_ticker lt
              ON lt.listing_id = l.listing_id
             AND lt.exchange = l.exchange
             AND lt.valid_to IS NULL
            WHERE i.issuer_id = %(issuer_id)s
              AND l.exchange = %(exchange)s
              AND lt.ticker = %(ticker)s
            ORDER BY l.created_at ASC, l.listing_id ASC
            LIMIT 1
        """
        return await self._fetch_one(
            query,
            {
                "issuer_id": issuer_id,
                "exchange": normalize_code(exchange),
                "ticker": normalize_code(ticker),
            },
            Listing,
        )
