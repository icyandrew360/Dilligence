"""PostgreSQL bulk-fetch and traversal SQL query gateway for corporate-action lineage."""

from __future__ import annotations

from collections.abc import Collection
from typing import Any
from uuid import UUID

from psycopg import AsyncConnection

from sw.core.database.rows import pydantic_row
from sw.security_master.domain.models.instrument import Instrument
from sw.security_master.persistence.errors import translate_pg_errors

_INSTRUMENT_COLUMNS = (
    "instrument_id, issuer_id, security_type, share_class, share_class_figi, "
    "is_primary, status, created_at, updated_at"
)


class LineageQueryGateway:
    """Read-only SQL gateway supporting bulk instrument lookups during lineage traversal."""

    def __init__(self, conn: AsyncConnection[Any]) -> None:
        self._conn = conn

    async def fetch_instruments_by_ids(
        self,
        instrument_ids: Collection[UUID],
    ) -> dict[UUID, Instrument]:
        """Bulk-load ``reference.instrument`` rows for a set of instrument UUIDs."""
        if not instrument_ids:
            return {}
        query = f"""
            SELECT {_INSTRUMENT_COLUMNS}
            FROM reference.instrument
            WHERE instrument_id = ANY(%(ids)s::uuid[])
        """
        async with (
            translate_pg_errors(),
            self._conn.cursor(row_factory=pydantic_row(Instrument)) as cur,
        ):
            await cur.execute(query, {"ids": list(instrument_ids)})
            rows = await cur.fetchall()
        return {row.instrument_id: row for row in rows}
