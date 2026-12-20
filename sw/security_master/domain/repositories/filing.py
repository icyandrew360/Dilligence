"""Async repository for reference.filing."""

from __future__ import annotations

from datetime import datetime
from typing import Any
from uuid import UUID

from psycopg.rows import dict_row

from sw.security_master.domain.exceptions import InvalidQueryError, translate_pg_errors
from sw.security_master.domain.models.base import normalize_code
from sw.security_master.domain.models.filing import Filing, FilingCreate, FilingUpdate
from sw.security_master.domain.repositories.base import BaseRepository

_FILING_COLUMNS = (
    "filing_id, issuer_id, accession_number, filing_type, period_end_date, "
    "filing_date, accepted_at, source_url, created_at, updated_at"
)
_FILING_UPDATE_COLUMNS = frozenset(
    {"filing_type", "period_end_date", "filing_date", "accepted_at", "source_url"}
)


class FilingRepository(BaseRepository):
    """Data access layer for SEC/regulatory filings with point-in-time availability queries."""

    async def create_filing(self, data: FilingCreate) -> Filing:
        query = f"""
            INSERT INTO reference.filing (
                issuer_id, accession_number, filing_type, period_end_date,
                filing_date, accepted_at, source_url
            )
            VALUES (
                %(issuer_id)s, %(accession_number)s, %(filing_type)s, %(period_end_date)s,
                %(filing_date)s, %(accepted_at)s, %(source_url)s
            )
            RETURNING {_FILING_COLUMNS}
        """
        row = await self._fetch_one(
            query,
            {
                "issuer_id": data.issuer_id,
                "accession_number": data.accession_number,
                "filing_type": data.filing_type,
                "period_end_date": data.period_end_date,
                "filing_date": data.filing_date,
                "accepted_at": data.accepted_at,
                "source_url": data.source_url,
            },
            Filing,
        )
        assert row is not None
        return row

    async def upsert_filing_by_accession(self, data: FilingCreate) -> tuple[Filing, bool]:
        """Idempotently insert or update a filing keyed by unique accession_number.

        Returns (filing, created) where created is True for a new insert and False on update.
        """
        query = f"""
            INSERT INTO reference.filing (
                issuer_id, accession_number, filing_type, period_end_date,
                filing_date, accepted_at, source_url
            )
            VALUES (
                %(issuer_id)s, %(accession_number)s, %(filing_type)s, %(period_end_date)s,
                %(filing_date)s, %(accepted_at)s, %(source_url)s
            )
            ON CONFLICT (accession_number) DO UPDATE
            SET issuer_id = EXCLUDED.issuer_id,
                filing_type = EXCLUDED.filing_type,
                period_end_date = EXCLUDED.period_end_date,
                filing_date = EXCLUDED.filing_date,
                accepted_at = EXCLUDED.accepted_at,
                source_url = EXCLUDED.source_url
            RETURNING {_FILING_COLUMNS}, (xmax = 0) AS _inserted
        """
        async with translate_pg_errors(), self._conn.cursor(row_factory=dict_row) as cur:
            await cur.execute(
                query,
                {
                    "issuer_id": data.issuer_id,
                    "accession_number": data.accession_number,
                    "filing_type": data.filing_type,
                    "period_end_date": data.period_end_date,
                    "filing_date": data.filing_date,
                    "accepted_at": data.accepted_at,
                    "source_url": data.source_url,
                },
            )
            raw = await cur.fetchone()
            assert raw is not None
            created = bool(raw.pop("_inserted"))
            return Filing.model_validate(raw), created

    async def get_filing(self, filing_id: UUID) -> Filing | None:
        query = f"""
            SELECT {_FILING_COLUMNS}
            FROM reference.filing
            WHERE filing_id = %(filing_id)s
        """
        return await self._fetch_one(query, {"filing_id": filing_id}, Filing)

    async def get_by_accession(self, accession_number: str) -> Filing | None:
        normalized = accession_number.strip()
        if not normalized:
            raise InvalidQueryError("accession_number must not be empty or whitespace")
        query = f"""
            SELECT {_FILING_COLUMNS}
            FROM reference.filing
            WHERE accession_number = %(accession_number)s
        """
        return await self._fetch_one(query, {"accession_number": normalized}, Filing)

    async def update_filing(self, filing_id: UUID, data: FilingUpdate) -> Filing:
        return await self._patch_by_pk(
            table="filing",
            pk_column="filing_id",
            pk_value=filing_id,
            columns_sql=_FILING_COLUMNS,
            payload=data,
            allowed_columns=_FILING_UPDATE_COLUMNS,
            model_cls=Filing,
            entity_label="Filing",
        )

    async def list_by_issuer(
        self,
        issuer_id: UUID,
        *,
        filing_type: str | None = None,
        as_of: datetime | None = None,
        limit: int = 100,
        offset: int = 0,
    ) -> list[Filing]:
        """List filings for an issuer with optional form type and point-in-time accepted_at cap."""
        if limit < 1:
            raise InvalidQueryError("limit must be >= 1")
        if offset < 0:
            raise InvalidQueryError("offset must be >= 0")

        params: dict[str, Any] = {
            "issuer_id": issuer_id,
            "limit": limit,
            "offset": offset,
        }
        clauses = ["issuer_id = %(issuer_id)s"]
        if filing_type is not None:
            params["filing_type"] = normalize_code(filing_type)
            clauses.append("filing_type = %(filing_type)s")
        if as_of is not None:
            if as_of.tzinfo is None or as_of.utcoffset() is None:
                raise InvalidQueryError("as_of must be a timezone-aware datetime")
            params["as_of"] = as_of
            clauses.append("accepted_at <= %(as_of)s")

        where_sql = " AND ".join(clauses)
        query = f"""
            SELECT {_FILING_COLUMNS}
            FROM reference.filing
            WHERE {where_sql}
            ORDER BY accepted_at DESC, filing_id ASC
            LIMIT %(limit)s OFFSET %(offset)s
        """
        return await self._fetch_all(query, params, Filing)
