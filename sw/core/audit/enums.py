"""Enum definitions for batch/pipeline execution runs and quarantine audit records."""

from __future__ import annotations

from enum import StrEnum


class IngestionMode(StrEnum):
    BOOTSTRAP = "bootstrap"
    INCREMENTAL = "incremental"
    REPLAY = "replay"


class IngestionScope(StrEnum):
    FULL = "full"
    SUBSET = "subset"


class RunStatus(StrEnum):
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    PARTIAL_SUCCESS = "partial_success"
    FAILED = "failed"


class QuarantineStage(StrEnum):
    FETCH = "fetch"
    PARSE = "parse"
    RESOLVE = "resolve"
    PERSIST = "persist"
    MONITOR = "monitor"


class QuarantineSeverity(StrEnum):
    ERROR = "error"
    WARNING = "warning"
    INFO = "info"
