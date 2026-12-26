"""Isolated subprocess CLI runner for invoking feature ingestion CLIs in acceptance tests."""

from __future__ import annotations

import asyncio
import json
import os
import sys
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from sw.core.config import PROJECT_ROOT, Settings


@dataclass(frozen=True)
class CliResult:
    """Captured result from executing a Python module CLI subprocess."""

    args: tuple[str, ...]
    returncode: int
    stdout: str
    stderr: str

    def assert_ok(self) -> CliResult:
        assert self.returncode == 0, (
            f"CLI exited with code {self.returncode}: {' '.join(self.args)}\n"
            f"--- STDOUT ---\n{self.stdout}\n"
            f"--- STDERR ---\n{self.stderr}"
        )
        return self

    def json(self) -> Any:
        return json.loads(self.stdout)


class AcceptanceCliRunner:
    """Runs ``python -m <module> ...`` pointed at an acceptance harness's isolated DB & fakes."""

    def __init__(
        self,
        db_settings: Settings,
        *,
        raw_store_dir: Path,
        extra_env: Mapping[str, str] | None = None,
        cwd: Path = PROJECT_ROOT,
    ) -> None:
        self._db_settings = db_settings
        self._raw_store_dir = raw_store_dir
        self._extra_env: dict[str, str] = dict(extra_env or {})
        self._cwd = cwd

    def set_env(self, key: str, value: str) -> None:
        self._extra_env[key] = value

    def build_env(self, overrides: Mapping[str, str] | None = None) -> dict[str, str]:
        env = dict(os.environ)
        env.update(
            {
                "POSTGRES_HOST": self._db_settings.postgres_host,
                "POSTGRES_PORT": str(self._db_settings.postgres_port),
                "POSTGRES_DB": self._db_settings.postgres_db,
                "POSTGRES_USER": self._db_settings.postgres_user,
                "POSTGRES_PASSWORD": self._db_settings.postgres_password,
                "CLICKHOUSE_HOST": self._db_settings.clickhouse_host,
                "CLICKHOUSE_PORT": str(self._db_settings.clickhouse_port),
                "CLICKHOUSE_DB": self._db_settings.clickhouse_db,
                "CLICKHOUSE_USER": self._db_settings.clickhouse_user,
                "CLICKHOUSE_PASSWORD": self._db_settings.clickhouse_password,
                "INGESTION_RAW_STORE_DIR": str(self._raw_store_dir),
            }
        )
        env.update(self._extra_env)
        if overrides:
            env.update(overrides)
        return env

    async def run_module(
        self,
        module: str,
        *args: str,
        env: Mapping[str, str] | None = None,
        timeout_seconds: float = 60.0,
    ) -> CliResult:
        cmd = (sys.executable, "-m", module, *args)
        proc = await asyncio.create_subprocess_exec(
            *cmd,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            cwd=str(self._cwd),
            env=self.build_env(env),
        )
        try:
            stdout_b, stderr_b = await asyncio.wait_for(
                proc.communicate(),
                timeout=timeout_seconds,
            )
        except TimeoutError:
            proc.kill()
            await proc.communicate()
            raise TimeoutError(
                f"CLI timed out after {timeout_seconds}s: {' '.join(cmd)}"
            ) from None

        return CliResult(
            args=cmd,
            returncode=int(proc.returncode or 0),
            stdout=stdout_b.decode("utf-8", errors="replace"),
            stderr=stderr_b.decode("utf-8", errors="replace"),
        )
