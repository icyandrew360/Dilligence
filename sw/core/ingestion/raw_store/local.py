"""Content-addressed gzipped local filesystem implementation of RawArtifactStore."""

from __future__ import annotations

import gzip
import hashlib
import os
import tempfile
from pathlib import Path, PurePosixPath
from urllib.parse import unquote, urlparse

from sw.core.ingestion.raw_store.base import StoredArtifact

_LOCAL_URI_SCHEME = "local://"


def _sanitize_segment(value: str) -> str:
    cleaned = "".join(
        ch if (ch.isalnum() or ch in ("-", "_", ".")) else "_" for ch in value.strip()
    )
    if not cleaned or cleaned in (".", ".."):
        raise ValueError(f"Invalid path segment: {value!r}")
    return cleaned


class LocalRawArtifactStore:
    """Content-addressed ``.json.gz`` local store with atomic writes and portable URIs."""

    def __init__(self, root_dir: Path | str) -> None:
        self._root = Path(root_dir).resolve()

    @property
    def root_dir(self) -> Path:
        return self._root

    def _relative_key(self, source: str, artifact_type: str, content_sha256: str) -> PurePosixPath:
        src = _sanitize_segment(source)
        atype = _sanitize_segment(artifact_type)
        prefix = content_sha256[:2]
        return PurePosixPath(src, atype, prefix, f"{content_sha256}.json.gz")

    def _resolve_relative_key(self, rel_key: str) -> Path:
        clean_rel = rel_key.lstrip("/")
        candidate = (self._root / Path(*PurePosixPath(clean_rel).parts)).resolve()
        try:
            candidate.relative_to(self._root)
        except ValueError as exc:
            raise ValueError(f"Artifact URI escapes raw store root: {rel_key!r}") from exc
        return candidate

    def _uri_to_path(self, storage_uri: str) -> Path:
        if storage_uri.startswith(_LOCAL_URI_SCHEME):
            return self._resolve_relative_key(storage_uri[len(_LOCAL_URI_SCHEME) :])
        if storage_uri.startswith("file://"):
            parsed = urlparse(storage_uri)
            return Path(unquote(parsed.path))
        path = Path(storage_uri)
        if not path.is_absolute():
            return self._resolve_relative_key(storage_uri)
        return path

    def put(self, source: str, artifact_type: str, payload: bytes) -> StoredArtifact:
        digest = hashlib.sha256(payload).hexdigest()
        rel_key = self._relative_key(source, artifact_type, digest)
        target = self._resolve_relative_key(rel_key.as_posix())
        target.parent.mkdir(parents=True, exist_ok=True)

        if not target.exists():
            compressed = gzip.compress(payload, compresslevel=6, mtime=0)
            fd, tmp_name = tempfile.mkstemp(dir=target.parent, prefix=".tmp_", suffix=".gz")
            try:
                with os.fdopen(fd, "wb") as handle:
                    handle.write(compressed)
                os.replace(tmp_name, target)
            except BaseException:
                if os.path.exists(tmp_name):
                    os.unlink(tmp_name)
                raise

        return StoredArtifact(
            storage_uri=f"{_LOCAL_URI_SCHEME}{rel_key.as_posix()}",
            content_sha256=digest,
            byte_size=len(payload),
        )

    def get(self, storage_uri: str) -> bytes:
        path = self._uri_to_path(storage_uri)
        with gzip.open(path, "rb") as handle:
            return handle.read()

    def exists(self, storage_uri: str) -> bool:
        return self._uri_to_path(storage_uri).exists()
