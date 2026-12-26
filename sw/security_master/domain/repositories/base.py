"""Shared async psycopg v3 repository helpers, row factories, and PATCH SQL builder."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any, TypeVar

from psycopg import AsyncConnection, sql
from psycopg.rows import BaseRowFactory, RowMaker, dict_row
from pydantic import BaseModel

from sw.security_master.domain.exceptions import EntityNotFoundError, translate_pg_errors
from sw.security_master.domain.models.base import DomainModel, UpdateModel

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
