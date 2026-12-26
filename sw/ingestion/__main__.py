"""Standalone async CLI entrypoint: python -m sw.ingestion <bootstrap|sync|replay|status>."""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import sys
from datetime import date
from pathlib import Path

from sw.ingestion.config import IngestionSettings
from sw.ingestion.enums import IngestionMode
from sw.ingestion.persistence.run_repo import IngestionRunRepository
from sw.ingestion.pipeline.orchestrator import ReferenceIngestionOrchestrator
from sw.security_master.database.config import Settings
from sw.security_master.database.db.postgres import PostgresClient


def _parse_ciks(value: str | None) -> list[str] | None:
    if not value:
        return None
    parts = [item.strip() for item in value.split(",") if item.strip()]
    return parts or None


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m sw.ingestion",
        description="Idempotent SEC EDGAR + OpenFIGI reference data ingestion CLI",
    )
    parser.add_argument(
        "--log-level",
        default="INFO",
        choices=["DEBUG", "INFO", "WARNING", "ERROR"],
        help="Logging verbosity",
    )

    sub = parser.add_subparsers(dest="command", required=True)

    def _add_common_flags(p: argparse.ArgumentParser) -> None:
        p.add_argument("--ciks", default=None, help="Comma-separated CIKs to ingest (subset scope)")
        p.add_argument("--as-of", default=None, help="Observation date YYYY-MM-DD (default: today)")
        p.add_argument("--skip-openfigi", action="store_true", help="Run SEC-only without OpenFIGI")
        p.add_argument(
            "--force-reprocess",
            action="store_true",
            help="Bypass per-issuer composite fingerprint short-circuit",
        )
        p.add_argument(
            "--all-forms",
            action="store_true",
            help="Ingest all SEC form types instead of the default core corporate form allowlist",
        )
        p.add_argument(
            "--require-accepted-at",
            action="store_true",
            help=(
                "Quarantine filings missing acceptanceDateTime instead of synthesizing a "
                "conservative 23:59:59 America/New_York fallback timestamp"
            ),
        )
        p.add_argument(
            "--ensure-schema",
            action="store_true",
            help="Apply idempotent 003_ingestion_metadata.sql before executing",
        )

    p_boot = sub.add_parser(
        "bootstrap", help="Initial full or subset seed (supports submissions.zip)"
    )
    _add_common_flags(p_boot)
    p_boot.add_argument("--zip-path", type=Path, default=None, help="Local SEC submissions.zip path")
    p_boot.add_argument("--limit", type=int, default=None, help="Limit number of CIKs (subset scope)")

    p_sync = sub.add_parser("sync", help="Incremental sync using per-CIK conditional GETs")
    _add_common_flags(p_sync)
    p_sync.add_argument("--limit", type=int, default=None, help="Limit number of CIKs (subset scope)")
    p_sync.add_argument(
        "--backfill-filings",
        action="store_true",
        help="Also fetch paginated historical filings archives for already-synced issuers",
    )

    p_replay = sub.add_parser("replay", help="Offline deterministic replay from RawArtifactStore")
    _add_common_flags(p_replay)

    p_status = sub.add_parser("status", help="Display recent ingestion runs and metrics")
    p_status.add_argument("--limit", type=int, default=10, help="Number of recent runs to show")

    return parser


async def _run_async(args: argparse.Namespace) -> int:
    db_settings = Settings()
    ing_settings = IngestionSettings()
    postgres = PostgresClient(db_settings)
    await postgres.connect(wait=True)

    try:
        if args.command == "status":
            async with postgres.connection() as conn:
                runs = await IngestionRunRepository(conn).list_recent_runs(limit=args.limit)
            payload = [r.model_dump(mode="json") for r in runs]
            print(json.dumps(payload, indent=2))
            return 0

        orchestrator = ReferenceIngestionOrchestrator(postgres, ing_settings)
        try:
            if args.ensure_schema:
                await orchestrator.ensure_schema()

            as_of_date = date.fromisoformat(args.as_of) if args.as_of else date.today()
            ciks = _parse_ciks(args.ciks)

            if args.command == "bootstrap":
                run = await orchestrator.run_live(
                    mode=IngestionMode.BOOTSTRAP,
                    as_of_date=as_of_date,
                    ciks=ciks,
                    limit=args.limit,
                    zip_path=args.zip_path,
                    skip_openfigi=args.skip_openfigi,
                    force_reprocess=args.force_reprocess,
                    all_forms=args.all_forms,
                    require_accepted_at=args.require_accepted_at,
                )
            elif args.command == "sync":
                run = await orchestrator.run_live(
                    mode=IngestionMode.INCREMENTAL,
                    as_of_date=as_of_date,
                    ciks=ciks,
                    limit=args.limit,
                    skip_openfigi=args.skip_openfigi,
                    backfill_filings=args.backfill_filings,
                    force_reprocess=args.force_reprocess,
                    all_forms=args.all_forms,
                    require_accepted_at=args.require_accepted_at,
                )
            else:
                run = await orchestrator.run_replay(
                    as_of_date=as_of_date,
                    ciks=ciks,
                    skip_openfigi=args.skip_openfigi,
                    force_reprocess=args.force_reprocess,
                    all_forms=args.all_forms,
                    require_accepted_at=args.require_accepted_at,
                )
            print(json.dumps(run.model_dump(mode="json"), indent=2))
            return 0 if run.status in ("succeeded", "partial_success") else 1
        finally:
            await orchestrator.close()
    finally:
        await postgres.close()


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    logging.basicConfig(
        level=getattr(logging, args.log_level),
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    return asyncio.run(_run_async(args))


if __name__ == "__main__":
    sys.exit(main())
