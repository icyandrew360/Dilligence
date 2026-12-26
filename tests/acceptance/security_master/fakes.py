"""Loopback fake HTTP servers for SEC EDGAR and OpenFIGI external ingestion entrypoints."""

from __future__ import annotations

import hashlib
import io
import json
import zipfile
from pathlib import Path
from typing import Any

from aiohttp import web

from sw.security_master.domain.models.issuer import normalize_cik
from tests.acceptance.framework.http_fake import FakeHttpServer, conditional_bytes_response


def _content_etag(raw: bytes) -> str:
    return f'"{hashlib.sha256(raw).hexdigest()[:16]}"'


class FakeSecEdgarServer(FakeHttpServer):
    """Fake SEC EDGAR HTTP server implementing real wire paths, User-Agent, ETags, and ZIP bulk."""

    def __init__(self, *, require_user_agent: bool = True) -> None:
        super().__init__(name="fake_sec_edgar")
        self._require_user_agent = require_user_agent
        self._tickers_payload: bytes = json.dumps(
            {"fields": ["cik", "name", "ticker", "exchange"], "data": []}
        ).encode("utf-8")
        self._tickers_etag: str = _content_etag(self._tickers_payload)
        self._submissions: dict[str, tuple[bytes, str]] = {}
        self._pages: dict[str, tuple[bytes, str]] = {}
        self._extra_zip_files: dict[str, bytes] = {}

        self.add_get("/files/company_tickers_exchange.json", self._handle_company_tickers)
        self.add_get(
            r"/submissions/CIK{cik:\d{10}}.json",
            self._handle_submissions,
        )
        self.add_get(
            r"/submissions/{filename:CIK\d{10}-submissions-\d+\.json}",
            self._handle_submissions_page,
        )
        self.add_get(
            "/Archives/edgar/daily-index/bulkdata/submissions.zip",
            self._handle_submissions_zip,
        )

    def set_company_tickers(
        self,
        rows: list[list[Any]],
        *,
        etag: str | None = None,
    ) -> None:
        payload = json.dumps(
            {"fields": ["cik", "name", "ticker", "exchange"], "data": rows},
            sort_keys=True,
        ).encode("utf-8")
        self._tickers_payload = payload
        self._tickers_etag = etag or _content_etag(payload)

    def set_submissions(
        self,
        cik: str,
        payload: dict[str, Any] | bytes,
        *,
        etag: str | None = None,
    ) -> None:
        cik_10 = normalize_cik(cik)
        raw = payload if isinstance(payload, bytes) else json.dumps(payload, sort_keys=True).encode("utf-8")
        self._submissions[cik_10] = (raw, etag or _content_etag(raw))

    def remove_submissions(self, cik: str) -> None:
        self._submissions.pop(normalize_cik(cik), None)

    def set_submissions_page(
        self,
        filename: str,
        payload: dict[str, Any] | bytes,
        *,
        etag: str | None = None,
    ) -> None:
        clean_name = Path(filename).name
        raw = payload if isinstance(payload, bytes) else json.dumps(payload, sort_keys=True).encode("utf-8")
        self._pages[clean_name] = (raw, etag or _content_etag(raw))

    def set_extra_zip_member(self, member_name: str, payload: bytes) -> None:
        self._extra_zip_files[member_name] = payload

    def build_submissions_zip_bytes(self) -> bytes:
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            # Write paginated files before primary files to exercise primary-first grouping.
            for page_name in sorted(self._pages):
                zf.writestr(page_name, self._pages[page_name][0])
            for cik_10 in sorted(self._submissions):
                zf.writestr(f"CIK{cik_10}.json", self._submissions[cik_10][0])
            for extra_name, extra_bytes in sorted(self._extra_zip_files.items()):
                zf.writestr(extra_name, extra_bytes)
        return buf.getvalue()

    def write_submissions_zip(self, dest_path: Path) -> Path:
        dest_path.parent.mkdir(parents=True, exist_ok=True)
        dest_path.write_bytes(self.build_submissions_zip_bytes())
        return dest_path

    def _check_user_agent(self, request: web.Request) -> web.Response | None:
        if not self._require_user_agent:
            return None
        ua = request.headers.get("User-Agent", "").strip()
        if not ua:
            return web.json_response(
                {"error": "SEC EDGAR requires a declared User-Agent header"},
                status=403,
            )
        return None

    async def _handle_company_tickers(self, request: web.Request) -> web.Response:
        if err := self._check_user_agent(request):
            return err
        return conditional_bytes_response(
            request,
            self._tickers_payload,
            etag=self._tickers_etag,
        )

    async def _handle_submissions(self, request: web.Request) -> web.Response:
        if err := self._check_user_agent(request):
            return err
        cik_10 = request.match_info["cik"]
        entry = self._submissions.get(cik_10)
        if entry is None:
            return web.json_response({"error": f"CIK {cik_10} not found"}, status=404)
        raw, etag = entry
        return conditional_bytes_response(request, raw, etag=etag)

    async def _handle_submissions_page(self, request: web.Request) -> web.Response:
        if err := self._check_user_agent(request):
            return err
        filename = request.match_info["filename"]
        entry = self._pages.get(filename)
        if entry is None:
            return web.json_response({"error": f"Submissions page {filename} not found"}, status=404)
        raw, etag = entry
        return conditional_bytes_response(request, raw, etag=etag)

    async def _handle_submissions_zip(self, request: web.Request) -> web.Response:
        if err := self._check_user_agent(request):
            return err
        return web.Response(
            status=200,
            body=self.build_submissions_zip_bytes(),
            content_type="application/zip",
        )


class FakeOpenFigiServer(FakeHttpServer):
    """Fake OpenFIGI /v3/mapping HTTP server enforcing real batch sizing and job matching."""

    def __init__(self) -> None:
        super().__init__(name="fake_openfigi")
        self._mappings: dict[tuple[str, str, str | None], dict[str, Any]] = {}
        self.add_post("/v3/mapping", self._handle_mapping)

    @property
    def v3_base_url(self) -> str:
        return f"{self.base_url}/v3"

    def register_mapping(
        self,
        id_value: str,
        data: list[dict[str, Any]],
        *,
        id_type: str = "TICKER",
        exch_code: str | None = None,
    ) -> None:
        key = (
            id_type.strip().upper(),
            id_value.strip().upper(),
            exch_code.strip().upper() if exch_code else None,
        )
        self._mappings[key] = {"data": list(data)}

    def register_warning(
        self,
        id_value: str,
        warning: str = "No identifier found.",
        *,
        id_type: str = "TICKER",
        exch_code: str | None = None,
    ) -> None:
        key = (
            id_type.strip().upper(),
            id_value.strip().upper(),
            exch_code.strip().upper() if exch_code else None,
        )
        self._mappings[key] = {"warning": warning}

    def clear_mappings(self) -> None:
        self._mappings.clear()

    async def _handle_mapping(self, request: web.Request) -> web.Response:
        raw = await request.read()
        try:
            jobs = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, ValueError):
            return web.json_response({"error": "Invalid JSON body"}, status=400)

        if not isinstance(jobs, list):
            return web.json_response({"error": "Mapping request must be a JSON array"}, status=400)

        has_key = bool(request.headers.get("X-OPENFIGI-APIKEY", "").strip())
        max_jobs = 100 if has_key else 10
        if len(jobs) > max_jobs:
            return web.json_response(
                {"error": f"Batch size {len(jobs)} exceeds OpenFIGI limit {max_jobs}"},
                status=413,
            )

        responses: list[dict[str, Any]] = []
        for job in jobs:
            if not isinstance(job, dict):
                responses.append({"error": "Invalid job item"})
                continue
            id_type = str(job.get("idType") or "TICKER").strip().upper()
            id_value = str(job.get("idValue") or "").strip().upper()
            raw_exch = job.get("exchCode")
            exch_code = str(raw_exch).strip().upper() if raw_exch else None

            resp = self._mappings.get((id_type, id_value, exch_code))
            if resp is None and exch_code is not None:
                resp = self._mappings.get((id_type, id_value, None))
            if resp is None:
                resp = {"warning": "No identifier found."}
            responses.append(resp)

        return web.Response(
            status=200,
            body=json.dumps(responses, sort_keys=True).encode("utf-8"),
            content_type="application/json",
        )
