"""Security Master feature package (database infrastructure + domain models & repositories)."""

from sw.security_master.domain import SecurityMasterUnitOfWork

__all__ = ["SecurityMasterUnitOfWork"]
