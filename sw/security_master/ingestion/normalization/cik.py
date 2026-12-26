"""Canonical 10-digit zero-padded SEC CIK normalization and validation."""

from __future__ import annotations


def normalize_cik(value: str | int) -> str:
    """Normalize an SEC CIK (int or string) to a canonical 10-digit zero-padded string."""
    if isinstance(value, bool):
        raise TypeError(f"Invalid CIK value: {value!r}")
    if isinstance(value, int):
        if value < 0 or value > 9_999_999_999:
            raise ValueError(f"CIK integer out of 10-digit range: {value}")
        return f"{value:010d}"

    cleaned = value.strip()
    if cleaned.upper().startswith("CIK"):
        cleaned = cleaned[3:].strip()
    if not cleaned or not cleaned.isascii() or not cleaned.isdigit() or len(cleaned) > 10:
        raise ValueError(f"Invalid SEC CIK: {value!r}")
    return cleaned.zfill(10)
