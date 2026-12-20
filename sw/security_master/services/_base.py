"""Shared connection/session management helpers for Security Master read services."""

from __future__ import annotations

from collections.abc import AsyncIterator, Sequence
from contextlib import asynccontextmanager
from typing import Any, Self, TypeVar

from psycopg import AsyncConnection, sql

from sw.security_master.database.db.postgres import PostgresClient
from sw.security_master.domain.exceptions import translate_pg_errors
from sw.security_master.domain.models.base import DomainModel
from sw.security_master.domain.repositories.base import pydantic_row
from sw.security_master.domain.repositories.unit_of_work import SecurityMasterUnitOfWork

T = TypeVar("T", bound=DomainModel)


class BaseReadService:
    """Base async service supporting pooled PostgresClient or an existing AsyncConnection."""

    def __init__(
        self,
        postgres: PostgresClient | None = None,
        *,
        conn: AsyncConnection[Any] | None = None,
        timeout: float = 5.0,
    ) -> None:
        if (postgres is None) == (conn is None):
            raise ValueError("Provide exactly one of 'postgres' or 'conn'")
        self._postgres = postgres
        self._external_conn = conn
        self._timeout = timeout

    @classmethod
    def from_connection(cls, conn: AsyncConnection[Any]) -> Self:
        """Bind the service to an existing caller-managed AsyncConnection."""
        return cls(conn=conn)

    @classmethod
    def from_uow(cls, uow: SecurityMasterUnitOfWork) -> Self:
        """Bind the service to the active connection of a SecurityMasterUnitOfWork."""
        return cls(conn=uow.connection)

    @asynccontextmanager
    async def _connection(
        self,
        *,
        repeatable_read: bool = False,
    ) -> AsyncIterator[AsyncConnection[Any]]:
        """Yield an AsyncConnection, opening a READ ONLY transaction when pool-backed."""
        if self._external_conn is not None:
            yield self._external_conn
            return

        assert self._postgres is not None
        async with (
            self._postgres.connection(timeout=self._timeout) as conn,
            conn.transaction(),
        ):
            async with conn.cursor() as cur:
                if repeatable_read:
                    await cur.execute(
                        "SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY"
                    )
                else:
                    await cur.execute("SET TRANSACTION READ ONLY")
            yield conn

    async def _fetch_one(
        self,
        conn: AsyncConnection[Any],
        query: str | sql.Composed,
        params: dict[str, Any] | Sequence[Any] | None,
        model_cls: type[T],
    ) -> T | None:
        async with (
            translate_pg_errors(),
            conn.cursor(row_factory=pydantic_row(model_cls)) as cur,
        ):
            await cur.execute(query, params)
            return await cur.fetchone()

    async def _fetch_all(
        self,
        conn: AsyncConnection[Any],
        query: str | sql.Composed,
        params: dict[str, Any] | Sequence[Any] | None,
        model_cls: type[T],
    ) -> list[T]:
        async with (
            translate_pg_errors(),
            conn.cursor(row_factory=pydantic_row(model_cls)) as cur,
        ):
            await cur.execute(query, params)
            return await cur.fetchall()
