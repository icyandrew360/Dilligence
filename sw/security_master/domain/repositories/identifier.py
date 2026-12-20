"""Async repository for reference.security_identifier and reference.listing_identifier."""

from __future__ import annotations

from datetime import date
from typing import Any
from uuid import UUID

from sw.security_master.domain.enums import ListingIdentifierType, SecurityIdentifierType
from sw.security_master.domain.exceptions import (
    EntityNotFoundError,
    TemporalValidationError,
    translate_pg_errors,
)
from sw.security_master.domain.models.base import TemporalTransitionResult, normalize_code
from sw.security_master.domain.models.identifier import (
    ListingIdentifier,
    ListingIdentifierCreate,
    ListingIdentifierTransition,
    SecurityIdentifier,
    SecurityIdentifierCreate,
    SecurityIdentifierTransition,
)
from sw.security_master.domain.repositories.base import BaseRepository, pydantic_row

_SEC_IDENT_COLUMNS = (
    "identifier_id, instrument_id, identifier_type, identifier_value, "
    "valid_from, valid_to, created_at, updated_at"
)
_LISTING_IDENT_COLUMNS = (
    "listing_identifier_id, listing_id, identifier_type, identifier_value, "
    "valid_from, valid_to, created_at, updated_at"
)


class IdentifierRepository(BaseRepository):
    """Data access layer for instrument-level and listing-level temporal identifiers."""

    # ------------------------------------------------------------------
    # Security Identifiers (ISIN, CUSIP, FIGI_COMPOSITE)
    # ------------------------------------------------------------------

    async def add_security_identifier(
        self,
        data: SecurityIdentifierCreate,
    ) -> SecurityIdentifier:
        query = f"""
            INSERT INTO reference.security_identifier (
                instrument_id, identifier_type, identifier_value, valid_from, valid_to
            )
            VALUES (
                %(instrument_id)s, %(identifier_type)s, %(identifier_value)s,
                %(valid_from)s, %(valid_to)s
            )
            RETURNING {_SEC_IDENT_COLUMNS}
        """
        row = await self._fetch_one(
            query,
            {
                "instrument_id": data.instrument_id,
                "identifier_type": data.identifier_type,
                "identifier_value": data.identifier_value,
                "valid_from": data.valid_from,
                "valid_to": data.valid_to,
            },
            SecurityIdentifier,
        )
        assert row is not None
        return row

    async def transition_security_identifier(
        self,
        instrument_id: UUID,
        data: SecurityIdentifierTransition,
        *,
        require_active: bool = False,
    ) -> TemporalTransitionResult[SecurityIdentifier]:
        """Atomically close an active security identifier and open its replacement.

        Supports multiple concurrent FIGI_COMPOSITE records by requiring explicit
        previous_identifier_id or previous_value when more than one composite is active.
        Returns the existing active row with changed=False if the value is already active.
        """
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

            async with self._conn.cursor(
                row_factory=pydantic_row(SecurityIdentifier)
            ) as cur:
                await cur.execute(
                    f"""
                        SELECT {_SEC_IDENT_COLUMNS}
                        FROM reference.security_identifier
                        WHERE instrument_id = %s
                          AND identifier_type = %s
                          AND valid_to IS NULL
                        ORDER BY valid_from ASC, identifier_id ASC
                        FOR UPDATE
                        """,
                    (instrument_id, data.identifier_type),
                )
                active_rows = await cur.fetchall()

                active: SecurityIdentifier | None
                if data.identifier_type == SecurityIdentifierType.FIGI_COMPOSITE:
                    # Idempotent no-op if target value is already active and not explicitly
                    # replacing a different active composite.
                    if data.valid_to is None:
                        for row in active_rows:
                            if row.identifier_value == data.identifier_value and (
                                (
                                    data.previous_identifier_id is None
                                    or data.previous_identifier_id == row.identifier_id
                                )
                                and (
                                    data.previous_value is None
                                    or data.previous_value == row.identifier_value
                                )
                            ):
                                return TemporalTransitionResult(
                                    closed=None,
                                    opened=row,
                                    changed=False,
                                )

                    if data.previous_identifier_id is not None:
                        active = next(
                            (
                                row
                                for row in active_rows
                                if row.identifier_id == data.previous_identifier_id
                            ),
                            None,
                        )
                        if active is None:
                            raise TemporalValidationError(
                                f"Active FIGI_COMPOSITE {data.previous_identifier_id} "
                                f"not found for instrument {instrument_id}"
                            )
                    elif data.previous_value is not None:
                        active = next(
                            (
                                row
                                for row in active_rows
                                if row.identifier_value == data.previous_value
                            ),
                            None,
                        )
                        if active is None:
                            raise TemporalValidationError(
                                f"Active FIGI_COMPOSITE '{data.previous_value}' "
                                f"not found for instrument {instrument_id}"
                            )
                    elif len(active_rows) > 1:
                        raise TemporalValidationError(
                            f"Multiple active FIGI_COMPOSITE identifiers exist for "
                            f"instrument {instrument_id}; specify previous_identifier_id "
                            "or previous_value"
                        )
                    else:
                        active = active_rows[0] if active_rows else None
                else:
                    active = active_rows[0] if active_rows else None
                    if (
                        active is not None
                        and active.identifier_value == data.identifier_value
                        and data.valid_to is None
                    ):
                        return TemporalTransitionResult(
                            closed=None,
                            opened=active,
                            changed=False,
                        )

                if active is not None:
                    if data.effective_date <= active.valid_from:
                        raise TemporalValidationError(
                            f"effective_date ({data.effective_date}) must be strictly after "
                            f"active identifier valid_from ({active.valid_from})"
                        )
                    await cur.execute(
                        f"""
                            UPDATE reference.security_identifier
                            SET valid_to = %s
                            WHERE identifier_id = %s
                            RETURNING {_SEC_IDENT_COLUMNS}
                            """,
                        (data.effective_date, active.identifier_id),
                    )
                    closed = await cur.fetchone()
                else:
                    if require_active:
                        raise TemporalValidationError(
                            f"No active {data.identifier_type} identifier found "
                            f"for instrument {instrument_id}"
                        )
                    closed = None

                await cur.execute(
                    f"""
                        INSERT INTO reference.security_identifier (
                            instrument_id, identifier_type, identifier_value, valid_from, valid_to
                        )
                        VALUES (%s, %s, %s, %s, %s)
                        RETURNING {_SEC_IDENT_COLUMNS}
                        """,
                    (
                        instrument_id,
                        data.identifier_type,
                        data.identifier_value,
                        data.effective_date,
                        data.valid_to,
                    ),
                )
                opened = await cur.fetchone()
                assert opened is not None
                return TemporalTransitionResult(closed=closed, opened=opened, changed=True)

    async def close_security_identifier(
        self,
        identifier_id: UUID,
        valid_to: date,
    ) -> SecurityIdentifier:
        """Close a specific active security_identifier row by primary key."""
        async with self._conn.transaction(), translate_pg_errors(), self._conn.cursor(
            row_factory=pydantic_row(SecurityIdentifier)
        ) as cur:
            await cur.execute(
                f"""
                        SELECT {_SEC_IDENT_COLUMNS}
                        FROM reference.security_identifier
                        WHERE identifier_id = %s
                        FOR UPDATE
                        """,
                (identifier_id,),
            )
            row = await cur.fetchone()
            if row is None:
                raise EntityNotFoundError(f"SecurityIdentifier {identifier_id} not found")
            if row.valid_to is not None:
                raise TemporalValidationError(
                    f"SecurityIdentifier {identifier_id} is already closed "
                    f"(valid_to={row.valid_to})"
                )
            if valid_to <= row.valid_from:
                raise TemporalValidationError(
                    f"valid_to ({valid_to}) must be strictly after "
                    f"valid_from ({row.valid_from})"
                )
            await cur.execute(
                f"""
                        UPDATE reference.security_identifier
                        SET valid_to = %s
                        WHERE identifier_id = %s
                        RETURNING {_SEC_IDENT_COLUMNS}
                        """,
                (valid_to, identifier_id),
            )
            closed = await cur.fetchone()
            assert closed is not None
            return closed

    async def close_active_security_identifier(
        self,
        instrument_id: UUID,
        identifier_type: SecurityIdentifierType,
        valid_to: date,
        *,
        identifier_value: str | None = None,
    ) -> SecurityIdentifier:
        """Close the active security_identifier matching (instrument_id, identifier_type)."""
        normalized_value = normalize_code(identifier_value) if identifier_value is not None else None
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

            async with self._conn.cursor(
                row_factory=pydantic_row(SecurityIdentifier)
            ) as cur:
                if normalized_value is not None:
                    await cur.execute(
                        f"""
                            SELECT {_SEC_IDENT_COLUMNS}
                            FROM reference.security_identifier
                            WHERE instrument_id = %s
                              AND identifier_type = %s
                              AND identifier_value = %s
                              AND valid_to IS NULL
                            FOR UPDATE
                            """,
                        (instrument_id, identifier_type, normalized_value),
                    )
                else:
                    await cur.execute(
                        f"""
                            SELECT {_SEC_IDENT_COLUMNS}
                            FROM reference.security_identifier
                            WHERE instrument_id = %s
                              AND identifier_type = %s
                              AND valid_to IS NULL
                            FOR UPDATE
                            """,
                        (instrument_id, identifier_type),
                    )
                rows = await cur.fetchall()
                if not rows:
                    raise TemporalValidationError(
                        f"No active {identifier_type} identifier found "
                        f"for instrument {instrument_id}"
                    )
                if len(rows) > 1:
                    raise TemporalValidationError(
                        f"Multiple active {identifier_type} identifiers exist for "
                        f"instrument {instrument_id}; specify identifier_value"
                    )
                active = rows[0]
                if valid_to <= active.valid_from:
                    raise TemporalValidationError(
                        f"valid_to ({valid_to}) must be strictly after "
                        f"valid_from ({active.valid_from})"
                    )
                await cur.execute(
                    f"""
                        UPDATE reference.security_identifier
                        SET valid_to = %s
                        WHERE identifier_id = %s
                        RETURNING {_SEC_IDENT_COLUMNS}
                        """,
                    (valid_to, active.identifier_id),
                )
                closed = await cur.fetchone()
                assert closed is not None
                return closed

    async def list_security_identifiers(
        self,
        instrument_id: UUID,
        *,
        identifier_type: SecurityIdentifierType | None = None,
        as_of: date | None = None,
    ) -> list[SecurityIdentifier]:
        params: dict[str, Any] = {"instrument_id": instrument_id}
        clauses = ["instrument_id = %(instrument_id)s"]
        if identifier_type is not None:
            params["identifier_type"] = identifier_type
            clauses.append("identifier_type = %(identifier_type)s")
        if as_of is not None:
            params["as_of"] = as_of
            clauses.append("valid_from <= %(as_of)s AND (valid_to IS NULL OR %(as_of)s < valid_to)")
        where_sql = " AND ".join(clauses)
        query = f"""
            SELECT {_SEC_IDENT_COLUMNS}
            FROM reference.security_identifier
            WHERE {where_sql}
            ORDER BY identifier_type ASC, valid_from ASC, identifier_id ASC
        """
        return await self._fetch_all(query, params, SecurityIdentifier)

    async def resolve_instrument_by_identifier(
        self,
        identifier_type: SecurityIdentifierType,
        identifier_value: str,
        *,
        as_of: date | None = None,
    ) -> list[SecurityIdentifier]:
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
            SELECT {_SEC_IDENT_COLUMNS}
            FROM reference.security_identifier
            WHERE {where_sql}
            ORDER BY valid_from ASC, identifier_id ASC
        """
        return await self._fetch_all(query, params, SecurityIdentifier)

    # ------------------------------------------------------------------
    # Listing Identifiers (SEDOL, RIC, BBG_TICKER, FIGI_EXCHANGE)
    # ------------------------------------------------------------------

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
