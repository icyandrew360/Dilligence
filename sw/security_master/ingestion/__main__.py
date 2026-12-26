"""Standalone async CLI entrypoint: python -m sw.security_master.ingestion <bootstrap|sync|replay|status|ca>."""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import sys
from datetime import date
from pathlib import Path

from sw.core.audit.enums import IngestionMode
from sw.core.audit.run_repo import RunAuditRepository
from sw.core.config import Settings
from sw.core.database.postgres import PostgresClient
from sw.security_master.domain.enums import CorporateActionStatus
from sw.security_master.domain.models.corporate_action import CorporateActionApplyOptions
from sw.security_master.ingestion.config import IngestionSettings
from sw.security_master.ingestion.corporate_actions import CorporateActionReplayOrchestrator
from sw.security_master.ingestion.pipeline.orchestrator import ReferenceIngestionOrchestrator
from sw.security_master.persistence.repositories.corporate_action_ledger import (
    CorporateActionLedgerRepository,
)


def _parse_ciks(value: str | None) -> list[str] | None:
    if not value:
        return None
    parts = [item.strip() for item in value.split(",") if item.strip()]
    return parts or None


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m sw.security_master.ingestion",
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
            help="Apply idempotent 003 + 004 DDL before executing",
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

    p_ca = sub.add_parser(
        "ca",
        help="Corporate actions & lifecycle maintenance workflows (apply/replay/status)",
    )
    ca_sub = p_ca.add_subparsers(dest="ca_command", required=True)

    p_ca_apply = ca_sub.add_parser(
        "apply",
        help="Archive and chronologically apply a JSON/NDJSON/CSV corporate action bundle",
    )
    p_ca_apply.add_argument("--file", type=Path, required=True, help="Path to events file")
    p_ca_apply.add_argument("--source", default=None, help="Default source name for events")
    p_ca_apply.add_argument("--dry-run", action="store_true", help="Validate & simulate without writes")
    p_ca_apply.add_argument(
        "--atomic-batch",
        action="store_true",
        help="Apply entire batch in one all-or-nothing transaction",
    )
    p_ca_apply.add_argument(
        "--allow-historical-splice",
        action="store_true",
        help="Allow out-of-order scalar interval splicing (ticker/identifier/issuer_rename)",
    )
    p_ca_apply.add_argument(
        "--ensure-schema",
        action="store_true",
        help="Apply idempotent 003 + 004 DDL before executing",
    )

    p_ca_replay = ca_sub.add_parser(
        "replay",
        help="Offline deterministic replay from archived corporate action raw artifacts",
    )
    p_ca_replay.add_argument("--source", default=None, help="Filter archived bundles by source")
    p_ca_replay.add_argument("--from-date", default=None, help="Min effective_date (YYYY-MM-DD)")
    p_ca_replay.add_argument("--to-date", default=None, help="Max effective_date (YYYY-MM-DD)")
    p_ca_replay.add_argument("--dry-run", action="store_true", help="Simulate without writes")
    p_ca_replay.add_argument(
        "--atomic-batch",
        action="store_true",
        help="Replay in one all-or-nothing transaction",
    )
    p_ca_replay.add_argument(
        "--allow-historical-splice",
        action="store_true",
        help="Allow out-of-order scalar interval splicing",
    )
    p_ca_replay.add_argument(
        "--ensure-schema",
        action="store_true",
        help="Apply idempotent 003 + 004 DDL before executing",
    )

    p_ca_status = ca_sub.add_parser(
        "status",
        help="Display recent corporate action runs and ledger events",
    )
    p_ca_status.add_argument("--limit", type=int, default=20, help="Max runs/events to show")
    p_ca_status.add_argument(
        "--status",
        default=None,
        choices=[str(s) for s in CorporateActionStatus],
        help="Optional ledger status filter",
    )

    return parser


async def _run_async(args: argparse.Namespace) -> int:
    db_settings = Settings()
    ing_settings = IngestionSettings()
    postgres = PostgresClient(db_settings)
    await postgres.connect(wait=True)

    try:
        if args.command == "status":
            async with postgres.connection() as conn:
                runs = await RunAuditRepository(conn).list_recent_runs(limit=args.limit)
            payload = [r.model_dump(mode="json") for r in runs]
            print(json.dumps(payload, indent=2))
            return 0

        if args.command == "ca":
            ca_orch = CorporateActionReplayOrchestrator(postgres, ing_settings)
            if args.ca_command == "status":
                async with postgres.connection() as conn:
                    runs = await RunAuditRepository(conn).list_recent_runs(
                        pipeline_name=CorporateActionReplayOrchestrator.PIPELINE_NAME,
                        limit=args.limit,
                    )
                    events = await CorporateActionLedgerRepository(conn).list_events(
                        status=(
                            CorporateActionStatus(args.status) if args.status else None
                        ),
                        limit=args.limit,
                    )
                print(
                    json.dumps(
                        {
                            "runs": [r.model_dump(mode="json") for r in runs],
                            "events": [e.model_dump(mode="json") for e in events],
                        },
                        indent=2,
                    )
                )
                return 0

            if args.ensure_schema:
                await ca_orch.ensure_schema()

            ca_opts = CorporateActionApplyOptions(
                dry_run=args.dry_run,
                allow_historical_splice=args.allow_historical_splice,
            )
            if args.ca_command == "apply":
                summary = await ca_orch.apply_file(
                    args.file,
                    source=args.source,
                    mode=IngestionMode.INCREMENTAL,
                    options=ca_opts,
                    atomic_batch=args.atomic_batch,
                )
            else:
                from_dt = date.fromisoformat(args.from_date) if args.from_date else None
                to_dt = date.fromisoformat(args.to_date) if args.to_date else None
                if from_dt is not None and to_dt is not None and from_dt > to_dt:
                    raise SystemExit(
                        f"--from-date ({from_dt}) cannot be after --to-date ({to_dt})"
                    )
                summary = await ca_orch.replay_from_raw_store(
                    source=args.source,
                    from_date=from_dt,
                    to_date=to_dt,
                    options=ca_opts,
                    atomic_batch=args.atomic_batch,
                )
            print(json.dumps(summary.model_dump(mode="json"), indent=2))
            return 0 if summary.status in ("succeeded", "partial_success") else 1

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
