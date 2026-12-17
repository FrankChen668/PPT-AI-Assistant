from __future__ import annotations

import io
from functools import lru_cache
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import Response

from workbench.request_limits import request_body_limit

async def _raw_body(request: Request) -> bytes:
    limit = request_body_limit(request.url.path)
    content_length = request.headers.get("content-length", "")
    if content_length:
        try:
            if int(content_length) > limit:
                raise HTTPException(status_code=413, detail="Request body exceeds the configured limit.")
        except ValueError as exc:
            raise HTTPException(status_code=400, detail="Invalid Content-Length header.") from exc
    body = bytearray()
    async for chunk in request.stream():
        if len(body) + len(chunk) > limit:
            raise HTTPException(status_code=413, detail="Request body exceeds the configured limit.")
        body.extend(chunk)
    return bytes(body)


class _CaptureMixin:
    def __init__(self, path: str, method: str, headers: Any, body: bytes) -> None:
        self.path = path
        self.command = method
        self.headers = headers
        self.rfile = io.BytesIO(body)
        self.wfile = io.BytesIO()
        self._response_status = 200
        self._response_headers: list[tuple[str, str]] = []
        self.request_version = "HTTP/1.1"
        self.protocol_version = "HTTP/1.0"
        self._request_id = ""

    def send_response(self, code: int, message: str | None = None, *, explain: str | None = None) -> None:
        self._response_status = int(code)

    def send_header(self, keyword: str, value: str) -> None:
        self._response_headers.append((str(keyword), str(value)))

    def end_headers(self) -> None:
        return None


@lru_cache(maxsize=1)
def _capture_handler_type(base: type) -> type:
    return type("FastAPIWorkbenchHandler", (_CaptureMixin, base), {})


def _raw_request_path(request: Request) -> str:
    raw = request.scope.get("raw_path")
    path = raw.decode("ascii", errors="replace") if isinstance(raw, bytes) else request.url.path
    query = request.scope.get("query_string", b"")
    return path + ("?" + query.decode("ascii", errors="replace") if query else "")


def dispatch_legacy(request: Request, body: bytes) -> Response:
    from workbench.server import WorkbenchHandler

    adapter_type = _capture_handler_type(WorkbenchHandler)
    handler = adapter_type(_raw_request_path(request), request.method.upper(), request.headers, body)
    method_handler = getattr(handler, f"do_{request.method.upper()}", None)
    if method_handler is None:
        return Response(b"", status_code=405)
    method_handler()
    response_headers: dict[str, str] = {}
    for key, value in handler._response_headers:
        response_headers[key] = value
    return Response(handler.wfile.getvalue(), status_code=handler._response_status, headers=response_headers)


def dispatch_request(request: Request, body: bytes = Depends(_raw_body)) -> Response:
    """FastAPI keeps this synchronous endpoint in Starlette's worker pool."""
    return request.app.state.legacy_dispatch(request, body)


def register_legacy_routes(router: APIRouter, declarations: tuple[tuple[str, str], ...]) -> None:
    for method, path in declarations:
        router.add_api_route(path, dispatch_request, methods=[method], include_in_schema=False)
