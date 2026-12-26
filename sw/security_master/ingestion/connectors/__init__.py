"""External reference-data connectors (SEC EDGAR HTTP/ZIP and OpenFIGI)."""

from sw.security_master.ingestion.connectors.openfigi import OpenFigiConnector
from sw.security_master.ingestion.connectors.sec_edgar import SecEdgarConnector
from sw.security_master.ingestion.connectors.sec_zip import (
    SecZipIssuerBundle,
    SecZipMemberGroup,
    group_submissions_zip_members,
    iter_submissions_zip_grouped,
)

__all__ = [
    "OpenFigiConnector",
    "SecEdgarConnector",
    "SecZipIssuerBundle",
    "SecZipMemberGroup",
    "group_submissions_zip_members",
    "iter_submissions_zip_grouped",
]
