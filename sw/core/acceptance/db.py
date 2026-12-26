"""Ephemeral isolated PostgreSQL (and optional ClickHouse) databases for acceptance tests."""

from __future__ import annotations

import logging
import os
import re
from collections.abc import AsyncIterator, Sequence
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Self
from urllib.parse import unquote, urlparse
from uuid import uuid4

import psycopg
from psycopg import sql

from sw.core.config import PROJECT_ROOT, Settings

logger = logging.getLogger(__name__)

_ACCEPTANCE_DB_PREFIX = "dilligence_acc_"
_SAFE_ACCEPTANCE_DB_RE = re.compile(r"^dilligence_acc_[a-z0-9_]{4,48}$")
_SAFE_CLICKHOUSE_DB_RE = re.compile(r"^dilligence_ts_acc_[a-z0-9_]{4,48}$")

DEFAULT_POSTGRES_INIT_DIR: Path = PROJECT_ROOT / "infra" / "postgres" / "init"
DEFAULT_CLICKHOUSE_INIT_DIR: Path = PROJECT_ROOT / "infra" / "clickhouse" / "init"


def resolve_acceptance_settings(base: Settings | None = None) -> Settings:
    """Resolve base Settings, honoring TEST_POSTGRES_DSN and TEST_POSTGRES_DB overrides."""
    settings = base or Settings()
    updates: dict[str, object] = {}

    override_dsn = os.getenv("TEST_POSTGRES_DSN")
    if override_dsn:
        parsed = urlparse(override_dsn)
        if parsed.hostname:
            updates["postgres_host"] = parsed.hostname
        if parsed.port:
            updates["postgres_port"] = parsed.port
        if parsed.username is not None:
            updates["postgres_user"] = unquote(parsed.username)
        if parsed.password is not None:
            updates["postgres_password"] = unquote(parsed.password)
        db_name = parsed.path.lstrip("/")
        if db_name:
            updates["postgres_db"] = unquote(db_name)

    override_db = os.getenv("TEST_POSTGRES_DB")
    if override_db:
        updates["postgres_db"] = override_db

    return settings.model_copy(update=updates) if updates else settings


def _assert_safe_acceptance_db_name(db_name: str) -> None:
    if not _SAFE_ACCEPTANCE_DB_RE.match(db_name):
        raise ValueError(
            f"Refusing to operate on non-acceptance PostgreSQL database name: {db_name!r}"
        )


def _maintenance_dsn(settings: Settings, maintenance_db: str) -> str:
    return settings.model_copy(update={"postgres_db": maintenance_db}).postgres_dsn


def _connect_maintenance_sync(settings: Settings) -> psycopg.Connection[object]:
    """Connect synchronously (autocommit=True) to a maintenance DB for CREATE/DROP DATABASE."""
    candidates = ["postgres"]
    if settings.postgres_db not in candidates:
        candidates.append(settings.postgres_db)

    last_exc: Exception | None = None
    for db_name in candidates:
        try:
            return psycopg.connect(_maintenance_dsn(settings, db_name), autocommit=True)
        except psycopg.OperationalError as exc:
            last_exc = exc
    assert last_exc is not None
    raise last_exc


async def _connect_maintenance_async(settings: Settings) -> psycopg.AsyncConnection[object]:
    """Connect asynchronously (autocommit=True) to a maintenance DB for CREATE/DROP DATABASE."""
    candidates = ["postgres"]
    if settings.postgres_db not in candidates:
        candidates.append(settings.postgres_db)

    last_exc: Exception | None = None
    for db_name in candidates:
        try:
            return await psycopg.AsyncConnection.connect(
                _maintenance_dsn(settings, db_name),
                autocommit=True,
            )
        except psycopg.OperationalError as exc:
            last_exc = exc
    assert last_exc is not None
    raise last_exc


def list_sql_migrations(init_dir: Path) -> list[Path]:
    """Return sorted SQL migration files inside ``init_dir``."""
    if not init_dir.exists():
        return []
    return sorted(p for p in init_dir.iterdir() if p.is_file() and p.suffix.lower() == ".sql")


class PostgresTemplateManager:
    """Session-scoped PostgreSQL template database built from infra/postgres/init/*.sql.

    Uses synchronous psycopg connections so it can safely live in a session-scoped pytest
    fixture even when pytest-asyncio uses function-scoped event loops.
    """

    def __init__(
        self,
        settings: Settings | None = None,
        *,
        init_dir: Path = DEFAULT_POSTGRES_INIT_DIR,
        extra_sql_files: Sequence[Path] = (),
    ) -> None:
        self._base_settings = resolve_acceptance_settings(settings)
        self._init_dir = init_dir
        self._extra_sql_files = tuple(extra_sql_files)
        self._template_db_name: str | None = None

    @property
    def base_settings(self) -> Settings:
        return self._base_settings

    @property
    def template_db_name(self) -> str:
        if self._template_db_name is None:
            raise RuntimeError("PostgresTemplateManager has not been created yet")
        return self._template_db_name

    def create(self) -> str:
        """Create the template database and apply all init SQL scripts once per session."""
        if self._template_db_name is not None:
            return self._template_db_name

        tpl_name = f"{_ACCEPTANCE_DB_PREFIX}tpl_{uuid4().hex[:10]}"
        _assert_safe_acceptance_db_name(tpl_name)

        with _connect_maintenance_sync(self._base_settings) as maint_conn, maint_conn.cursor() as cur:
            cur.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(tpl_name)))

        try:
            tpl_settings = self._base_settings.model_copy(update={"postgres_db": tpl_name})
            sql_files = [*list_sql_migrations(self._init_dir), *self._extra_sql_files]
            with psycopg.connect(tpl_settings.postgres_dsn, autocommit=False) as tpl_conn:
                with tpl_conn.cursor() as cur:
                    for sql_file in sql_files:
                        ddl = sql_file.read_text(encoding="utf-8")
                        if ddl.strip():
                            cur.execute(ddl)
                tpl_conn.commit()
        except BaseException:
            self._drop_db_sync(tpl_name)
            raise

        self._template_db_name = tpl_name
        return tpl_name

    def drop(self) -> None:
        """Force-drop the session template database."""
        if self._template_db_name is None:
            return
        tpl_name = self._template_db_name
        self._template_db_name = None
        self._drop_db_sync(tpl_name)

    def _drop_db_sync(self, db_name: str) -> None:
        _assert_safe_acceptance_db_name(db_name)
        try:
            with (
                _connect_maintenance_sync(self._base_settings) as maint_conn,
                maint_conn.cursor() as cur,
            ):
                cur.execute(
                    sql.SQL("DROP DATABASE IF EXISTS {} WITH (FORCE)").format(
                        sql.Identifier(db_name)
                    )
                )
        except Exception as exc:  # noqa: BLE001
            logger.warning("Failed to drop acceptance template DB %s: %s", db_name, exc)

    def __enter__(self) -> Self:
        self.create()
        return self

    def __exit__(self, *_exc: object) -> None:
        self.drop()


class EphemeralPostgresDatabase:
    """Per-test isolated PostgreSQL database cloned from ``PostgresTemplateManager``."""

    def __init__(
        self,
        template: PostgresTemplateManager,
        *,
        name_hint: str | None = None,
        keep_on_exit: bool = False,
    ) -> None:
        self._template = template
        self._name_hint = name_hint
        self.keep_on_exit = keep_on_exit
        self._db_name: str | None = None
        self._settings: Settings | None = None

    @property
    def db_name(self) -> str:
        if self._db_name is None:
            raise RuntimeError("EphemeralPostgresDatabase has not been created yet")
        return self._db_name

    @property
    def settings(self) -> Settings:
        if self._settings is None:
            raise RuntimeError("EphemeralPostgresDatabase has not been created yet")
        return self._settings

    def _generate_db_name(self) -> str:
        suffix = uuid4().hex[:10]
        if self._name_hint:
            clean = re.sub(r"[^a-z0-9]+", "_", self._name_hint.lower()).strip("_")[:18]
            if clean:
                return f"{_ACCEPTANCE_DB_PREFIX}{clean}_{suffix}"
        return f"{_ACCEPTANCE_DB_PREFIX}{suffix}"

    async def create(self) -> Settings:
        """Clone a fresh database from the session template and return its Settings."""
        if self._settings is not None:
            return self._settings

        db_name = self._generate_db_name()
        _assert_safe_acceptance_db_name(db_name)
        template_name = self._template.template_db_name

        maint_conn = await _connect_maintenance_async(self._template.base_settings)
        try:
            async with maint_conn.cursor() as cur:
                await cur.execute(
                    sql.SQL("CREATE DATABASE {} TEMPLATE {}").format(
                        sql.Identifier(db_name),
                        sql.Identifier(template_name),
                    )
                )
        finally:
            await maint_conn.close()

        self._db_name = db_name
        self._settings = self._template.base_settings.model_copy(update={"postgres_db": db_name})
        return self._settings

    async def drop(self) -> None:
        """Force-drop the ephemeral database unless ``keep_on_exit`` is True."""
        if self._db_name is None:
            return
        db_name = self._db_name
        self._db_name = None
        self._settings = None

        if self.keep_on_exit:
            logger.warning("Preserving acceptance PostgreSQL database for inspection: %s", db_name)
            return

        _assert_safe_acceptance_db_name(db_name)
        maint_conn = await _connect_maintenance_async(self._template.base_settings)
        try:
            async with maint_conn.cursor() as cur:
                await cur.execute(
                    sql.SQL("DROP DATABASE IF EXISTS {} WITH (FORCE)").format(
                        sql.Identifier(db_name)
                    )
                )
        finally:
            await maint_conn.close()

    async def __aenter__(self) -> Self:
        await self.create()
        return self

    async def __aexit__(self, *_exc: object) -> None:
        await self.drop()


@asynccontextmanager
async def ephemeral_clickhouse_database(
    settings: Settings,
    *,
    init_dir: Path = DEFAULT_CLICKHOUSE_INIT_DIR,
    keep_on_exit: bool = False,
) -> AsyncIterator[Settings]:
    """Optional ephemeral ClickHouse database lifecycle for OLAP-backed feature acceptance tests."""
    import clickhouse_connect

    db_name = f"dilligence_ts_acc_{uuid4().hex[:10]}"
    if not _SAFE_CLICKHOUSE_DB_RE.match(db_name):
        raise ValueError(f"Unsafe ClickHouse acceptance database name: {db_name!r}")

    admin = await clickhouse_connect.get_async_client(
        host=settings.clickhouse_host,
        port=settings.clickhouse_port,
        username=settings.clickhouse_user,
        password=settings.clickhouse_password,
        connect_timeout=5,
        send_receive_timeout=30,
    )
    try:
        await admin.command(f"CREATE DATABASE IF NOT EXISTS {db_name}")
        ch_settings = settings.model_copy(update={"clickhouse_db": db_name})
        db_client = await clickhouse_connect.get_async_client(
            host=ch_settings.clickhouse_host,
            port=ch_settings.clickhouse_port,
            username=ch_settings.clickhouse_user,
            password=ch_settings.clickhouse_password,
            database=db_name,
            connect_timeout=5,
            send_receive_timeout=30,
        )
        try:
            for sql_file in list_sql_migrations(init_dir):
                raw = sql_file.read_text(encoding="utf-8")
                # Skip default DB creation statement so tables initialize inside the ephemeral DB.
                for stmt in raw.split(";"):
                    cleaned = stmt.strip()
                    if not cleaned or cleaned.upper().startswith("CREATE DATABASE"):
                        continue
                    await db_client.command(cleaned)
        finally:
            await db_client.close()

        try:
            yield ch_settings
        finally:
            if keep_on_exit:
                logger.warning("Preserving acceptance ClickHouse database: %s", db_name)
            else:
                await admin.command(f"DROP DATABASE IF EXISTS {db_name}")
    finally:
        await admin.close()
