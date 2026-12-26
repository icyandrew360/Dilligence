"""Centralized PostgreSQL transaction-scoped advisory lock registry for Security Master.

Sharing lock-key builders here guarantees deterministic serialization across reference-data
reconciliation and corporate-action lifecycle workflows without hidden string coupling.
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import TYPE_CHECKING, Any
from uuid import UUID

from psycopg import AsyncConnection

from sw.security_master.domain.models.issuer import canonicalize_cik

if TYPE_CHECKING:
    from sw.security_master.persistence.unit_of_work import SecurityMasterUnitOfWork

GLOBAL_CA_REPLAY_LOCK_KEY = "lifecycle:replay:global"


def cik_lock_key(cik: str) -> str:
    """Return the canonical advisory lock key for an SEC CIK."""
    return f"sec_edgar:cik:{canonicalize_cik(cik)}"


def issuer_lock_key(issuer_id: UUID) -> str:
    """Return the canonical advisory lock key for an internal issuer UUID."""
    return f"lifecycle:issuer:{issuer_id}"


async def acquire_advisory_locks(conn: AsyncConnection[Any], keys: Iterable[str]) -> None:
    """Acquire transaction-scoped advisory locks in deterministic sorted order to prevent deadlocks."""
    sorted_keys = sorted(set(keys))
    if not sorted_keys:
        return
    async with conn.cursor() as cur:
        for key in sorted_keys:
            await cur.execute(
                "SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))",
                (key,),
            )


async def lock_cik(conn: AsyncConnection[Any], cik: str) -> None:
    """Acquire a transaction-scoped advisory lock for a single SEC CIK."""
    await acquire_advisory_locks(conn, (cik_lock_key(cik),))


async def lock_corporate_action_replay(conn: AsyncConnection[Any]) -> None:
    """Acquire the global advisory lock serializing atomic corporate action batch replays."""
    await acquire_advisory_locks(conn, (GLOBAL_CA_REPLAY_LOCK_KEY,))


async def lock_issuers_and_ciks(
    uow: SecurityMasterUnitOfWork,
    issuer_ids: set[UUID],
) -> None:
    """Acquire deterministic advisory locks across issuers and all their historical SEC CIKs.

    Locking every known historical CIK (canonicalized to 10-digit zero-padded form) ensures
    serialization with reference reconciliation's ``sec_edgar:cik:<cik>`` lock even when
    ``issuer_history`` has been closed or stored unpadded.
    """
    if not issuer_ids:
        return
    sorted_ids = sorted(issuer_ids, key=str)
    lock_keys: list[str] = [issuer_lock_key(iid) for iid in sorted_ids]

    for iid in sorted_ids:
        history_rows = await uow.issuers.list_issuer_history(iid)
        for row in history_rows:
            if row.cik:
                lock_keys.append(cik_lock_key(row.cik))

    await acquire_advisory_locks(uow.connection, lock_keys)
