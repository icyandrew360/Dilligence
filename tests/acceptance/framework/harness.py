"""Composable domain-agnostic AcceptanceHarness tying DB, raw store, fakes, API, and CLI."""

from __future__ import annotations

import shutil
from collections.abc import Callable, Mapping
from contextlib import AsyncExitStack
from pathlib import Path
from typing import Any, Self

from sw.core.config import Settings
from sw.core.database.manager import DatabaseManager
from sw.core.database.postgres import PostgresClient
from sw.core.ingestion.raw_store.local import LocalRawArtifactStore
from tests.acceptance.framework.api_client import AcceptanceApiClient, ApiTransportMode
from tests.acceptance.framework.cli import AcceptanceCliRunner
from tests.acceptance.framework.db import (
    EphemeralPostgresDatabase,
    PostgresTemplateManager,
    ephemeral_clickhouse_database,
)
from tests.acceptance.framework.http_fake import FakeHttpServer


class AcceptanceHarness:
    """Reusable full-stack acceptance environment for any overarching platform feature.

    Manages:
    - Ephemeral isolated PostgreSQL DB (cloned from session template) + optional ClickHouse DB
    - Dedicated worker ``PostgresClient`` pool (independent from the API pool)
    - Isolated ``LocalRawArtifactStore`` + file-drop directory
    - Registered local loopback ``FakeHttpServer`` instances
    - ``AcceptanceApiClient`` running the real FastAPI app against the ephemeral DB
    - ``AcceptanceCliRunner`` pre-configured with isolated DB, raw store, and fake server env vars
    """

    def __init__(
        self,
        *,
        template: PostgresTemplateManager,
        work_dir: Path,
        app_factory: Callable[[DatabaseManager], Any],
        servers: Mapping[str, FakeHttpServer] | None = None,
        enable_clickhouse: bool = False,
        api_transport: ApiTransportMode | None = None,
        name_hint: str | None = None,
        keep_db_on_exit: bool = False,
    ) -> None:
        self._template = template
        self._work_dir = work_dir
        self._app_factory = app_factory
        self._servers: dict[str, FakeHttpServer] = dict(servers or {})
        self._enable_clickhouse = enable_clickhouse
        self._api_transport = api_transport
        self._name_hint = name_hint
        self._keep_db_on_exit = keep_db_on_exit

        self._stack: AsyncExitStack | None = None
        self._ephemeral_pg: EphemeralPostgresDatabase | None = None
        self._db_settings: Settings | None = None
        self._postgres: PostgresClient | None = None
        self._api: AcceptanceApiClient | None = None
        self._cli: AcceptanceCliRunner | None = None

        self.raw_store_dir: Path = work_dir / "raw_store"
        self.drop_dir: Path = work_dir / "drops"
        self.raw_store: LocalRawArtifactStore = LocalRawArtifactStore(self.raw_store_dir)

    @property
    def db_settings(self) -> Settings:
        if self._db_settings is None:
            raise RuntimeError("AcceptanceHarness has not been started")
        return self._db_settings

    @property
    def postgres(self) -> PostgresClient:
        if self._postgres is None:
            raise RuntimeError("AcceptanceHarness has not been started")
        return self._postgres

    @property
    def api(self) -> AcceptanceApiClient:
        if self._api is None:
            raise RuntimeError("AcceptanceHarness has not been started")
        return self._api

    @property
    def cli(self) -> AcceptanceCliRunner:
        if self._cli is None:
            raise RuntimeError("AcceptanceHarness has not been started")
        return self._cli

    @property
    def servers(self) -> dict[str, FakeHttpServer]:
        return self._servers

    def set_keep_db_on_exit(self, keep: bool) -> None:
        """Toggle preserving the ephemeral DB on teardown (e.g., on test failure)."""
        self._keep_db_on_exit = keep
        if self._ephemeral_pg is not None:
            self._ephemeral_pg.keep_on_exit = keep

    async def start(self) -> Self:
        if self._stack is not None:
            return self

        self.raw_store_dir.mkdir(parents=True, exist_ok=True)
        self.drop_dir.mkdir(parents=True, exist_ok=True)

        stack = AsyncExitStack()
        try:
            ephemeral_pg = EphemeralPostgresDatabase(
                self._template,
                name_hint=self._name_hint,
                keep_on_exit=self._keep_db_on_exit,
            )
            await stack.enter_async_context(ephemeral_pg)
            self._ephemeral_pg = ephemeral_pg
            effective_settings = ephemeral_pg.settings

            if self._enable_clickhouse:
                effective_settings = await stack.enter_async_context(
                    ephemeral_clickhouse_database(
                        effective_settings,
                        keep_on_exit=self._keep_db_on_exit,
                    )
                )

            self._db_settings = effective_settings

            for server in self._servers.values():
                await stack.enter_async_context(server)

            worker_pg = PostgresClient(effective_settings)
            await worker_pg.connect(wait=True)
            stack.push_async_callback(worker_pg.close)
            self._postgres = worker_pg

            api_client = AcceptanceApiClient(
                self._app_factory,
                effective_settings,
                transport=self._api_transport,
            )
            await stack.enter_async_context(api_client)
            self._api = api_client

            self._cli = AcceptanceCliRunner(
                effective_settings,
                raw_store_dir=self.raw_store_dir,
            )
            self._stack = stack
            return self
        except BaseException:
            await stack.aclose()
            raise

    async def close(self) -> None:
        if self._stack is not None:
            stack = self._stack
            self._stack = None
            await stack.aclose()
        self._api = None
        self._postgres = None
        self._cli = None
        self._db_settings = None
        self._ephemeral_pg = None

    async def __aenter__(self) -> Self:
        return await self.start()

    async def __aexit__(self, *_exc: object) -> None:
        await self.close()

    def write_drop_file(self, filename: str, content: str | bytes) -> Path:
        """Write an external batch drop file (e.g., NDJSON, CSV, JSON, ZIP) to ``drop_dir``."""
        target = self.drop_dir / filename
        target.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(content, bytes):
            target.write_bytes(content)
        else:
            target.write_text(content, encoding="utf-8")
        return target

    def clone_raw_store(self, name: str = "relocated_raw_store") -> tuple[Path, LocalRawArtifactStore]:
        """Copy the current raw artifact store to a new directory to verify portable replay URIs."""
        dest = self._work_dir / name
        if dest.exists():
            shutil.rmtree(dest)
        shutil.copytree(self.raw_store_dir, dest)
        return dest, LocalRawArtifactStore(dest)

    def assert_no_unexpected_http_requests(self) -> None:
        """Assert that no registered FakeHttpServer received an unregistered route."""
        for server in self._servers.values():
            server.assert_no_unexpected_requests()
