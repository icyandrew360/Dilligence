"""FastAPI dependency providers organized by shared platform vs domain packages."""

from sw.api.dependencies.common import (
    AsOfDateDep,
    DatabaseDep,
    PostgresDep,
    resolve_as_of_date,
)

__all__ = [
    "AsOfDateDep",
    "DatabaseDep",
    "PostgresDep",
    "resolve_as_of_date",
]
