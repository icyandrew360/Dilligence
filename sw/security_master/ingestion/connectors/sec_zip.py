"""Offline SEC EDGAR bulk submissions.zip grouping and streaming utilities."""

from __future__ import annotations

import re
import zipfile
from collections import defaultdict
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

from sw.security_master.ingestion.normalization.cik import normalize_cik

_SUBMISSIONS_MEMBER_RE = re.compile(
    r"^(?:.*/)?CIK(\d{10})(?:-submissions-(\d+))?\.json$",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class SecZipMemberGroup:
    """Grouped ZIP entry paths for one SEC CIK (primary JSON + ordered paginated archives)."""

    cik: str
    primary_member: str
    paginated_members: tuple[str, ...] = ()


@dataclass(frozen=True)
class SecZipIssuerBundle:
    """Raw bytes for one CIK extracted from submissions.zip with primary guaranteed first."""

    cik: str
    primary_bytes: bytes
    paginated_pages: tuple[tuple[str, bytes], ...] = ()


def group_submissions_zip_members(
    member_names: list[str],
    *,
    target_ciks: set[str] | None = None,
) -> list[SecZipMemberGroup]:
    """Filter and group submissions.zip entries by canonical 10-digit CIK.

    - Ignores non-matching entries and CIKs outside ``target_ciks`` (when provided).
    - Guarantees every returned group has its primary ``CIK{cik}.json`` paired with
      numerically sorted ``CIK{cik}-submissions-NNN.json`` members.
    """
    normalized_targets = (
        {normalize_cik(cik) for cik in target_ciks} if target_ciks is not None else None
    )

    primaries: dict[str, str] = {}
    paginated: dict[str, list[tuple[int, str]]] = defaultdict(list)

    for name in member_names:
        match = _SUBMISSIONS_MEMBER_RE.match(name)
        if not match:
            continue
        cik_10 = match.group(1)
        if normalized_targets is not None and cik_10 not in normalized_targets:
            continue
        page_str = match.group(2)
        if page_str is None:
            primaries[cik_10] = name
        else:
            paginated[cik_10].append((int(page_str), name))

    groups: list[SecZipMemberGroup] = []
    for cik_10 in sorted(primaries):
        pages = tuple(name for _, name in sorted(paginated.get(cik_10, ())))
        groups.append(
            SecZipMemberGroup(
                cik=cik_10,
                primary_member=primaries[cik_10],
                paginated_members=pages,
            )
        )
    return groups


def iter_submissions_zip_grouped(
    zip_path: Path | str,
    *,
    target_ciks: set[str] | None = None,
    include_paginated: bool = True,
) -> Iterator[SecZipIssuerBundle]:
    """Yield grouped per-CIK raw payloads from submissions.zip with flat memory usage."""
    with zipfile.ZipFile(zip_path, "r") as zf:
        groups = group_submissions_zip_members(zf.namelist(), target_ciks=target_ciks)
        for group in groups:
            primary_bytes = zf.read(group.primary_member)
            pages: list[tuple[str, bytes]] = []
            if include_paginated:
                for member in group.paginated_members:
                    page_name = Path(member).name
                    pages.append((page_name, zf.read(member)))
            yield SecZipIssuerBundle(
                cik=group.cik,
                primary_bytes=primary_bytes,
                paginated_pages=tuple(pages),
            )
