"""Shared async psycopg v3 repository helpers, row factories, and PATCH SQL builder."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from datetime import date
from typing import Any, TypeVar

from psycopg import AsyncConnection, sql
from psycopg.rows import BaseRowFactory, RowMaker, dict_row
from pydantic import BaseModel

from sw.security_master.domain.exceptions import (
    EntityNotFoundError,
    TemporalValidationError,
    translate_pg_errors,
)
from sw.security_master.domain.models.base import (
    DomainModel,
    TemporalTransitionResult,
    UpdateModel,
)

T = TypeVar("T", bound=DomainModel)
_ModelT = TypeVar("_ModelT", bound=BaseModel)


def pydantic_row(model_cls: type[_ModelT]) -> BaseRowFactory[_ModelT]:
    """Build a psycopg row_factory that validates each row into a Pydantic model."""

    def factory(cursor: Any) -> RowMaker[_ModelT]:
        make_dict = dict_row(cursor)

        def make_row(values: Sequence[Any]) -> _ModelT:
            return model_cls.model_validate(make_dict(values))

        return make_row

    return factory


def build_patch_assignments(
    payload: UpdateModel,
    allowed_columns: frozenset[str],
) -> tuple[list[sql.Composable], dict[str, Any]]:
    """Build parameterized SQL SET clauses from explicitly supplied fields on an UpdateModel."""
    unknown = payload.model_fields_set - allowed_columns
    if unknown:
        raise ValueError(f"Unsupported update fields: {sorted(unknown)}")

    assignments: list[sql.Composable] = []
    params: dict[str, Any] = {}
    for column in sorted(payload.model_fields_set):
        assignments.append(
            sql.SQL("{} = {}").format(sql.Identifier(column), sql.Placeholder(column))
        )
        params[column] = getattr(payload, column)
    return assignments, params


class BaseRepository:
    """Base async repository operating on a caller- or UoW-managed AsyncConnection."""

    def __init__(self, conn: AsyncConnection[Any]) -> None:
        self._conn = conn

    async def _fetch_one(
        self,
        query: str | sql.Composed,
        params: dict[str, Any] | Sequence[Any] | None,
        model_cls: type[T],
    ) -> T | None:
        async with (
            translate_pg_errors(),
            self._conn.cursor(row_factory=pydantic_row(model_cls)) as cur,
        ):
            await cur.execute(query, params)
            return await cur.fetchone()

    async def _fetch_all(
        self,
        query: str | sql.Composed,
        params: dict[str, Any] | Sequence[Any] | None,
        model_cls: type[T],
    ) -> list[T]:
        async with (
            translate_pg_errors(),
            self._conn.cursor(row_factory=pydantic_row(model_cls)) as cur,
        ):
            await cur.execute(query, params)
            return await cur.fetchall()

    async def _patch_by_pk(
        self,
        *,
        table: str,
        pk_column: str,
        pk_value: Any,
        columns_sql: str,
        payload: UpdateModel,
        allowed_columns: frozenset[str],
        model_cls: type[T],
        entity_label: str,
    ) -> T:
        assignments, params = build_patch_assignments(payload, allowed_columns)
        params["_pk"] = pk_value

        if not assignments:
            select_query = sql.SQL("SELECT {cols} FROM reference.{tbl} WHERE {pk} = %(_pk)s").format(
                cols=sql.SQL(columns_sql),
                tbl=sql.Identifier(table),
                pk=sql.Identifier(pk_column),
            )
            existing = await self._fetch_one(select_query, {"_pk": pk_value}, model_cls)
            if existing is None:
                raise EntityNotFoundError(f"{entity_label} {pk_value} not found")
            return existing

        update_query = sql.SQL(
            "UPDATE reference.{tbl} SET {assignments} WHERE {pk} = %(_pk)s RETURNING {cols}"
        ).format(
            tbl=sql.Identifier(table),
            assignments=sql.SQL(", ").join(assignments),
            pk=sql.Identifier(pk_column),
            cols=sql.SQL(columns_sql),
        )
        updated = await self._fetch_one(update_query, params, model_cls)
        if updated is None:
            raise EntityNotFoundError(f"{entity_label} {pk_value} not found")
        return updated

    async def _splice_interval_row(
        self,
        cur: Any,
        *,
        table: str,
        pk_column: str,
        pk_value: Any,
        columns_sql: str,
        insert_columns: tuple[str, ...],
        effective_date: date,
        requested_valid_to: date | None,
        original_valid_from: date,
        original_valid_to: date | None,
        new_row_values: Callable[[date, date | None], tuple[Any, ...]],
        tail_row_values: Callable[[date, date | None], tuple[Any, ...]],
    ) -> TemporalTransitionResult[Any]:
        """Split a locked containing interval at effective_date without leaving gaps.

        If ``requested_valid_to`` terminates before ``original_valid_to`` (or before open-ended
        ``None``), a trailing segment ``[requested_valid_to, original_valid_to)`` preserving the
        original row's attributes is inserted so historical continuity is never dropped.
        """
        if effective_date <= original_valid_from:
            raise TemporalValidationError(
                f"effective_date ({effective_date}) must be strictly after "
                f"containing valid_from ({original_valid_from}) to splice"
            )

        target_valid_to = requested_valid_to if requested_valid_to is not None else original_valid_to
        if (
            original_valid_to is not None
            and target_valid_to is not None
            and target_valid_to > original_valid_to
        ):
            raise TemporalValidationError(
                f"splice valid_to ({target_valid_to}) cannot exceed containing "
                f"interval valid_to ({original_valid_to})"
            )
        if target_valid_to is not None and effective_date >= target_valid_to:
            raise TemporalValidationError(
                f"effective_date ({effective_date}) must be strictly before "
                f"valid_to ({target_valid_to}) to splice"
            )

        update_sql = sql.SQL(
            "UPDATE reference.{tbl} SET valid_to = %s WHERE {pk} = %s RETURNING {cols}"
        ).format(
            tbl=sql.Identifier(table),
            pk=sql.Identifier(pk_column),
            cols=sql.SQL(columns_sql),
        )
        await cur.execute(update_sql, (effective_date, pk_value))
        closed = await cur.fetchone()

        placeholders = sql.SQL(", ").join(sql.Placeholder() for _ in insert_columns)
        col_idents = sql.SQL(", ").join(sql.Identifier(c) for c in insert_columns)
        insert_sql = sql.SQL(
            "INSERT INTO reference.{tbl} ({cols}) VALUES ({vals}) RETURNING {ret}"
        ).format(
            tbl=sql.Identifier(table),
            cols=col_idents,
            vals=placeholders,
            ret=sql.SQL(columns_sql),
        )
        await cur.execute(insert_sql, new_row_values(effective_date, target_valid_to))
        opened = await cur.fetchone()
        assert opened is not None

        has_tail = target_valid_to is not None and (
            original_valid_to is None or target_valid_to < original_valid_to
        )
        if has_tail:
            assert target_valid_to is not None
            await cur.execute(insert_sql, tail_row_values(target_valid_to, original_valid_to))

        return TemporalTransitionResult(closed=closed, opened=opened, changed=True)
