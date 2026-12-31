"""Transactional Unit of Work coordinating all Security Master repositories and query gateways."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import AsyncExitStack, asynccontextmanager
from types import TracebackType
from typing import Any, Self

from psycopg import AsyncConnection, sql
from psycopg.pq import TransactionStatus

from sw.core.database.postgres import PostgresClient
from sw.security_master.persistence.queries.lineage import LineageQueryGateway
from sw.security_master.persistence.queries.resolution import ResolutionQueryGateway
from sw.security_master.persistence.queries.universe import UniverseQueryGateway
from sw.security_master.persistence.repositories.corporate_action_ledger import (
    CorporateActionLedgerRepository,
)
from sw.security_master.persistence.repositories.filing import FilingRepository
from sw.security_master.persistence.repositories.instrument import InstrumentRepository
from sw.security_master.persistence.repositories.issuer import IssuerRepository
from sw.security_master.persistence.repositories.lineage import LineageRepository
from sw.security_master.persistence.repositories.listing import ListingRepository
from sw.security_master.persistence.repositories.listing_identifier import (
    ListingIdentifierRepository,
)
from sw.security_master.persistence.repositories.security_identifier import (
    SecurityIdentifierRepository,
)


def _transaction_mode_sql(*, read_only: bool, repeatable_read: bool) -> str | None:
    if read_only and repeatable_read:
        return "SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY"
    if read_only:
        return "SET TRANSACTION READ ONLY"
    if repeatable_read:
        return "SET TRANSACTION ISOLATION LEVEL REPEATABLE READ"
    return None


class SecurityMasterUnitOfWork:
    """Async context manager exposing all repositories & query gateways over one transaction."""

    def __init__(
        self,
        postgres: PostgresClient | None = None,
        *,
        conn: AsyncConnection[Any] | None = None,
        timeout: float = 5.0,
        read_only: bool = False,
        repeatable_read: bool = False,
        statement_timeout_ms: int | None = None,
    ) -> None:
        if (postgres is None) == (conn is None):
            raise ValueError("Provide exactly one of 'postgres' or 'conn'")
        self._postgres = postgres
        self._external_conn = conn
        self._timeout = timeout
        self._read_only = read_only
        self._repeatable_read = repeatable_read
        self._statement_timeout_ms = statement_timeout_ms
        self._stack: AsyncExitStack | None = None
        self._conn: AsyncConnection[Any] | None = None

        self._issuers: IssuerRepository | None = None
        self._instruments: InstrumentRepository | None = None
        self._lineage: LineageRepository | None = None
        self._listings: ListingRepository | None = None
        self._security_identifiers: SecurityIdentifierRepository | None = None
        self._listing_identifiers: ListingIdentifierRepository | None = None
        self._filings: FilingRepository | None = None
        self._corporate_actions: CorporateActionLedgerRepository | None = None
        self._resolution_queries: ResolutionQueryGateway | None = None
        self._universe_queries: UniverseQueryGateway | None = None
        self._lineage_queries: LineageQueryGateway | None = None

    @classmethod
    def from_connection(
        cls,
        conn: AsyncConnection[Any],
        *,
        read_only: bool = False,
        repeatable_read: bool = False,
        statement_timeout_ms: int | None = None,
    ) -> SecurityMasterUnitOfWork:
        """Create a Unit of Work bound to an existing AsyncConnection (uses SAVEPOINT if nested)."""
        return cls(
            conn=conn,
            read_only=read_only,
            repeatable_read=repeatable_read,
            statement_timeout_ms=statement_timeout_ms,
        )

    async def __aenter__(self) -> Self:
        stack = AsyncExitStack()
        try:
            if self._postgres is not None:
                conn = await stack.enter_async_context(
                    self._postgres.connection(timeout=self._timeout)
                )
                is_top_level = True
                timeout_ms = (
                    self._postgres.statement_timeout_ms
                    if self._statement_timeout_ms is None
                    else self._statement_timeout_ms
                )
            else:
                assert self._external_conn is not None
                conn = self._external_conn
                is_top_level = conn.info.transaction_status == TransactionStatus.IDLE
                timeout_ms = self._statement_timeout_ms

            await stack.enter_async_context(conn.transaction())

            tx_mode_sql = _transaction_mode_sql(
                read_only=self._read_only,
                repeatable_read=self._repeatable_read,
            )
            if (is_top_level and tx_mode_sql is not None) or (
                timeout_ms is not None and timeout_ms > 0
            ):
                async with conn.cursor() as cur:
                    if is_top_level and tx_mode_sql is not None:
                        await cur.execute(tx_mode_sql)
                    if timeout_ms is not None and timeout_ms > 0:
                        await cur.execute(
                            sql.SQL("SET LOCAL statement_timeout = {}").format(
                                sql.Literal(timeout_ms)
                            )
                        )
        except BaseException:
            await stack.aclose()
            raise

        self._stack = stack
        self._conn = conn
        self._issuers = IssuerRepository(conn)
        self._instruments = InstrumentRepository(conn)
        self._lineage = LineageRepository(conn)
        self._listings = ListingRepository(conn)
        self._security_identifiers = SecurityIdentifierRepository(conn)
        self._listing_identifiers = ListingIdentifierRepository(conn)
        self._filings = FilingRepository(conn)
        self._corporate_actions = CorporateActionLedgerRepository(conn)
        self._resolution_queries = ResolutionQueryGateway(conn)
        self._universe_queries = UniverseQueryGateway(conn)
        self._lineage_queries = LineageQueryGateway(conn)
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
        self._security_identifiers = None
        self._listing_identifiers = None
        self._filings = None
        self._corporate_actions = None
        self._resolution_queries = None
        self._universe_queries = None
        self._lineage_queries = None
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
    def security_identifiers(self) -> SecurityIdentifierRepository:
        return self._require_active(self._security_identifiers)

    @property
    def listing_identifiers(self) -> ListingIdentifierRepository:
        return self._require_active(self._listing_identifiers)

    @property
    def filings(self) -> FilingRepository:
        return self._require_active(self._filings)

    @property
    def corporate_actions(self) -> CorporateActionLedgerRepository:
        return self._require_active(self._corporate_actions)

    @property
    def resolution_queries(self) -> ResolutionQueryGateway:
        return self._require_active(self._resolution_queries)

    @property
    def universe_queries(self) -> UniverseQueryGateway:
        return self._require_active(self._universe_queries)

    @property
    def lineage_queries(self) -> LineageQueryGateway:
        return self._require_active(self._lineage_queries)


@asynccontextmanager
async def open_read_uow(
    *,
    postgres: PostgresClient | None = None,
    uow: SecurityMasterUnitOfWork | None = None,
    conn: Any | None = None,
    timeout: float = 5.0,
    repeatable_read: bool = True,
    statement_timeout_ms: int | None = None,
) -> AsyncIterator[SecurityMasterUnitOfWork]:
    """Yield an active read-only SecurityMasterUnitOfWork from a pool, UoW, or connection."""
    if uow is not None:
        yield uow
        return
    if conn is not None:
        async with SecurityMasterUnitOfWork.from_connection(
            conn,
            read_only=True,
            repeatable_read=repeatable_read,
            statement_timeout_ms=statement_timeout_ms,
        ) as unit:
            yield unit
        return
    if postgres is None:
        raise ValueError("Provide exactly one of 'postgres', 'uow', or 'conn'")
    async with SecurityMasterUnitOfWork(
        postgres,
        timeout=timeout,
        read_only=True,
        repeatable_read=repeatable_read,
        statement_timeout_ms=statement_timeout_ms,
    ) as unit:
        yield unit


@asynccontextmanager
async def open_write_uow(
    *,
    postgres: PostgresClient | None = None,
    uow: SecurityMasterUnitOfWork | None = None,
    conn: Any | None = None,
    timeout: float = 5.0,
    statement_timeout_ms: int | None = None,
) -> AsyncIterator[SecurityMasterUnitOfWork]:
    """Yield an active read-write SecurityMasterUnitOfWork from a pool, UoW, or connection."""
    if uow is not None:
        yield uow
        return
    if conn is not None:
        async with SecurityMasterUnitOfWork.from_connection(
            conn,
            statement_timeout_ms=statement_timeout_ms,
        ) as unit:
            yield unit
        return
    if postgres is None:
        raise ValueError("Provide exactly one of 'postgres', 'uow', or 'conn'")
    async with SecurityMasterUnitOfWork(
        postgres,
        timeout=timeout,
        statement_timeout_ms=statement_timeout_ms,
    ) as unit:
        yield unit
