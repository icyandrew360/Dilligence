"""Async repository for reference.instrument."""

from __future__ import annotations

from uuid import UUID

from sw.security_master.domain.exceptions import EntityNotFoundError
from sw.security_master.domain.models.base import normalize_code
from sw.security_master.domain.models.instrument import (
    Instrument,
    InstrumentCreate,
    InstrumentUpdate,
)
from sw.security_master.persistence.errors import translate_pg_errors
from sw.security_master.persistence.repositories.base import BaseRepository, pydantic_row

_INSTRUMENT_COLUMNS = (
    "instrument_id, issuer_id, security_type, share_class, share_class_figi, "
    "is_primary, status, created_at, updated_at"
)
_INSTRUMENT_UPDATE_COLUMNS = frozenset(
    {"security_type", "share_class", "share_class_figi", "is_primary", "status"}
)


class InstrumentRepository(BaseRepository):
    """Data access layer for financial instruments."""

    async def create_instrument(
        self,
        data: InstrumentCreate,
        *,
        replace_primary: bool = False,
    ) -> Instrument:
        query = f"""
            INSERT INTO reference.instrument (
                issuer_id, security_type, share_class, share_class_figi, is_primary, status
            )
            VALUES (
                %(issuer_id)s, %(security_type)s, %(share_class)s, %(share_class_figi)s,
                %(is_primary)s, %(status)s
            )
            RETURNING {_INSTRUMENT_COLUMNS}
        """
        params = {
            "issuer_id": data.issuer_id,
            "security_type": data.security_type,
            "share_class": data.share_class,
            "share_class_figi": data.share_class_figi,
            "is_primary": data.is_primary,
            "status": data.status,
        }

        if replace_primary and data.is_primary:
            async with self._conn.transaction():
                async with translate_pg_errors(), self._conn.cursor() as cur:
                    await cur.execute(
                        "SELECT issuer_id FROM reference.issuer WHERE issuer_id = %s FOR UPDATE",
                        (data.issuer_id,),
                    )
                    if await cur.fetchone() is not None:
                        await cur.execute(
                            """
                                UPDATE reference.instrument
                                SET is_primary = FALSE
                                WHERE issuer_id = %s AND is_primary = TRUE
                                """,
                            (data.issuer_id,),
                        )
                row = await self._fetch_one(query, params, Instrument)
                assert row is not None
                return row

        row = await self._fetch_one(query, params, Instrument)
        assert row is not None
        return row

    async def get_instrument(self, instrument_id: UUID) -> Instrument | None:
        query = f"""
            SELECT {_INSTRUMENT_COLUMNS}
            FROM reference.instrument
            WHERE instrument_id = %(instrument_id)s
        """
        return await self._fetch_one(query, {"instrument_id": instrument_id}, Instrument)

    async def get_by_share_class_figi(self, share_class_figi: str) -> Instrument | None:
        normalized = normalize_code(share_class_figi)
        query = f"""
            SELECT {_INSTRUMENT_COLUMNS}
            FROM reference.instrument
            WHERE share_class_figi = %(share_class_figi)s
        """
        return await self._fetch_one(query, {"share_class_figi": normalized}, Instrument)

    async def list_by_issuer(self, issuer_id: UUID) -> list[Instrument]:
        query = f"""
            SELECT {_INSTRUMENT_COLUMNS}
            FROM reference.instrument
            WHERE issuer_id = %(issuer_id)s
            ORDER BY is_primary DESC, created_at ASC, instrument_id ASC
        """
        return await self._fetch_all(query, {"issuer_id": issuer_id}, Instrument)

    async def list_active_by_issuer(self, issuer_id: UUID) -> list[Instrument]:
        query = f"""
            SELECT {_INSTRUMENT_COLUMNS}
            FROM reference.instrument
            WHERE issuer_id = %(issuer_id)s
              AND status = 'active'
            ORDER BY is_primary DESC, created_at ASC, instrument_id ASC
        """
        return await self._fetch_all(query, {"issuer_id": issuer_id}, Instrument)

    async def update_instrument(self, instrument_id: UUID, data: InstrumentUpdate) -> Instrument:
        return await self._patch_by_pk(
            table="instrument",
            pk_column="instrument_id",
            pk_value=instrument_id,
            columns_sql=_INSTRUMENT_COLUMNS,
            payload=data,
            allowed_columns=_INSTRUMENT_UPDATE_COLUMNS,
            model_cls=Instrument,
            entity_label="Instrument",
        )

    async def set_primary_instrument(
        self,
        issuer_id: UUID,
        instrument_id: UUID,
    ) -> Instrument:
        """Atomically demote any existing primary instrument for issuer_id and promote target."""
        async with self._conn.transaction(), translate_pg_errors():
            async with self._conn.cursor() as cur:
                await cur.execute(
                    "SELECT issuer_id FROM reference.issuer WHERE issuer_id = %s FOR UPDATE",
                    (issuer_id,),
                )
                if await cur.fetchone() is None:
                    raise EntityNotFoundError(f"Issuer {issuer_id} not found")

                await cur.execute(
                    """
                        SELECT instrument_id
                        FROM reference.instrument
                        WHERE instrument_id = %s AND issuer_id = %s
                        FOR UPDATE
                        """,
                    (instrument_id, issuer_id),
                )
                if await cur.fetchone() is None:
                    raise EntityNotFoundError(
                        f"Instrument {instrument_id} not found for issuer {issuer_id}"
                    )

                await cur.execute(
                    """
                        UPDATE reference.instrument
                        SET is_primary = FALSE
                        WHERE issuer_id = %s
                          AND is_primary = TRUE
                          AND instrument_id <> %s
                        """,
                    (issuer_id, instrument_id),
                )

            async with self._conn.cursor(row_factory=pydantic_row(Instrument)) as cur:
                await cur.execute(
                    f"""
                        UPDATE reference.instrument
                        SET is_primary = TRUE
                        WHERE instrument_id = %s
                        RETURNING {_INSTRUMENT_COLUMNS}
                        """,
                    (instrument_id,),
                )
                promoted = await cur.fetchone()
                assert promoted is not None
                return promoted
