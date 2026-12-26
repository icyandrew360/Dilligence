"""Async repository for reference.listing_identifier (SEDOL, RIC, BBG_TICKER, FIGI_EXCHANGE)."""

from __future__ import annotations

from datetime import date
from typing import Any
from uuid import UUID

from sw.core.database.rows import pydantic_row
from sw.security_master.domain.enums import ListingIdentifierType
from sw.security_master.domain.exceptions import (
    EntityNotFoundError,
    TemporalValidationError,
)
from sw.security_master.domain.models.base import TemporalTransitionResult, normalize_code
from sw.security_master.domain.models.identifier import (
    ListingIdentifier,
    ListingIdentifierCreate,
    ListingIdentifierTransition,
)
from sw.security_master.persistence.errors import translate_pg_errors
from sw.security_master.persistence.repositories.base import BaseRepository

_LISTING_IDENT_COLUMNS = (
    "listing_identifier_id, listing_id, identifier_type, identifier_value, "
    "valid_from, valid_to, created_at, updated_at"
)


class ListingIdentifierRepository(BaseRepository):
    """Data access layer for listing-level temporal identifiers."""

    async def add_listing_identifier(
        self,
        data: ListingIdentifierCreate,
    ) -> ListingIdentifier:
        query = f"""
            INSERT INTO reference.listing_identifier (
                listing_id, identifier_type, identifier_value, valid_from, valid_to
            )
            VALUES (
                %(listing_id)s, %(identifier_type)s, %(identifier_value)s,
                %(valid_from)s, %(valid_to)s
            )
            RETURNING {_LISTING_IDENT_COLUMNS}
        """
        row = await self._fetch_one(
            query,
            {
                "listing_id": data.listing_id,
                "identifier_type": data.identifier_type,
                "identifier_value": data.identifier_value,
                "valid_from": data.valid_from,
                "valid_to": data.valid_to,
            },
            ListingIdentifier,
        )
        assert row is not None
        return row

    async def transition_listing_identifier(
        self,
        listing_id: UUID,
        data: ListingIdentifierTransition,
        *,
        require_active: bool = False,
    ) -> TemporalTransitionResult[ListingIdentifier]:
        """Atomically close an active listing identifier and open its replacement.

        Returns the existing active row with changed=False if the value is already active.
        """
        async with self._conn.transaction(), translate_pg_errors():
            async with self._conn.cursor() as cur:
                await cur.execute(
                    "SELECT listing_id FROM reference.listing WHERE listing_id = %s FOR UPDATE",
                    (listing_id,),
                )
                if await cur.fetchone() is None:
                    raise EntityNotFoundError(f"Listing {listing_id} not found")

            async with self._conn.cursor(
                row_factory=pydantic_row(ListingIdentifier)
            ) as cur:
                await cur.execute(
                    f"""
                        SELECT {_LISTING_IDENT_COLUMNS}
                        FROM reference.listing_identifier
                        WHERE listing_id = %s
                          AND identifier_type = %s
                          AND valid_to IS NULL
                        FOR UPDATE
                        """,
                    (listing_id, data.identifier_type),
                )
                active = await cur.fetchone()

                if active is not None:
                    if (
                        active.identifier_value == data.identifier_value
                        and data.valid_to is None
                    ):
                        return TemporalTransitionResult(
                            closed=None,
                            opened=active,
                            changed=False,
                        )
                    if data.effective_date <= active.valid_from:
                        raise TemporalValidationError(
                            f"effective_date ({data.effective_date}) must be strictly after "
                            f"active identifier valid_from ({active.valid_from})"
                        )
                    await cur.execute(
                        f"""
                            UPDATE reference.listing_identifier
                            SET valid_to = %s
                            WHERE listing_identifier_id = %s
                            RETURNING {_LISTING_IDENT_COLUMNS}
                            """,
                        (data.effective_date, active.listing_identifier_id),
                    )
                    closed = await cur.fetchone()
                else:
                    if require_active:
                        raise TemporalValidationError(
                            f"No active {data.identifier_type} identifier found "
                            f"for listing {listing_id}"
                        )
                    closed = None

                await cur.execute(
                    f"""
                        INSERT INTO reference.listing_identifier (
                            listing_id, identifier_type, identifier_value, valid_from, valid_to
                        )
                        VALUES (%s, %s, %s, %s, %s)
                        RETURNING {_LISTING_IDENT_COLUMNS}
                        """,
                    (
                        listing_id,
                        data.identifier_type,
                        data.identifier_value,
                        data.effective_date,
                        data.valid_to,
                    ),
                )
                opened = await cur.fetchone()
                assert opened is not None
                return TemporalTransitionResult(closed=closed, opened=opened, changed=True)

    async def close_listing_identifier(
        self,
        listing_identifier_id: UUID,
        valid_to: date,
    ) -> ListingIdentifier:
        """Close a specific active listing_identifier row by primary key."""
        async with self._conn.transaction(), translate_pg_errors(), self._conn.cursor(
            row_factory=pydantic_row(ListingIdentifier)
        ) as cur:
            await cur.execute(
                f"""
                        SELECT {_LISTING_IDENT_COLUMNS}
                        FROM reference.listing_identifier
                        WHERE listing_identifier_id = %s
                        FOR UPDATE
                        """,
                (listing_identifier_id,),
            )
            row = await cur.fetchone()
            if row is None:
                raise EntityNotFoundError(
                    f"ListingIdentifier {listing_identifier_id} not found"
                )
            if row.valid_to is not None:
                raise TemporalValidationError(
                    f"ListingIdentifier {listing_identifier_id} is already closed "
                    f"(valid_to={row.valid_to})"
                )
            if valid_to <= row.valid_from:
                raise TemporalValidationError(
                    f"valid_to ({valid_to}) must be strictly after "
                    f"valid_from ({row.valid_from})"
                )
            await cur.execute(
                f"""
                        UPDATE reference.listing_identifier
                        SET valid_to = %s
                        WHERE listing_identifier_id = %s
                        RETURNING {_LISTING_IDENT_COLUMNS}
                        """,
                (valid_to, listing_identifier_id),
            )
            closed = await cur.fetchone()
            assert closed is not None
            return closed

    async def close_active_listing_identifier(
        self,
        listing_id: UUID,
        identifier_type: ListingIdentifierType,
        valid_to: date,
    ) -> ListingIdentifier:
        """Close the active listing_identifier matching (listing_id, identifier_type)."""
        async with self._conn.transaction(), translate_pg_errors():
            async with self._conn.cursor() as cur:
                await cur.execute(
                    "SELECT listing_id FROM reference.listing WHERE listing_id = %s FOR UPDATE",
                    (listing_id,),
                )
                if await cur.fetchone() is None:
                    raise EntityNotFoundError(f"Listing {listing_id} not found")

            async with self._conn.cursor(
                row_factory=pydantic_row(ListingIdentifier)
            ) as cur:
                await cur.execute(
                    f"""
                        SELECT {_LISTING_IDENT_COLUMNS}
                        FROM reference.listing_identifier
                        WHERE listing_id = %s
                          AND identifier_type = %s
                          AND valid_to IS NULL
                        FOR UPDATE
                        """,
                    (listing_id, identifier_type),
                )
                active = await cur.fetchone()
                if active is None:
                    raise TemporalValidationError(
                        f"No active {identifier_type} identifier found "
                        f"for listing {listing_id}"
                    )
                if valid_to <= active.valid_from:
                    raise TemporalValidationError(
                        f"valid_to ({valid_to}) must be strictly after "
                        f"valid_from ({active.valid_from})"
                    )
                await cur.execute(
                    f"""
                        UPDATE reference.listing_identifier
                        SET valid_to = %s
                        WHERE listing_identifier_id = %s
                        RETURNING {_LISTING_IDENT_COLUMNS}
                        """,
                    (valid_to, active.listing_identifier_id),
                )
                closed = await cur.fetchone()
                assert closed is not None
                return closed

    async def splice_listing_identifier(
        self,
        listing_id: UUID,
        data: ListingIdentifierTransition,
    ) -> TemporalTransitionResult[ListingIdentifier]:
        """Atomically split the listing_identifier interval containing effective_date."""
        async with self._conn.transaction(), translate_pg_errors():
            async with self._conn.cursor() as cur:
                await cur.execute(
                    "SELECT listing_id FROM reference.listing WHERE listing_id = %s FOR UPDATE",
                    (listing_id,),
                )
                if await cur.fetchone() is None:
                    raise EntityNotFoundError(f"Listing {listing_id} not found")

            async with self._conn.cursor(
                row_factory=pydantic_row(ListingIdentifier)
            ) as cur:
                await cur.execute(
                    f"""
                        SELECT {_LISTING_IDENT_COLUMNS}
                        FROM reference.listing_identifier
                        WHERE listing_id = %s
                          AND identifier_type = %s
                          AND daterange(valid_from, valid_to, '[)') @> %s::date
                        FOR UPDATE
                        """,
                    (listing_id, data.identifier_type, data.effective_date),
                )
                containing = await cur.fetchone()
                if containing is None:
                    raise TemporalValidationError(
                        f"No {data.identifier_type} interval contains effective_date "
                        f"({data.effective_date}) for listing {listing_id}"
                    )

                if containing.identifier_value == data.identifier_value:
                    return TemporalTransitionResult(closed=None, opened=containing, changed=False)

                return await self._splice_interval_row(
                    cur,
                    table="listing_identifier",
                    pk_column="listing_identifier_id",
                    pk_value=containing.listing_identifier_id,
                    columns_sql=_LISTING_IDENT_COLUMNS,
                    insert_columns=(
                        "listing_id",
                        "identifier_type",
                        "identifier_value",
                        "valid_from",
                        "valid_to",
                    ),
                    effective_date=data.effective_date,
                    requested_valid_to=data.valid_to,
                    original_valid_from=containing.valid_from,
                    original_valid_to=containing.valid_to,
                    new_row_values=lambda vf, vt: (
                        listing_id,
                        data.identifier_type,
                        data.identifier_value,
                        vf,
                        vt,
                    ),
                    tail_row_values=lambda vf, vt: (
                        listing_id,
                        containing.identifier_type,
                        containing.identifier_value,
                        vf,
                        vt,
                    ),
                )

    async def list_listing_identifiers(
        self,
        listing_id: UUID,
        *,
        identifier_type: ListingIdentifierType | None = None,
        as_of: date | None = None,
    ) -> list[ListingIdentifier]:
        params: dict[str, Any] = {"listing_id": listing_id}
        clauses = ["listing_id = %(listing_id)s"]
        if identifier_type is not None:
            params["identifier_type"] = identifier_type
            clauses.append("identifier_type = %(identifier_type)s")
        if as_of is not None:
            params["as_of"] = as_of
            clauses.append("valid_from <= %(as_of)s AND (valid_to IS NULL OR %(as_of)s < valid_to)")
        where_sql = " AND ".join(clauses)
        query = f"""
            SELECT {_LISTING_IDENT_COLUMNS}
            FROM reference.listing_identifier
            WHERE {where_sql}
            ORDER BY identifier_type ASC, valid_from ASC, listing_identifier_id ASC
        """
        return await self._fetch_all(query, params, ListingIdentifier)

    async def resolve_listing_by_identifier(
        self,
        identifier_type: ListingIdentifierType,
        identifier_value: str,
        *,
        as_of: date | None = None,
    ) -> list[ListingIdentifier]:
        params: dict[str, Any] = {
            "identifier_type": identifier_type,
            "identifier_value": normalize_code(identifier_value),
        }
        clauses = [
            "identifier_type = %(identifier_type)s",
            "identifier_value = %(identifier_value)s",
        ]
        if as_of is not None:
            params["as_of"] = as_of
            clauses.append("valid_from <= %(as_of)s AND (valid_to IS NULL OR %(as_of)s < valid_to)")
        where_sql = " AND ".join(clauses)
        query = f"""
            SELECT {_LISTING_IDENT_COLUMNS}
            FROM reference.listing_identifier
            WHERE {where_sql}
            ORDER BY valid_from ASC, listing_identifier_id ASC
        """
        return await self._fetch_all(query, params, ListingIdentifier)
