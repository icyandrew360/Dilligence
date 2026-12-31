"""Async repository for reference.issuer and reference.issuer_history."""

from __future__ import annotations

from datetime import date, datetime
from typing import Any
from uuid import UUID

from pydantic import Field

from sw.security_master.domain.enums import IssuerStatus
from sw.security_master.domain.exceptions import (
    EntityNotFoundError,
    InvalidQueryError,
    TemporalValidationError,
)
from sw.security_master.domain.models.base import (
    DomainModel,
    NonEmptyStr,
    TemporalTransitionResult,
    UpperCodeStr,
    normalize_code,
)
from sw.security_master.domain.models.issuer import (
    Issuer,
    IssuerCreate,
    IssuerHistory,
    IssuerHistoryCreate,
    IssuerHistoryInput,
    IssuerHistoryTransition,
    IssuerUpdate,
    cik_lookup_variants,
)
from sw.security_master.persistence.errors import translate_pg_errors
from sw.security_master.persistence.repositories.base import BaseRepository, pydantic_row

_ISSUER_COLUMNS = "issuer_id, status, created_at, updated_at"
_ISSUER_UPDATE_COLUMNS = frozenset({"status"})

_ISSUER_HISTORY_COLUMNS = (
    "issuer_history_id, issuer_id, legal_name, cik, country, "
    "valid_from, valid_to, created_at, updated_at"
)


class IssuerSummaryRow(DomainModel):
    """Persistence projection row for issuer directory summary queries."""

    issuer_id: UUID
    status: IssuerStatus
    created_at: datetime
    updated_at: datetime
    legal_name: NonEmptyStr | None = None
    cik: NonEmptyStr | None = None
    country: UpperCodeStr | None = None
    history_valid_from: date | None = None
    history_valid_to: date | None = None
    instrument_count: int = Field(default=0, ge=0)


class IssuerRepository(BaseRepository):
    """Data access layer for issuers and their temporal legal-name/CIK history."""

    async def create_issuer(self, data: IssuerCreate | None = None) -> Issuer:
        payload = data or IssuerCreate()
        query = f"""
            INSERT INTO reference.issuer (status)
            VALUES (%(status)s)
            RETURNING {_ISSUER_COLUMNS}
        """
        row = await self._fetch_one(query, {"status": payload.status}, Issuer)
        assert row is not None
        return row

    async def create_issuer_with_history(
        self,
        history: IssuerHistoryInput,
        *,
        issuer: IssuerCreate | None = None,
    ) -> tuple[Issuer, IssuerHistory]:
        """Atomically create an issuer and its initial issuer_history record."""
        async with self._conn.transaction():
            created_issuer = await self.create_issuer(issuer)
            created_history = await self.add_issuer_history(
                IssuerHistoryCreate(
                    issuer_id=created_issuer.issuer_id,
                    legal_name=history.legal_name,
                    cik=history.cik,
                    country=history.country,
                    valid_from=history.valid_from,
                    valid_to=history.valid_to,
                )
            )
            return created_issuer, created_history

    async def get_issuer(self, issuer_id: UUID) -> Issuer | None:
        query = f"SELECT {_ISSUER_COLUMNS} FROM reference.issuer WHERE issuer_id = %(issuer_id)s"
        return await self._fetch_one(query, {"issuer_id": issuer_id}, Issuer)

    @staticmethod
    def _build_issuer_filter_sql(
        *,
        status: IssuerStatus | None = None,
        country: str | None = None,
        search: str | None = None,
        as_of: date | None = None,
    ) -> tuple[str, dict[str, Any]]:
        """Build shared WHERE clause and params for issuer list, summary, and count queries."""
        params: dict[str, Any] = {}
        clauses: list[str] = []
        if status is not None:
            params["status"] = status
            clauses.append("i.status = %(status)s")

        history_clauses: list[str] = ["ih.issuer_id = i.issuer_id"]
        has_history_filter = False
        if country is not None:
            params["country"] = normalize_code(country)
            history_clauses.append("ih.country = %(country)s")
            has_history_filter = True
        if search is not None:
            normalized_search = search.strip()
            if not normalized_search:
                raise InvalidQueryError("search must not be empty or whitespace")
            escaped = (
                normalized_search.replace("\\", "\\\\")
                .replace("%", "\\%")
                .replace("_", "\\_")
            )
            params["search_pattern"] = f"%{escaped}%"
            history_clauses.append(
                "(ih.legal_name ILIKE %(search_pattern)s ESCAPE '\\' "
                "OR ih.cik ILIKE %(search_pattern)s ESCAPE '\\')"
            )
            has_history_filter = True
        if has_history_filter:
            if as_of is not None:
                params["as_of"] = as_of
                history_clauses.append(
                    "ih.valid_from <= %(as_of)s AND (ih.valid_to IS NULL OR %(as_of)s < ih.valid_to)"
                )
            else:
                history_clauses.append("ih.valid_to IS NULL")
            clauses.append(
                f"EXISTS (SELECT 1 FROM reference.issuer_history ih WHERE {' AND '.join(history_clauses)})"
            )

        where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        return where_sql, params

    async def count_issuers(
        self,
        *,
        status: IssuerStatus | None = None,
        country: str | None = None,
        search: str | None = None,
        as_of: date | None = None,
    ) -> int:
        """Count issuers matching the exact same filters as list_issuers / list_issuer_summaries."""
        where_sql, params = self._build_issuer_filter_sql(
            status=status,
            country=country,
            search=search,
            as_of=as_of,
        )
        query = f"""
            SELECT COUNT(*)
            FROM reference.issuer i
            {where_sql}
        """
        return await self._fetch_count(query, params)

    async def list_issuers(
        self,
        *,
        status: IssuerStatus | None = None,
        country: str | None = None,
        search: str | None = None,
        as_of: date | None = None,
        limit: int = 100,
        offset: int = 0,
    ) -> list[Issuer]:
        """List issuers with optional status, country, legal-name/CIK search, and pagination."""
        if limit < 1:
            raise InvalidQueryError("limit must be >= 1")
        if offset < 0:
            raise InvalidQueryError("offset must be >= 0")

        where_sql, params = self._build_issuer_filter_sql(
            status=status,
            country=country,
            search=search,
            as_of=as_of,
        )
        params["limit"] = limit
        params["offset"] = offset
        query = f"""
            SELECT i.issuer_id, i.status, i.created_at, i.updated_at
            FROM reference.issuer i
            {where_sql}
            ORDER BY i.created_at ASC, i.issuer_id ASC
            LIMIT %(limit)s OFFSET %(offset)s
        """
        return await self._fetch_all(query, params, Issuer)

    async def list_issuer_summaries(
        self,
        *,
        status: IssuerStatus | None = None,
        country: str | None = None,
        search: str | None = None,
        as_of: date | None = None,
        limit: int = 100,
        offset: int = 0,
    ) -> list[IssuerSummaryRow]:
        """List issuer directory summaries with active/PIT history and instrument counts."""
        if limit < 1:
            raise InvalidQueryError("limit must be >= 1")
        if offset < 0:
            raise InvalidQueryError("offset must be >= 0")

        where_sql, params = self._build_issuer_filter_sql(
            status=status,
            country=country,
            search=search,
            as_of=as_of,
        )
        params["limit"] = limit
        params["offset"] = offset
        if as_of is not None:
            params["as_of"] = as_of
            history_time_predicate = (
                "ih.valid_from <= %(as_of)s AND (ih.valid_to IS NULL OR %(as_of)s < ih.valid_to)"
            )
        else:
            history_time_predicate = "ih.valid_to IS NULL"

        query = f"""
            WITH paged_issuers AS (
                SELECT i.issuer_id, i.status, i.created_at, i.updated_at
                FROM reference.issuer i
                {where_sql}
                ORDER BY i.created_at ASC, i.issuer_id ASC
                LIMIT %(limit)s OFFSET %(offset)s
            )
            SELECT
                p.issuer_id,
                p.status,
                p.created_at,
                p.updated_at,
                hist.legal_name,
                hist.cik,
                hist.country,
                hist.valid_from AS history_valid_from,
                hist.valid_to AS history_valid_to,
                COALESCE(inst_cnt.instrument_count, 0) AS instrument_count
            FROM paged_issuers p
            LEFT JOIN LATERAL (
                SELECT ih.legal_name, ih.cik, ih.country, ih.valid_from, ih.valid_to
                FROM reference.issuer_history ih
                WHERE ih.issuer_id = p.issuer_id
                  AND {history_time_predicate}
                ORDER BY ih.valid_from DESC, ih.issuer_history_id DESC
                LIMIT 1
            ) hist ON TRUE
            LEFT JOIN LATERAL (
                SELECT COUNT(*)::int AS instrument_count
                FROM reference.instrument inst
                WHERE inst.issuer_id = p.issuer_id
            ) inst_cnt ON TRUE
            ORDER BY p.created_at ASC, p.issuer_id ASC
        """
        return await self._fetch_all(query, params, IssuerSummaryRow)

    async def update_issuer(self, issuer_id: UUID, data: IssuerUpdate) -> Issuer:
        return await self._patch_by_pk(
            table="issuer",
            pk_column="issuer_id",
            pk_value=issuer_id,
            columns_sql=_ISSUER_COLUMNS,
            payload=data,
            allowed_columns=_ISSUER_UPDATE_COLUMNS,
            model_cls=Issuer,
            entity_label="Issuer",
        )

    async def add_issuer_history(self, data: IssuerHistoryCreate) -> IssuerHistory:
        query = f"""
            INSERT INTO reference.issuer_history (
                issuer_id, legal_name, cik, country, valid_from, valid_to
            )
            VALUES (
                %(issuer_id)s, %(legal_name)s, %(cik)s, %(country)s,
                %(valid_from)s, %(valid_to)s
            )
            RETURNING {_ISSUER_HISTORY_COLUMNS}
        """
        row = await self._fetch_one(
            query,
            {
                "issuer_id": data.issuer_id,
                "legal_name": data.legal_name,
                "cik": data.cik,
                "country": data.country,
                "valid_from": data.valid_from,
                "valid_to": data.valid_to,
            },
            IssuerHistory,
        )
        assert row is not None
        return row

    async def transition_issuer_history(
        self,
        issuer_id: UUID,
        data: IssuerHistoryTransition,
        *,
        require_active: bool = False,
    ) -> TemporalTransitionResult[IssuerHistory]:
        """Atomically close the active issuer_history row and open the new version."""
        async with self._conn.transaction(), translate_pg_errors():
            async with self._conn.cursor() as cur:
                await cur.execute(
                    "SELECT issuer_id FROM reference.issuer WHERE issuer_id = %s FOR UPDATE",
                    (issuer_id,),
                )
                if await cur.fetchone() is None:
                    raise EntityNotFoundError(f"Issuer {issuer_id} not found")

            async with self._conn.cursor(row_factory=pydantic_row(IssuerHistory)) as cur:
                await cur.execute(
                    f"""
                        SELECT {_ISSUER_HISTORY_COLUMNS}
                        FROM reference.issuer_history
                        WHERE issuer_id = %s AND valid_to IS NULL
                        FOR UPDATE
                        """,
                    (issuer_id,),
                )
                active = await cur.fetchone()

                if active is not None:
                    if (
                        active.legal_name == data.legal_name
                        and active.cik == data.cik
                        and active.country == data.country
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
                            f"active valid_from ({active.valid_from})"
                        )
                    await cur.execute(
                        f"""
                            UPDATE reference.issuer_history
                            SET valid_to = %s
                            WHERE issuer_history_id = %s
                            RETURNING {_ISSUER_HISTORY_COLUMNS}
                            """,
                        (data.effective_date, active.issuer_history_id),
                    )
                    closed = await cur.fetchone()
                else:
                    if require_active:
                        raise TemporalValidationError(
                            f"No active issuer_history found for issuer {issuer_id}"
                        )
                    closed = None

                await cur.execute(
                    f"""
                        INSERT INTO reference.issuer_history (
                            issuer_id, legal_name, cik, country, valid_from, valid_to
                        )
                        VALUES (%s, %s, %s, %s, %s, %s)
                        RETURNING {_ISSUER_HISTORY_COLUMNS}
                        """,
                    (
                        issuer_id,
                        data.legal_name,
                        data.cik,
                        data.country,
                        data.effective_date,
                        data.valid_to,
                    ),
                )
                opened = await cur.fetchone()
                assert opened is not None
                return TemporalTransitionResult(closed=closed, opened=opened, changed=True)

    async def close_active_issuer_history(
        self,
        issuer_id: UUID,
        valid_to: date,
    ) -> IssuerHistory:
        """Close the currently active issuer_history row by setting its valid_to."""
        async with self._conn.transaction(), translate_pg_errors():
            async with self._conn.cursor() as cur:
                await cur.execute(
                    "SELECT issuer_id FROM reference.issuer WHERE issuer_id = %s FOR UPDATE",
                    (issuer_id,),
                )
                if await cur.fetchone() is None:
                    raise EntityNotFoundError(f"Issuer {issuer_id} not found")

            async with self._conn.cursor(row_factory=pydantic_row(IssuerHistory)) as cur:
                await cur.execute(
                    f"""
                        SELECT {_ISSUER_HISTORY_COLUMNS}
                        FROM reference.issuer_history
                        WHERE issuer_id = %s AND valid_to IS NULL
                        FOR UPDATE
                        """,
                    (issuer_id,),
                )
                active = await cur.fetchone()
                if active is None:
                    raise TemporalValidationError(
                        f"No active issuer_history found for issuer {issuer_id}"
                    )
                if valid_to <= active.valid_from:
                    raise TemporalValidationError(
                        f"valid_to ({valid_to}) must be strictly after "
                        f"active valid_from ({active.valid_from})"
                    )
                await cur.execute(
                    f"""
                        UPDATE reference.issuer_history
                        SET valid_to = %s
                        WHERE issuer_history_id = %s
                        RETURNING {_ISSUER_HISTORY_COLUMNS}
                        """,
                    (valid_to, active.issuer_history_id),
                )
                closed = await cur.fetchone()
                assert closed is not None
                return closed

    async def splice_issuer_history(
        self,
        issuer_id: UUID,
        data: IssuerHistoryTransition,
    ) -> TemporalTransitionResult[IssuerHistory]:
        """Atomically split the issuer_history interval containing effective_date."""
        async with self._conn.transaction(), translate_pg_errors():
            async with self._conn.cursor() as cur:
                await cur.execute(
                    "SELECT issuer_id FROM reference.issuer WHERE issuer_id = %s FOR UPDATE",
                    (issuer_id,),
                )
                if await cur.fetchone() is None:
                    raise EntityNotFoundError(f"Issuer {issuer_id} not found")

            async with self._conn.cursor(row_factory=pydantic_row(IssuerHistory)) as cur:
                await cur.execute(
                    f"""
                        SELECT {_ISSUER_HISTORY_COLUMNS}
                        FROM reference.issuer_history
                        WHERE issuer_id = %s
                          AND daterange(valid_from, valid_to, '[)') @> %s::date
                        FOR UPDATE
                        """,
                    (issuer_id, data.effective_date),
                )
                containing = await cur.fetchone()
                if containing is None:
                    raise TemporalValidationError(
                        f"No issuer_history interval contains effective_date "
                        f"({data.effective_date}) for issuer {issuer_id}"
                    )

                if (
                    containing.legal_name == data.legal_name
                    and containing.cik == data.cik
                    and containing.country == data.country
                ):
                    return TemporalTransitionResult(closed=None, opened=containing, changed=False)

                return await self._splice_interval_row(
                    cur,
                    table="issuer_history",
                    pk_column="issuer_history_id",
                    pk_value=containing.issuer_history_id,
                    columns_sql=_ISSUER_HISTORY_COLUMNS,
                    insert_columns=(
                        "issuer_id",
                        "legal_name",
                        "cik",
                        "country",
                        "valid_from",
                        "valid_to",
                    ),
                    effective_date=data.effective_date,
                    requested_valid_to=data.valid_to,
                    original_valid_from=containing.valid_from,
                    original_valid_to=containing.valid_to,
                    new_row_values=lambda vf, vt: (
                        issuer_id,
                        data.legal_name,
                        data.cik,
                        data.country,
                        vf,
                        vt,
                    ),
                    tail_row_values=lambda vf, vt: (
                        issuer_id,
                        containing.legal_name,
                        containing.cik,
                        containing.country,
                        vf,
                        vt,
                    ),
                )

    async def get_active_issuer_history(self, issuer_id: UUID) -> IssuerHistory | None:
        query = f"""
            SELECT {_ISSUER_HISTORY_COLUMNS}
            FROM reference.issuer_history
            WHERE issuer_id = %(issuer_id)s AND valid_to IS NULL
        """
        return await self._fetch_one(query, {"issuer_id": issuer_id}, IssuerHistory)

    async def list_issuer_history(
        self,
        issuer_id: UUID,
        *,
        as_of: date | None = None,
    ) -> list[IssuerHistory]:
        params: dict[str, Any] = {"issuer_id": issuer_id}
        if as_of is not None:
            params["as_of"] = as_of
            query = f"""
                SELECT {_ISSUER_HISTORY_COLUMNS}
                FROM reference.issuer_history
                WHERE issuer_id = %(issuer_id)s
                  AND valid_from <= %(as_of)s
                  AND (valid_to IS NULL OR %(as_of)s < valid_to)
                ORDER BY valid_from ASC, issuer_history_id ASC
            """
        else:
            query = f"""
                SELECT {_ISSUER_HISTORY_COLUMNS}
                FROM reference.issuer_history
                WHERE issuer_id = %(issuer_id)s
                ORDER BY valid_from ASC, issuer_history_id ASC
            """
        return await self._fetch_all(query, params, IssuerHistory)

    async def find_by_cik(
        self,
        cik: str,
        *,
        as_of: date | None = None,
    ) -> list[IssuerHistory]:
        variants = cik_lookup_variants(cik)
        params: dict[str, Any] = {"cik_variants": variants}
        if as_of is not None:
            params["as_of"] = as_of
            query = f"""
                SELECT {_ISSUER_HISTORY_COLUMNS}
                FROM reference.issuer_history
                WHERE cik = ANY(%(cik_variants)s::text[])
                  AND valid_from <= %(as_of)s
                  AND (valid_to IS NULL OR %(as_of)s < valid_to)
                ORDER BY valid_from ASC, issuer_history_id ASC
            """
        else:
            query = f"""
                SELECT {_ISSUER_HISTORY_COLUMNS}
                FROM reference.issuer_history
                WHERE cik = ANY(%(cik_variants)s::text[])
                ORDER BY valid_from ASC, issuer_history_id ASC
            """
        return await self._fetch_all(query, params, IssuerHistory)
