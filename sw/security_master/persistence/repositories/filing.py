"""Async repository for reference.filing."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime
from typing import Any
from uuid import UUID

from psycopg.rows import dict_row

from sw.security_master.domain.exceptions import InvalidQueryError
from sw.security_master.domain.models.base import normalize_code
from sw.security_master.domain.models.filing import (
    Filing,
    FilingBulkUpsertMismatch,
    FilingBulkUpsertResult,
    FilingCreate,
    FilingUpdate,
)
from sw.security_master.persistence.errors import translate_pg_errors
from sw.security_master.persistence.repositories.base import BaseRepository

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

        Uses an IS DISTINCT FROM guard so identical payloads do not rewrite the row or
        bump updated_at, with a CTE fallback SELECT to preserve the non-null return contract.
        Returns (filing, created) where created is True for a new insert and False otherwise.
        """
        query = f"""
            WITH upserted AS (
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
                WHERE reference.filing.issuer_id IS DISTINCT FROM EXCLUDED.issuer_id
                   OR reference.filing.filing_type IS DISTINCT FROM EXCLUDED.filing_type
                   OR reference.filing.period_end_date IS DISTINCT FROM EXCLUDED.period_end_date
                   OR reference.filing.filing_date IS DISTINCT FROM EXCLUDED.filing_date
                   OR reference.filing.accepted_at IS DISTINCT FROM EXCLUDED.accepted_at
                   OR reference.filing.source_url IS DISTINCT FROM EXCLUDED.source_url
                RETURNING {_FILING_COLUMNS}, (xmax = 0) AS _inserted
            )
            SELECT {_FILING_COLUMNS}, _inserted FROM upserted
            UNION ALL
            SELECT {_FILING_COLUMNS}, FALSE AS _inserted
            FROM reference.filing
            WHERE accession_number = %(accession_number)s
              AND NOT EXISTS (SELECT 1 FROM upserted)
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

    async def bulk_upsert_filings(
        self,
        filings: Sequence[FilingCreate],
    ) -> FilingBulkUpsertResult:
        """Set-based, deadlock-safe, non-overwriting bulk upsert for reference.filing.

        - Sorts rows by accession_number and locks existing rows in sorted order so concurrent
          workers processing co-registrant filings cannot deadlock.
        - Never overwrites existing issuer_id or accepted_at; instead returns mismatches so the
          caller can record FILING_IMMUTABLE_MISMATCH in quarantine.
        - Enriches previously NULL optional fields (period_end_date, source_url) additively
          without bumping updated_at on unchanged rows.
        """
        if not filings:
            return FilingBulkUpsertResult()

        deduped: dict[str, FilingCreate] = {}
        for item in filings:
            deduped.setdefault(item.accession_number, item)
        ordered = [deduped[acc] for acc in sorted(deduped)]

        accession_numbers = [f.accession_number for f in ordered]
        params: dict[str, Any] = {
            "issuer_ids": [f.issuer_id for f in ordered],
            "accession_numbers": accession_numbers,
            "filing_types": [f.filing_type for f in ordered],
            "period_end_dates": [f.period_end_date for f in ordered],
            "filing_dates": [f.filing_date for f in ordered],
            "accepted_ats": [f.accepted_at for f in ordered],
            "source_urls": [f.source_url for f in ordered],
        }

        lock_query = """
            SELECT accession_number
            FROM reference.filing
            WHERE accession_number = ANY(%(accession_numbers)s::text[])
            ORDER BY accession_number ASC
            FOR UPDATE
        """
        upsert_query = """
            WITH staged AS (
                SELECT *
                FROM UNNEST(
                    %(issuer_ids)s::uuid[],
                    %(accession_numbers)s::text[],
                    %(filing_types)s::text[],
                    %(period_end_dates)s::date[],
                    %(filing_dates)s::date[],
                    %(accepted_ats)s::timestamptz[],
                    %(source_urls)s::text[]
                ) AS s(
                    issuer_id,
                    accession_number,
                    filing_type,
                    period_end_date,
                    filing_date,
                    accepted_at,
                    source_url
                )
            ),
            mismatches AS (
                SELECT
                    s.accession_number,
                    f.issuer_id AS existing_issuer_id,
                    s.issuer_id AS incoming_issuer_id,
                    f.accepted_at AS existing_accepted_at,
                    s.accepted_at AS incoming_accepted_at
                FROM staged s
                JOIN reference.filing f
                  ON f.accession_number = s.accession_number
                WHERE f.issuer_id <> s.issuer_id
                   OR f.accepted_at <> s.accepted_at
            ),
            inserted AS (
                INSERT INTO reference.filing (
                    issuer_id, accession_number, filing_type, period_end_date,
                    filing_date, accepted_at, source_url
                )
                SELECT
                    s.issuer_id, s.accession_number, s.filing_type, s.period_end_date,
                    s.filing_date, s.accepted_at, s.source_url
                FROM staged s
                WHERE NOT EXISTS (
                    SELECT 1
                    FROM reference.filing f
                    WHERE f.accession_number = s.accession_number
                )
                ON CONFLICT (accession_number) DO NOTHING
                RETURNING accession_number
            ),
            updated AS (
                UPDATE reference.filing f
                SET period_end_date = COALESCE(f.period_end_date, s.period_end_date),
                    source_url = COALESCE(f.source_url, s.source_url)
                FROM staged s
                WHERE f.accession_number = s.accession_number
                  AND f.issuer_id = s.issuer_id
                  AND f.accepted_at = s.accepted_at
                  AND (
                      (f.period_end_date IS NULL AND s.period_end_date IS NOT NULL)
                      OR (f.source_url IS NULL AND s.source_url IS NOT NULL)
                  )
                RETURNING f.accession_number
            )
            SELECT
                'summary'::text AS row_kind,
                (SELECT count(*) FROM inserted)::int AS inserted_count,
                (SELECT count(*) FROM updated)::int AS updated_count,
                NULL::text AS accession_number,
                NULL::uuid AS existing_issuer_id,
                NULL::uuid AS incoming_issuer_id,
                NULL::timestamptz AS existing_accepted_at,
                NULL::timestamptz AS incoming_accepted_at
            UNION ALL
            SELECT
                'mismatch'::text AS row_kind,
                0::int AS inserted_count,
                0::int AS updated_count,
                m.accession_number,
                m.existing_issuer_id,
                m.incoming_issuer_id,
                m.existing_accepted_at,
                m.incoming_accepted_at
            FROM mismatches m
        """

        async with (
            self._conn.transaction(),
            translate_pg_errors(),
            self._conn.cursor(row_factory=dict_row) as cur,
        ):
            await cur.execute(lock_query, {"accession_numbers": accession_numbers})
            await cur.fetchall()
            await cur.execute(upsert_query, params)
            rows = await cur.fetchall()

        inserted_count = 0
        updated_count = 0
        mismatches: list[FilingBulkUpsertMismatch] = []
        for row in rows:
            if row["row_kind"] == "summary":
                inserted_count = int(row["inserted_count"])
                updated_count = int(row["updated_count"])
            else:
                mismatches.append(
                    FilingBulkUpsertMismatch(
                        accession_number=row["accession_number"],
                        existing_issuer_id=row["existing_issuer_id"],
                        incoming_issuer_id=row["incoming_issuer_id"],
                        existing_accepted_at=row["existing_accepted_at"],
                        incoming_accepted_at=row["incoming_accepted_at"],
                    )
                )

        noop_count = max(0, len(ordered) - inserted_count - updated_count - len(mismatches))
        return FilingBulkUpsertResult(
            inserted=inserted_count,
            updated=updated_count,
            noop=noop_count,
            mismatches=tuple(mismatches),
        )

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

    @staticmethod
    def _build_issuer_filings_filter_sql(
        issuer_id: UUID,
        *,
        filing_type: str | None = None,
        as_of: datetime | None = None,
    ) -> tuple[str, dict[str, Any]]:
        """Build shared WHERE clause and params for issuer filing list and count queries."""
        params: dict[str, Any] = {"issuer_id": issuer_id}
        clauses = ["issuer_id = %(issuer_id)s"]
        if filing_type is not None:
            params["filing_type"] = normalize_code(filing_type)
            clauses.append("filing_type = %(filing_type)s")
        if as_of is not None:
            if as_of.tzinfo is None or as_of.utcoffset() is None:
                raise InvalidQueryError("as_of must be a timezone-aware datetime")
            params["as_of"] = as_of
            clauses.append("accepted_at <= %(as_of)s")
        return " AND ".join(clauses), params

    async def count_filings_by_issuer(
        self,
        issuer_id: UUID,
        *,
        filing_type: str | None = None,
        as_of: datetime | None = None,
    ) -> int:
        """Count filings for an issuer matching the exact same filters as list_by_issuer."""
        where_sql, params = self._build_issuer_filings_filter_sql(
            issuer_id,
            filing_type=filing_type,
            as_of=as_of,
        )
        query = f"""
            SELECT COUNT(*)
            FROM reference.filing
            WHERE {where_sql}
        """
        return await self._fetch_count(query, params)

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

        where_sql, params = self._build_issuer_filings_filter_sql(
            issuer_id,
            filing_type=filing_type,
            as_of=as_of,
        )
        params["limit"] = limit
        params["offset"] = offset
        query = f"""
            SELECT {_FILING_COLUMNS}
            FROM reference.filing
            WHERE {where_sql}
            ORDER BY accepted_at DESC, filing_id ASC
            LIMIT %(limit)s OFFSET %(offset)s
        """
        return await self._fetch_all(query, params, Filing)
