"""Pytest fixtures wiring tests.acceptance.framework + FastAPI app + SEC/OpenFIGI fakes."""

from __future__ import annotations

from collections.abc import AsyncIterator, Mapping
from pathlib import Path
from typing import Any

import pytest
import pytest_asyncio

from sw.api.main import create_app
from sw.core.database.postgres import PostgresClient
from sw.core.ingestion.raw_store.local import LocalRawArtifactStore
from sw.security_master.ingestion.config import IngestionSettings
from sw.security_master.ingestion.corporate_actions import CorporateActionReplayOrchestrator
from sw.security_master.ingestion.pipeline.orchestrator import ReferenceIngestionOrchestrator
from tests.acceptance.framework import (
    AcceptanceApiClient,
    AcceptanceCliRunner,
    AcceptanceHarness,
    CliResult,
    PostgresTemplateManager,
)
from tests.acceptance.framework.pytest_support import (
    install_failure_report_hook,
    make_postgres_template_fixture,
    should_keep_db_on_failure,
    test_call_failed,
)
from tests.acceptance.security_master.fakes import FakeOpenFigiServer, FakeSecEdgarServer
from tests.acceptance.security_master.world import MarketWorld

acceptance_pg_template = make_postgres_template_fixture()


@pytest.hookimpl(tryfirst=True, hookwrapper=True)
def pytest_runtest_makereport(item: Any, call: Any) -> Any:
    outcome = yield
    rep = outcome.get_result()
    install_failure_report_hook(item, call, rep)


class SecurityMasterAcceptanceEnv:
    """Feature-specific acceptance environment composing AcceptanceHarness with SEC/OpenFIGI fakes."""

    def __init__(
        self,
        *,
        harness: AcceptanceHarness,
        sec: FakeSecEdgarServer,
        openfigi: FakeOpenFigiServer,
    ) -> None:
        self.harness = harness
        self.sec = sec
        self.openfigi = openfigi
        self.world = MarketWorld()
        self._orchestrators: list[ReferenceIngestionOrchestrator] = []

    @property
    def api(self) -> AcceptanceApiClient:
        return self.harness.api

    @property
    def postgres(self) -> PostgresClient:
        return self.harness.postgres

    @property
    def cli(self) -> AcceptanceCliRunner:
        return self.harness.cli

    @property
    def raw_store_dir(self) -> Path:
        return self.harness.raw_store_dir

    @property
    def raw_store(self) -> LocalRawArtifactStore:
        return self.harness.raw_store

    def sync_world(self) -> None:
        """Publish the current MarketWorld snapshot to FakeSecEdgarServer and FakeOpenFigiServer."""
        self.world.sync_to_servers(self.sec, self.openfigi)

    def ingestion_settings(self, **overrides: Any) -> IngestionSettings:
        defaults: dict[str, Any] = {
            "ingestion_raw_store_dir": self.raw_store_dir,
            "ingestion_batch_size": 25,
            "ingestion_max_concurrency": 2,
            "ingestion_http_timeout_seconds": 10.0,
            "ingestion_max_retries": 3,
            "sec_edgar_user_agent": "DilligenceAcceptanceTest qa@dilligence.test",
            "sec_edgar_rate_limit_rps": 10.0,
            "sec_edgar_base_url": self.sec.base_url,
            "sec_edgar_files_base_url": self.sec.base_url,
            "openfigi_api_key": "acceptance-test-key",
            "openfigi_base_url": self.openfigi.v3_base_url,
            "openfigi_cache_ttl_days": 30,
        }
        defaults.update(overrides)
        return IngestionSettings(**defaults)

    def build_reference_orchestrator(
        self,
        *,
        raw_store: LocalRawArtifactStore | None = None,
        **settings_overrides: Any,
    ) -> ReferenceIngestionOrchestrator:
        settings = self.ingestion_settings(**settings_overrides)
        orch = ReferenceIngestionOrchestrator(
            self.postgres,
            settings,
            raw_store=raw_store or LocalRawArtifactStore(settings.ingestion_raw_store_dir),
        )
        self._orchestrators.append(orch)
        return orch

    def build_ca_orchestrator(
        self,
        *,
        raw_store: LocalRawArtifactStore | None = None,
        **settings_overrides: Any,
    ) -> CorporateActionReplayOrchestrator:
        settings = self.ingestion_settings(**settings_overrides)
        return CorporateActionReplayOrchestrator(
            self.postgres,
            settings,
            raw_store=raw_store or LocalRawArtifactStore(settings.ingestion_raw_store_dir),
        )

    def configure_cli_env(self) -> None:
        self.cli.set_env("SEC_EDGAR_USER_AGENT", "DilligenceAcceptanceTest qa@dilligence.test")
        self.cli.set_env("SEC_EDGAR_RATE_LIMIT_RPS", "10.0")
        self.cli.set_env("SEC_EDGAR_BASE_URL", self.sec.base_url)
        self.cli.set_env("SEC_EDGAR_FILES_BASE_URL", self.sec.base_url)
        self.cli.set_env("OPENFIGI_API_KEY", "acceptance-test-key")
        self.cli.set_env("OPENFIGI_BASE_URL", self.openfigi.v3_base_url)
        self.cli.set_env("INGESTION_MAX_RETRIES", "3")
        self.cli.set_env("INGESTION_BATCH_SIZE", "25")
        self.cli.set_env("INGESTION_MAX_CONCURRENCY", "2")

    async def run_cli(
        self,
        *args: str,
        env: Mapping[str, str] | None = None,
        timeout_seconds: float = 60.0,
    ) -> CliResult:
        return await self.cli.run_module(
            "sw.security_master.ingestion",
            *args,
            env=env,
            timeout_seconds=timeout_seconds,
        )

    def write_drop_file(self, filename: str, content: str | bytes) -> Path:
        return self.harness.write_drop_file(filename, content)

    def clone_raw_store(self, name: str = "relocated_raw_store") -> tuple[Path, LocalRawArtifactStore]:
        return self.harness.clone_raw_store(name)

    async def close_orchestrators(self) -> None:
        for orch in self._orchestrators:
            await orch.close()
        self._orchestrators.clear()


@pytest_asyncio.fixture
async def sm_env(
    acceptance_pg_template: PostgresTemplateManager,
    tmp_path: Path,
    request: pytest.FixtureRequest,
) -> AsyncIterator[SecurityMasterAcceptanceEnv]:
    """Isolated full-stack Security Master acceptance environment (DB + fakes + FastAPI + CLI)."""
    sec = FakeSecEdgarServer()
    openfigi = FakeOpenFigiServer()
    harness = AcceptanceHarness(
        template=acceptance_pg_template,
        work_dir=tmp_path,
        app_factory=create_app,
        servers={"sec": sec, "openfigi": openfigi},
        enable_clickhouse=False,
        name_hint=request.node.name,
    )
    async with harness:
        env = SecurityMasterAcceptanceEnv(harness=harness, sec=sec, openfigi=openfigi)
        env.configure_cli_env()
        try:
            yield env
            harness.assert_no_unexpected_http_requests()
        finally:
            await env.close_orchestrators()
            if should_keep_db_on_failure() and test_call_failed(request):
                harness.set_keep_db_on_exit(True)
