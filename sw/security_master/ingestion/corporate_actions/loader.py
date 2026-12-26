"""Parsers for JSON, NDJSON/JSONL, and CSV historical corporate action bundles."""

from __future__ import annotations

import csv
import io
import json
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from sw.core.ingestion.enums import QuarantineSeverity, QuarantineStage
from sw.core.ingestion.models import QuarantineEvent
from sw.security_master.domain.models.corporate_action import (
    CORPORATE_ACTION_EVENT_ADAPTER,
    CorporateActionEventInput,
)


def parse_corporate_action_bytes(
    raw_bytes: bytes,
    *,
    filename: str,
    default_source: str | None = None,
) -> tuple[list[CorporateActionEventInput], list[QuarantineEvent]]:
    """Parse JSON, NDJSON/JSONL, or CSV corporate action payloads with per-row fault isolation."""
    effective_source = default_source or "corporate_actions"
    try:
        text = raw_bytes.decode("utf-8")
    except UnicodeDecodeError as exc:
        return [], [
            QuarantineEvent(
                source=effective_source,
                entity_key=filename,
                stage=QuarantineStage.PARSE,
                severity=QuarantineSeverity.ERROR,
                failure_code="CA_PARSE_ERROR",
                detail=f"File {filename} is not valid UTF-8: {exc}",
                payload_json={"filename": filename},
            )
        ]

    suffix = Path(filename).suffix.lower()

    if suffix in (".ndjson", ".jsonl"):
        raw_items = _load_ndjson_items(text, filename=filename, default_source=effective_source)
    elif suffix == ".csv":
        raw_items = _load_csv_items(text, filename=filename, default_source=effective_source)
    else:
        raw_items = _load_json_items(text, filename=filename, default_source=effective_source)

    parsed: list[CorporateActionEventInput] = []
    quarantine: list[QuarantineEvent] = []

    for row_idx, item_or_err in raw_items:
        if isinstance(item_or_err, QuarantineEvent):
            quarantine.append(item_or_err)
            continue

        item = dict(item_or_err)
        if default_source is not None and not item.get("source"):
            item["source"] = default_source

        try:
            ev = CORPORATE_ACTION_EVENT_ADAPTER.validate_python(item)
            parsed.append(ev)
        except ValidationError as exc:
            ext_id = str(item.get("external_event_id") or f"{filename}:row:{row_idx}")
            quarantine.append(
                QuarantineEvent(
                    source=str(item.get("source") or effective_source),
                    entity_key=ext_id,
                    stage=QuarantineStage.PARSE,
                    severity=QuarantineSeverity.ERROR,
                    failure_code="CA_PARSE_ERROR",
                    detail=f"Row {row_idx} failed corporate action validation: {exc}",
                    payload_json={"row_index": row_idx, "raw": item},
                )
            )
    return parsed, quarantine


def load_corporate_action_file(
    file_path: Path,
    *,
    default_source: str | None = None,
) -> tuple[bytes, list[CorporateActionEventInput], list[QuarantineEvent]]:
    """Read raw bytes from disk and parse into validated CorporateActionEventInput items."""
    raw_bytes = file_path.read_bytes()
    events, quarantine = parse_corporate_action_bytes(
        raw_bytes,
        filename=file_path.name,
        default_source=default_source,
    )
    return raw_bytes, events, quarantine


def _load_json_items(
    text: str,
    *,
    filename: str,
    default_source: str,
) -> list[tuple[int, dict[str, Any] | QuarantineEvent]]:
    try:
        data = json.loads(text)
    except ValueError as exc:
        return [
            (
                0,
                QuarantineEvent(
                    source=default_source,
                    entity_key=filename,
                    stage=QuarantineStage.PARSE,
                    severity=QuarantineSeverity.ERROR,
                    failure_code="CA_PARSE_ERROR",
                    detail=f"File {filename} contains invalid JSON: {exc}",
                    payload_json={"filename": filename},
                ),
            )
        ]

    if isinstance(data, dict) and isinstance(data.get("events"), list):
        items = data["events"]
    elif isinstance(data, list):
        items = data
    else:
        return [
            (
                0,
                QuarantineEvent(
                    source=default_source,
                    entity_key=filename,
                    stage=QuarantineStage.PARSE,
                    severity=QuarantineSeverity.ERROR,
                    failure_code="CA_PARSE_ERROR",
                    detail=f"Expected JSON array or object with 'events' list in {filename}",
                    payload_json={"filename": filename},
                ),
            )
        ]

    out: list[tuple[int, dict[str, Any] | QuarantineEvent]] = []
    for idx, item in enumerate(items):
        if not isinstance(item, dict):
            out.append(
                (
                    idx,
                    QuarantineEvent(
                        source=default_source,
                        entity_key=f"{filename}:row:{idx}",
                        stage=QuarantineStage.PARSE,
                        severity=QuarantineSeverity.ERROR,
                        failure_code="CA_PARSE_ERROR",
                        detail=f"Row {idx} is not a JSON object",
                        payload_json={"row_index": idx},
                    ),
                )
            )
        else:
            out.append((idx, item))
    return out


def _load_ndjson_items(
    text: str,
    *,
    filename: str,
    default_source: str,
) -> list[tuple[int, dict[str, Any] | QuarantineEvent]]:
    out: list[tuple[int, dict[str, Any] | QuarantineEvent]] = []
    for line_no, raw_line in enumerate(text.splitlines(), start=1):
        stripped = raw_line.strip()
        if not stripped:
            continue
        try:
            obj = json.loads(stripped)
        except ValueError as exc:
            out.append(
                (
                    line_no,
                    QuarantineEvent(
                        source=default_source,
                        entity_key=f"{filename}:line:{line_no}",
                        stage=QuarantineStage.PARSE,
                        severity=QuarantineSeverity.ERROR,
                        failure_code="CA_PARSE_ERROR",
                        detail=f"Line {line_no} invalid JSON: {exc}",
                        payload_json={"line_no": line_no, "raw_line": stripped[:500]},
                    ),
                )
            )
            continue
        if not isinstance(obj, dict):
            out.append(
                (
                    line_no,
                    QuarantineEvent(
                        source=default_source,
                        entity_key=f"{filename}:line:{line_no}",
                        stage=QuarantineStage.PARSE,
                        severity=QuarantineSeverity.ERROR,
                        failure_code="CA_PARSE_ERROR",
                        detail=f"Line {line_no} is not a JSON object",
                        payload_json={"line_no": line_no},
                    ),
                )
            )
            continue
        out.append((line_no, obj))
    return out


def _load_csv_items(
    text: str,
    *,
    filename: str,
    default_source: str,
) -> list[tuple[int, dict[str, Any] | QuarantineEvent]]:
    """Load CSV where each row either contains a 'payload_json' column or flat structured columns."""
    reader = csv.DictReader(io.StringIO(text))
    out: list[tuple[int, dict[str, Any] | QuarantineEvent]] = []
    for row_idx, row in enumerate(reader, start=1):
        if row.get(None):
            out.append(
                (
                    row_idx,
                    QuarantineEvent(
                        source=default_source,
                        entity_key=f"{filename}:row:{row_idx}",
                        stage=QuarantineStage.PARSE,
                        severity=QuarantineSeverity.ERROR,
                        failure_code="CA_PARSE_ERROR",
                        detail=(
                            f"CSV row {row_idx} has unexpected overflow columns: {row[None]!r}"
                        ),
                        payload_json={"row_index": row_idx, "overflow": row[None]},
                    ),
                )
            )
            continue

        cleaned = {k.strip(): v.strip() for k, v in row.items() if k is not None and v is not None}
        payload_col = cleaned.get("payload_json")
        if payload_col:
            try:
                obj = json.loads(payload_col)
                if not isinstance(obj, dict):
                    raise TypeError("payload_json must decode to an object")
                for env_key in (
                    "source",
                    "external_event_id",
                    "action_type",
                    "effective_date",
                    "announced_date",
                    "sequence_no",
                    "notes",
                ):
                    if cleaned.get(env_key) and env_key not in obj:
                        obj[env_key] = cleaned[env_key]
                out.append((row_idx, obj))
            except (TypeError, ValueError) as exc:
                out.append(
                    (
                        row_idx,
                        QuarantineEvent(
                            source=cleaned.get("source") or default_source,
                            entity_key=cleaned.get("external_event_id") or f"{filename}:row:{row_idx}",
                            stage=QuarantineStage.PARSE,
                            severity=QuarantineSeverity.ERROR,
                            failure_code="CA_PARSE_ERROR",
                            detail=f"CSV row {row_idx} invalid payload_json: {exc}",
                            payload_json={"row_index": row_idx, "raw": cleaned},
                        ),
                    )
                )
            continue

        # Support JSON-encoded nested fields (e.g., listing, instrument, predecessor) in CSV cells
        parsed_row: dict[str, Any] = {}
        for key, val in cleaned.items():
            if val == "" or val.lower() == "null":
                continue
            if (val.startswith("{") and val.endswith("}")) or (
                val.startswith("[") and val.endswith("]")
            ):
                try:
                    parsed_row[key] = json.loads(val)
                    continue
                except ValueError:
                    pass
            parsed_row[key] = val
        out.append((row_idx, parsed_row))
    return out
