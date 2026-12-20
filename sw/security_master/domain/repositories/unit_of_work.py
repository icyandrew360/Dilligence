"""Transactional Unit of Work coordinating all Security Master repositories."""

from __future__ import annotations

from contextlib import AsyncExitStack
from types import TracebackType
from typing import Any, Self

from psycopg import AsyncConnection

from sw.security_master.database.db.postgres import PostgresClient
from sw.security_master.domain.repositories.filing import FilingRepository
from sw.security_master.domain.repositories.identifier import IdentifierRepository
from sw.security_master.domain.repositories.instrument import InstrumentRepository
from sw.security_master.domain.repositories.issuer import IssuerRepository
from sw.security_master.domain.repositories.lineage import LineageRepository
from sw.security_master.domain.repositories.listing import ListingRepository


class SecurityMasterUnitOfWork:
    """Async context manager exposing all repositories over one shared transaction/savepoint."""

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
        self._stack: AsyncExitStack | None = None
        self._conn: AsyncConnection[Any] | None = None

        self._issuers: IssuerRepository | None = None
        self._instruments: InstrumentRepository | None = None
        self._lineage: LineageRepository | None = None
        self._listings: ListingRepository | None = None
        self._identifiers: IdentifierRepository | None = None
        self._filings: FilingRepository | None = None

    @classmethod
    def from_connection(cls, conn: AsyncConnection[Any]) -> SecurityMasterUnitOfWork:
        """Create a Unit of Work bound to an existing AsyncConnection (uses SAVEPOINT if nested)."""
        return cls(conn=conn)

    async def __aenter__(self) -> Self:
        stack = AsyncExitStack()
        try:
            if self._postgres is not None:
                conn = await stack.enter_async_context(
                    self._postgres.connection(timeout=self._timeout)
                )
            else:
                assert self._external_conn is not None
                conn = self._external_conn

            await stack.enter_async_context(conn.transaction())
        except BaseException:
            await stack.aclose()
            raise

        self._stack = stack
        self._conn = conn
        self._issuers = IssuerRepository(conn)
        self._instruments = InstrumentRepository(conn)
        self._lineage = LineageRepository(conn)
        self._listings = ListingRepository(conn)
        self._identifiers = IdentifierRepository(conn)
        self._filings = FilingRepository(conn)
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc_val: BaseException | None,
        exc_tb: TracebackType | None,
    ) -> None:
        stack = self._stack
        self._stack = None
        self._conn = None
        self._issuers = None
        self._instruments = None
        self._lineage = None
        self._listings = None
        self._identifiers = None
        self._filings = None
        if stack is not None:
            await stack.__aexit__(exc_type, exc_val, exc_tb)

    def _require_active(self, repo: Any) -> Any:
        if repo is None:
            raise RuntimeError("SecurityMasterUnitOfWork must be entered via 'async with'")
        return repo

    @property
    def connection(self) -> AsyncConnection[Any]:
        return self._require_active(self._conn)

    def savepoint(self) -> Any:
        """Return a nested transaction/savepoint context manager on the active connection."""
        return self.connection.transaction()

    @property
    def issuers(self) -> IssuerRepository:
        return self._require_active(self._issuers)

    @property
    def instruments(self) -> InstrumentRepository:
        return self._require_active(self._instruments)

    @property
    def lineage(self) -> LineageRepository:
        return self._require_active(self._lineage)

    @property
    def listings(self) -> ListingRepository:
        return self._require_active(self._listings)

    @property
    def identifiers(self) -> IdentifierRepository:
        return self._require_active(self._identifiers)

    @property
    def filings(self) -> FilingRepository:
        return self._require_active(self._filings)
