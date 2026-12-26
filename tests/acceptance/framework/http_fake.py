"""Reusable loopback aiohttp.web fake HTTP server for external ingestion entrypoints."""

from __future__ import annotations

import json
import re
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any, Self

from aiohttp import web

RouteHandler = Callable[[web.Request], Awaitable[web.StreamResponse]]


@dataclass(frozen=True)
class RecordedRequest:
    """Immutable audit record of a single HTTP request received by ``FakeHttpServer``."""

    method: str
    path: str
    query: dict[str, str]
    headers: dict[str, str]
    body: bytes
    status: int
    received_at: datetime = field(default_factory=lambda: datetime.now(UTC))

    def json_body(self) -> Any:
        return json.loads(self.body.decode("utf-8"))


@dataclass
class FaultRule:
    """Programmable fault injected ahead of normal route dispatch."""

    method: str
    path_pattern: re.Pattern[str]
    status: int
    body: bytes = b""
    headers: dict[str, str] = field(default_factory=dict)
    content_type: str = "application/json"
    remaining: int = 1


def conditional_bytes_response(
    request: web.Request,
    payload: bytes,
    *,
    etag: str | None = None,
    last_modified: str | None = None,
    content_type: str = "application/json",
) -> web.Response:
    """Return HTTP 304 Not Modified on matching If-None-Match, else HTTP 200 with payload."""
    headers: dict[str, str] = {}
    if etag:
        headers["ETag"] = etag
    if last_modified:
        headers["Last-Modified"] = last_modified

    req_etag = request.headers.get("If-None-Match")
    if etag and req_etag and req_etag.strip() == etag.strip():
        return web.Response(status=304, headers=headers)

    return web.Response(
        status=200,
        body=payload,
        content_type=content_type,
        headers=headers,
    )


class FakeHttpServer:
    """Local loopback HTTP server (127.0.0.1:0) with request spy and programmable fault injection.

    Designed so production ``BaseHttpConnector`` subclasses run 100% unmodified against real
    HTTP URLs, headers, ETags/304, retry/backoff (429/503), and binary downloads.
    """

    def __init__(self, *, name: str = "fake_http") -> None:
        self.name = name
        self._app = web.Application(middlewares=[self._spy_and_fault_middleware])
        self._runner: web.AppRunner | None = None
        self._site: web.TCPSite | None = None
        self._port: int | None = None
        self._faults: list[FaultRule] = []
        self.requests: list[RecordedRequest] = []
        self.unexpected_requests: list[RecordedRequest] = []

    @property
    def port(self) -> int:
        if self._port is None:
            raise RuntimeError(f"FakeHttpServer {self.name!r} has not been started")
        return self._port

    @property
    def base_url(self) -> str:
        return f"http://127.0.0.1:{self.port}"

    def add_route(self, method: str, path: str, handler: RouteHandler) -> None:
        """Register an aiohttp route handler before starting the server."""
        self._app.router.add_route(method.upper(), path, handler)

    def add_get(self, path: str, handler: RouteHandler) -> None:
        self.add_route("GET", path, handler)

    def add_post(self, path: str, handler: RouteHandler) -> None:
        self.add_route("POST", path, handler)

    def add_put(self, path: str, handler: RouteHandler) -> None:
        self.add_route("PUT", path, handler)

    def inject_fault(
        self,
        method: str,
        path_pattern: str,
        *,
        status: int,
        body: bytes | str = b"",
        headers: dict[str, str] | None = None,
        content_type: str = "application/json",
        times: int = 1,
    ) -> None:
        """Queue a transient or persistent HTTP fault matching ``(method, path_pattern)``.

        ``path_pattern`` is treated as a full-match regular expression against ``request.path``.
        """
        if times < 1:
            raise ValueError("times must be >= 1")
        raw_body = body.encode("utf-8") if isinstance(body, str) else body
        self._faults.append(
            FaultRule(
                method=method.upper(),
                path_pattern=re.compile(f"^(?:{path_pattern})$"),
                status=status,
                body=raw_body,
                headers=dict(headers or {}),
                content_type=content_type,
                remaining=times,
            )
        )

    def clear_faults(self) -> None:
        self._faults.clear()

    def clear_requests(self) -> None:
        self.requests.clear()
        self.unexpected_requests.clear()

    def matching_requests(
        self,
        *,
        method: str | None = None,
        path: str | None = None,
        path_prefix: str | None = None,
    ) -> list[RecordedRequest]:
        out: list[RecordedRequest] = []
        for req in self.requests:
            if method is not None and req.method != method.upper():
                continue
            if path is not None and req.path != path:
                continue
            if path_prefix is not None and not req.path.startswith(path_prefix):
                continue
            out.append(req)
        return out

    def request_count(
        self,
        *,
        method: str | None = None,
        path: str | None = None,
        path_prefix: str | None = None,
    ) -> int:
        return len(self.matching_requests(method=method, path=path, path_prefix=path_prefix))

    def assert_no_requests(
        self,
        *,
        method: str | None = None,
        path: str | None = None,
        path_prefix: str | None = None,
    ) -> None:
        matched = self.matching_requests(method=method, path=path, path_prefix=path_prefix)
        assert not matched, (
            f"Expected 0 requests on {self.name!r} "
            f"(method={method!r}, path={path!r}, path_prefix={path_prefix!r}), "
            f"but observed {len(matched)}: "
            f"{[(r.method, r.path, r.status) for r in matched]}"
        )

    def assert_requested(
        self,
        method: str,
        path: str,
        *,
        min_count: int = 1,
        header_present: str | None = None,
    ) -> list[RecordedRequest]:
        matched = self.matching_requests(method=method, path=path)
        assert len(matched) >= min_count, (
            f"Expected at least {min_count} {method.upper()} {path} request(s) on {self.name!r}, "
            f"saw {len(matched)}. All recorded: {[(r.method, r.path, r.status) for r in self.requests]}"
        )
        if header_present is not None:
            key = header_present.lower()
            assert all(key in r.headers and r.headers[key] for r in matched), (
                f"Expected header {header_present!r} on every {method.upper()} {path} request"
            )
        return matched

    def assert_no_unexpected_requests(self) -> None:
        assert not self.unexpected_requests, (
            f"FakeHttpServer {self.name!r} received unexpected/unregistered request(s): "
            f"{[(r.method, r.path, r.status) for r in self.unexpected_requests]}"
        )

    def _consume_matching_fault(self, method: str, path: str) -> FaultRule | None:
        for idx, rule in enumerate(self._faults):
            if rule.method == method and rule.path_pattern.match(path):
                rule.remaining -= 1
                if rule.remaining <= 0:
                    self._faults.pop(idx)
                return rule
        return None

    @web.middleware
    async def _spy_and_fault_middleware(
        self,
        request: web.Request,
        handler: RouteHandler,
    ) -> web.StreamResponse:
        body = await request.read()
        method = request.method.upper()
        path = request.path
        headers_lower = {k.lower(): v for k, v in request.headers.items()}
        query_dict = dict(request.query)

        fault = self._consume_matching_fault(method, path)
        if fault is not None:
            resp = web.Response(
                status=fault.status,
                body=fault.body,
                content_type=fault.content_type,
                headers=fault.headers,
            )
            self.requests.append(
                RecordedRequest(
                    method=method,
                    path=path,
                    query=query_dict,
                    headers=headers_lower,
                    body=body,
                    status=resp.status,
                )
            )
            return resp

        try:
            response = await handler(request)
            status_code = response.status
            self.requests.append(
                RecordedRequest(
                    method=method,
                    path=path,
                    query=query_dict,
                    headers=headers_lower,
                    body=body,
                    status=status_code,
                )
            )
            return response
        except (web.HTTPNotFound, web.HTTPMethodNotAllowed) as exc:
            unexpected_resp = web.json_response(
                {
                    "error": "unexpected_fake_server_route",
                    "server": self.name,
                    "method": method,
                    "path": path,
                    "detail": exc.reason,
                },
                status=500,
            )
            rec = RecordedRequest(
                method=method,
                path=path,
                query=query_dict,
                headers=headers_lower,
                body=body,
                status=500,
            )
            self.requests.append(rec)
            self.unexpected_requests.append(rec)
            return unexpected_resp
        except web.HTTPException as exc:
            self.requests.append(
                RecordedRequest(
                    method=method,
                    path=path,
                    query=query_dict,
                    headers=headers_lower,
                    body=body,
                    status=exc.status,
                )
            )
            raise

    async def start(self) -> Self:
        if self._runner is not None:
            return self
        self._runner = web.AppRunner(self._app, access_log=None)
        await self._runner.setup()
        self._site = web.TCPSite(self._runner, host="127.0.0.1", port=0)
        await self._site.start()
        sockets = self._site._server.sockets if self._site._server else None  # type: ignore[union-attr]
        if not sockets:
            await self.stop()
            raise RuntimeError(f"Failed to bind ephemeral port for FakeHttpServer {self.name!r}")
        self._port = int(sockets[0].getsockname()[1])
        return self

    async def stop(self) -> None:
        if self._runner is not None:
            await self._runner.cleanup()
            self._runner = None
            self._site = None
            self._port = None

    async def __aenter__(self) -> Self:
        return await self.start()

    async def __aexit__(self, *_exc: object) -> None:
        await self.stop()
