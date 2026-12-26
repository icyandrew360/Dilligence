"""UI-facing FastAPI boundary client with ASGI lifespan and optional loopback HTTP modes."""

from __future__ import annotations

import asyncio
import contextlib
import os
import socket
from collections.abc import Callable
from contextlib import AbstractAsyncContextManager
from typing import Any, Literal, Self

import httpx

from sw.core.config import Settings
from sw.core.database.manager import DatabaseManager

ApiTransportMode = Literal["asgi", "http"]

PROBLEM_MEDIA_TYPE = "application/problem+json"
ERROR_URN_PREFIX = "urn:dilligence:error:"
REQUEST_URN_PREFIX = "urn:dilligence:request:"


def _format_response_diagnostics(resp: httpx.Response) -> str:
    req = resp.request
    req_id = resp.headers.get("x-request-id", "<missing>")
    body_preview = resp.text[:1000]
    return (
        f"{req.method} {req.url} -> HTTP {resp.status_code} "
        f"[X-Request-ID={req_id}]\nBody: {body_preview}"
    )


class AcceptanceApiClient:
    """Drives the real FastAPI app (middleware, RFC 9457 handlers, real DB pool) as a UI would.

    Accepts ``app_factory(DatabaseManager) -> FastAPI`` so ``sw.core.acceptance`` remains strictly
    decoupled from ``sw.api`` and domain packages.
    """

    def __init__(
        self,
        app_factory: Callable[[DatabaseManager], Any],
        db_settings: Settings,
        *,
        transport: ApiTransportMode | None = None,
    ) -> None:
        env_mode = os.getenv("ACCEPTANCE_API_TRANSPORT", "asgi").strip().lower()
        selected: ApiTransportMode = (
            transport
            if transport is not None
            else ("http" if env_mode == "http" else "asgi")
        )
        self._app_factory = app_factory
        self._db_settings = db_settings
        self._transport_mode: ApiTransportMode = selected

        self._db: DatabaseManager | None = None
        self._app: Any = None
        self._lifespan_cm: AbstractAsyncContextManager[Any] | None = None
        self._client: httpx.AsyncClient | None = None
        self._uvicorn_server: Any = None
        self._uvicorn_task: asyncio.Task[None] | None = None
        self._base_url: str = "http://acceptance.test"

    @property
    def app(self) -> Any:
        if self._app is None:
            raise RuntimeError("AcceptanceApiClient has not been started")
        return self._app

    @property
    def base_url(self) -> str:
        return self._base_url

    @property
    def client(self) -> httpx.AsyncClient:
        if self._client is None:
            raise RuntimeError("AcceptanceApiClient has not been started")
        return self._client

    async def start(self) -> Self:
        if self._client is not None:
            return self

        self._db = DatabaseManager(self._db_settings)
        self._app = self._app_factory(self._db)

        if self._transport_mode == "http":
            await self._start_uvicorn()
        else:
            self._lifespan_cm = self._app.router.lifespan_context(self._app)
            await self._lifespan_cm.__aenter__()
            self._base_url = "http://acceptance.test"
            self._client = httpx.AsyncClient(
                transport=httpx.ASGITransport(app=self._app),
                base_url=self._base_url,
            )
        return self

    async def _start_uvicorn(self) -> None:
        import uvicorn

        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        sock.bind(("127.0.0.1", 0))
        sock.listen(128)
        port = int(sock.getsockname()[1])

        config = uvicorn.Config(
            self._app,
            host="127.0.0.1",
            port=port,
            log_level="warning",
            access_log=False,
        )
        server = uvicorn.Server(config)
        server.install_signal_handlers = lambda: None  # type: ignore[method-assign]
        task = asyncio.create_task(server.serve(sockets=[sock]))

        for _ in range(200):
            if server.started:
                break
            if task.done():
                exc = task.exception()
                raise RuntimeError(f"Acceptance Uvicorn server failed to start: {exc}") from exc
            await asyncio.sleep(0.025)
        else:
            server.should_exit = True
            await task
            raise TimeoutError("Timed out waiting for Acceptance Uvicorn server to start")

        self._uvicorn_server = server
        self._uvicorn_task = task
        self._base_url = f"http://127.0.0.1:{port}"
        self._client = httpx.AsyncClient(base_url=self._base_url, timeout=30.0)

    async def close(self) -> None:
        if self._client is not None:
            await self._client.aclose()
            self._client = None

        if self._uvicorn_server is not None and self._uvicorn_task is not None:
            self._uvicorn_server.should_exit = True
            with contextlib.suppress(Exception):
                await self._uvicorn_task
            self._uvicorn_server = None
            self._uvicorn_task = None

        if self._lifespan_cm is not None:
            await self._lifespan_cm.__aexit__(None, None, None)
            self._lifespan_cm = None

        self._app = None
        self._db = None

    async def __aenter__(self) -> Self:
        return await self.start()

    async def __aexit__(self, *_exc: object) -> None:
        await self.close()

    # ------------------------------------------------------------------
    # Raw HTTP delegates
    # ------------------------------------------------------------------

    async def request(self, method: str, url: str, **kwargs: Any) -> httpx.Response:
        return await self.client.request(method, url, **kwargs)

    async def get(self, url: str, **kwargs: Any) -> httpx.Response:
        return await self.client.get(url, **kwargs)

    async def post(self, url: str, **kwargs: Any) -> httpx.Response:
        return await self.client.post(url, **kwargs)

    async def put(self, url: str, **kwargs: Any) -> httpx.Response:
        return await self.client.put(url, **kwargs)

    async def patch(self, url: str, **kwargs: Any) -> httpx.Response:
        return await self.client.patch(url, **kwargs)

    async def delete(self, url: str, **kwargs: Any) -> httpx.Response:
        return await self.client.delete(url, **kwargs)

    # ------------------------------------------------------------------
    # Ergonomic assertions for UI-boundary contract verification
    # ------------------------------------------------------------------

    def assert_status(
        self,
        resp: httpx.Response,
        expected: int | tuple[int, ...] = 200,
        *,
        require_request_id: bool = True,
    ) -> httpx.Response:
        allowed = (expected,) if isinstance(expected, int) else expected
        assert resp.status_code in allowed, (
            f"Expected HTTP {allowed}, got {resp.status_code}:\n"
            f"{_format_response_diagnostics(resp)}"
        )
        if require_request_id:
            req_id = resp.headers.get("x-request-id")
            assert req_id and req_id.strip(), (
                f"Expected non-empty X-Request-ID header:\n{_format_response_diagnostics(resp)}"
            )
        return resp

    async def get_json(
        self,
        url: str,
        *,
        expected_status: int = 200,
        **kwargs: Any,
    ) -> Any:
        resp = await self.get(url, **kwargs)
        self.assert_status(resp, expected_status)
        return resp.json()

    async def post_json(
        self,
        url: str,
        *,
        expected_status: int = 200,
        **kwargs: Any,
    ) -> Any:
        resp = await self.post(url, **kwargs)
        self.assert_status(resp, expected_status)
        return resp.json()

    async def put_json(
        self,
        url: str,
        *,
        expected_status: int | tuple[int, ...] = (200, 201),
        **kwargs: Any,
    ) -> Any:
        resp = await self.put(url, **kwargs)
        self.assert_status(resp, expected_status)
        return resp.json()

    async def patch_json(
        self,
        url: str,
        *,
        expected_status: int = 200,
        **kwargs: Any,
    ) -> Any:
        resp = await self.patch(url, **kwargs)
        self.assert_status(resp, expected_status)
        return resp.json()

    def assert_problem(
        self,
        resp: httpx.Response,
        *,
        status: int,
        code: str,
        detail_contains: str | None = None,
        require_matches: bool = False,
        require_errors: bool = False,
    ) -> dict[str, Any]:
        """Validate full RFC 9457 application/problem+json contract and X-Request-ID link."""
        self.assert_status(resp, status, require_request_id=True)
        content_type = resp.headers.get("content-type", "")
        assert content_type.startswith(PROBLEM_MEDIA_TYPE), (
            f"Expected content-type starting with {PROBLEM_MEDIA_TYPE!r}, got {content_type!r}:\n"
            f"{_format_response_diagnostics(resp)}"
        )
        body: dict[str, Any] = resp.json()
        assert body.get("code") == code, (
            f"Expected problem code {code!r}, got {body.get('code')!r}:\n"
            f"{_format_response_diagnostics(resp)}"
        )
        assert body.get("status") == status, (
            f"Expected problem status {status}, got {body.get('status')}:\n"
            f"{_format_response_diagnostics(resp)}"
        )
        assert body.get("type") == f"{ERROR_URN_PREFIX}{code}", (
            f"Expected problem type {ERROR_URN_PREFIX + code!r}, got {body.get('type')!r}"
        )
        req_id = resp.headers["x-request-id"]
        assert body.get("instance") == f"{REQUEST_URN_PREFIX}{req_id}", (
            f"Expected problem instance {REQUEST_URN_PREFIX + req_id!r}, "
            f"got {body.get('instance')!r}"
        )
        if detail_contains is not None:
            assert detail_contains in str(body.get("detail", "")), (
                f"Expected {detail_contains!r} in problem detail {body.get('detail')!r}"
            )
        if require_matches:
            assert isinstance(body.get("matches"), list) and len(body["matches"]) > 0, (
                f"Expected non-empty 'matches' list in problem payload: {body}"
            )
        if require_errors:
            assert isinstance(body.get("errors"), list) and len(body["errors"]) > 0, (
                f"Expected non-empty 'errors' list in problem payload: {body}"
            )
        return body
