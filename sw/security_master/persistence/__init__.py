"""Security Master PostgreSQL persistence layer: UoW, repositories, queries, locks, error mapping."""

from sw.security_master.persistence.errors import translate_pg_errors
from sw.security_master.persistence.locks import (
    GLOBAL_CA_REPLAY_LOCK_KEY,
    acquire_advisory_locks,
    cik_lock_key,
    issuer_lock_key,
    lock_cik,
    lock_corporate_action_replay,
    lock_issuers_and_ciks,
)
from sw.security_master.persistence.queries import (
    IssuerHistorySnapshotRow,
    LineageQueryGateway,
    ListingExitRow,
    ResolutionQueryGateway,
    UniverseQueryGateway,
)
from sw.security_master.persistence.repositories import (
    BaseRepository,
    CorporateActionLedgerRepository,
    FilingRepository,
    InstrumentRepository,
    IssuerRepository,
    LineageRepository,
    ListingIdentifierRepository,
    ListingRepository,
    SecurityIdentifierRepository,
    pydantic_row,
)
from sw.security_master.persistence.unit_of_work import (
    SecurityMasterUnitOfWork,
    open_read_uow,
    open_write_uow,
)

__all__ = [
    "GLOBAL_CA_REPLAY_LOCK_KEY",
    "BaseRepository",
    "CorporateActionLedgerRepository",
    "FilingRepository",
    "InstrumentRepository",
    "IssuerHistorySnapshotRow",
    "IssuerRepository",
    "LineageQueryGateway",
    "LineageRepository",
    "ListingExitRow",
    "ListingIdentifierRepository",
    "ListingRepository",
    "ResolutionQueryGateway",
    "SecurityIdentifierRepository",
    "SecurityMasterUnitOfWork",
    "UniverseQueryGateway",
    "acquire_advisory_locks",
    "cik_lock_key",
    "issuer_lock_key",
    "lock_cik",
    "lock_corporate_action_replay",
    "lock_issuers_and_ciks",
    "open_read_uow",
    "open_write_uow",
    "pydantic_row",
    "translate_pg_errors",
]
