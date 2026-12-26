"""Post-run snapshot absence monitor detecting previously mapped CIKs missing from full runs."""

from __future__ import annotations

from uuid import UUID

from sw.core.audit.enums import QuarantineSeverity, QuarantineStage
from sw.core.audit.models import QuarantineEvent
from sw.core.database.postgres import PostgresClient
from sw.security_master.ingestion.storage.crosswalk_repo import CrosswalkRepository


class SnapshotAbsenceMonitor:
    """Read-only check emitting INFO quarantine events for mapped CIKs absent from a snapshot."""

    def __init__(self, postgres: PostgresClient) -> None:
        self._postgres = postgres

    async def detect_absent_ciks(
        self,
        *,
        seen_ciks: set[str],
        source: str = "sec_edgar",
    ) -> list[QuarantineEvent]:
        """Compare mapped issuers against ``seen_ciks`` without auto-delisting any entity."""
        async with self._postgres.connection() as conn:
            mapped: list[tuple[str, UUID]] = await CrosswalkRepository(
                conn
            ).list_mapped_external_keys(
                source=source,
                entity_type="issuer",
            )

        absence_events: list[QuarantineEvent] = []
        for cik_10, issuer_id in mapped:
            if cik_10 not in seen_ciks:
                absence_events.append(
                    QuarantineEvent(
                        source=source,
                        entity_key=cik_10,
                        stage=QuarantineStage.MONITOR,
                        severity=QuarantineSeverity.INFO,
                        failure_code="SNAPSHOT_ABSENCE_CANDIDATE",
                        detail=(
                            f"Mapped issuer CIK {cik_10} ({issuer_id}) absent from full "
                            "company_tickers_exchange snapshot; preserved without auto-delisting"
                        ),
                        payload_json={"cik": cik_10, "issuer_id": str(issuer_id)},
                    )
                )
        return absence_events
