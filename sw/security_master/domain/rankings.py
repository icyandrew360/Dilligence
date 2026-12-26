"""Canonical deterministic primary-election ranking tables shared across domain and ingestion."""

from __future__ import annotations

from sw.security_master.domain.enums import SecurityType

# Canonical Operating MIC priority for US trading venues.
# Shared by Story 5 ingestion reconciler and Story 6 corporate-action primary re-election.
PRIMARY_MIC_RANK: dict[str, int] = {
    "XNYS": 1,
    "XNAS": 2,
    "XASE": 3,
    "ARCX": 4,
    "BATS": 5,
    "IEXG": 6,
    "OTCM": 7,
    "XOTC": 8,
}

# Canonical security-type priority for issuer primary-instrument election.
SECURITY_TYPE_PRIMARY_RANK: dict[SecurityType, int] = {
    SecurityType.COMMON_STOCK: 1,
    SecurityType.ADR: 2,
    SecurityType.ETF: 3,
    SecurityType.PREFERRED_STOCK: 4,
    SecurityType.DEBT: 5,
}

