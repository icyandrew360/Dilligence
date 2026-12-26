"""Domain-agnostic platform foundation (config, database clients, hashing, ingestion core)."""

from sw.core.config import DEFAULT_ENV_FILE, PROJECT_ROOT, Settings, get_settings
from sw.core.hashing import canonical_json_sha256

__all__ = [
    "DEFAULT_ENV_FILE",
    "PROJECT_ROOT",
    "Settings",
    "canonical_json_sha256",
    "get_settings",
]
