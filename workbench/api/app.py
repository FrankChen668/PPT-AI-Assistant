from __future__ import annotations

from pathlib import Path
from typing import Callable

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse, Response
from starlette.exceptions import HTTPException as StarletteHTTPException

from workbench.api.legacy import dispatch_legacy, dispatch_request
from workbench.api import routes_models, routes_slides, routes_tasks, routes_uploads_exports


LEGACY_ROUTE_MANIFEST = (
    routes_models.LEGACY_ROUTES
    + routes_tasks.ROUTES
    + routes_slides.ROUTES
    + routes_uploads_exports.ROUTES
)
ROUND1_ROUTE_MANIFEST = routes_models.ROUND1_ROUTES
ALIAS_ROUTE_MANIFEST = routes_models.PROVIDER_PRESETS_ALIAS


def _error_response(request: Request, status: int, code: str, message: str) -> JSONResponse:
    from workbench.server import fail_structured, next_request_id

    request_id = next_request_id()
    payload = fail_structured(
        code,
        message,
        context={"method": request.method, "path": request.url.path},
    )
    payload["request_id"] = request_id
    return JSONResponse(
        payload,
        status_code=status,
        headers={"X-Request-Id": request_id, "Content-Type": "application/json; charset=utf-8"},
    )


def _dist_response(request: Request, asset_path: str | None = None, *, spa_fallback: bool = False) -> Response:
    dist = Path(request.app.state.static_dist_dir).resolve()
    if asset_path:
        relative = asset_path.replace("\\", "/").lstrip("/")
        candidate = (dist / relative).resolve()
        if candidate != dist and dist not in candidate.parents:
            return _error_response(request, 404, "not-found", "Not found")
        if candidate.is_file():
            return FileResponse(candidate)
        if not spa_fallback or relative == "assets" or relative.startswith("assets/") or Path(relative).suffix:
            return _error_response(request, 404, "not-found", "Not found")

    index = (dist / "index.html").resolve()
    if index == dist or dist not in index.parents or not index.is_file():
        return _error_response(request, 503, "frontend-build-unavailable", "Frontend build is unavailable; build workbench/static/dist first.")
    return FileResponse(index, headers={"Cache-Control": "no-store, max-age=0"})


def _serve_index(request: Request) -> Response:
    return _dist_response(request)


def _serve_asset(request: Request, asset_path: str) -> Response:
    return _dist_response(request, f"assets/{asset_path}")


def _head_not_allowed(request: Request) -> Response:
    from workbench.server import next_request_id

    return Response(
        status_code=405,
        headers={
            "Allow": "GET, POST, PATCH, DELETE",
            "Content-Length": "0",
            "X-Request-Id": next_request_id(),
        },
    )


def create_app(
    *,
    static_dist_dir: Path | str | None = None,
    legacy_dispatch: Callable | None = None,
) -> FastAPI:
    """Create the single-process Workbench HTTP app."""
    from workbench.server import STATIC_DIR

    app = FastAPI(
        title="Workbench API",
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
        redirect_slashes=False,
    )
    app.state.legacy_dispatch = legacy_dispatch or dispatch_legacy
    app.state.static_dist_dir = Path(static_dist_dir) if static_dist_dir is not None else STATIC_DIR / "dist"
    app.state.legacy_route_manifest = LEGACY_ROUTE_MANIFEST
    app.state.round1_route_manifest = ROUND1_ROUTE_MANIFEST
    app.state.alias_route_manifest = ALIAS_ROUTE_MANIFEST

    app.include_router(routes_models.router)
    app.include_router(routes_tasks.router)
    app.include_router(routes_slides.router)
    app.include_router(routes_uploads_exports.router)
    app.add_api_route("/", _serve_index, methods=["GET"], include_in_schema=False)

    app.add_api_route("/next", lambda: RedirectResponse("/", status_code=307), methods=["GET"], include_in_schema=False)
    app.add_api_route("/next/", lambda: RedirectResponse("/", status_code=307), methods=["GET"], include_in_schema=False)
    app.add_api_route("/assets/{asset_path:path}", _serve_asset, methods=["GET"], include_in_schema=False)

    @app.middleware("http")
    async def reject_head(request: Request, call_next):
        if request.method == "HEAD":
            return _head_not_allowed(request)
        return await call_next(request)

    @app.middleware("http")
    async def serve_spa_fallback(request: Request, call_next):
        response = await call_next(request)
        path = request.url.path
        if response.status_code == 404 and request.method == "GET" and path != "/api" and not path.startswith("/api/"):
            return _dist_response(request, path.lstrip("/"), spa_fallback=True)
        return response

    @app.exception_handler(StarletteHTTPException)
    async def handle_http_exception(request: Request, exc: StarletteHTTPException) -> JSONResponse:
        if exc.status_code == 404:
            return _error_response(request, 404, "not-found", "Not found")
        if exc.status_code == 405:
            return _error_response(request, 405, "method-not-allowed", "Method not allowed")
        if exc.status_code == 413:
            return _error_response(request, 413, "request-too-large", "Request body exceeds the configured limit.")
        if exc.status_code == 400:
            return _error_response(request, 400, "invalid-request", str(exc.detail))
        return _error_response(request, exc.status_code, "request-failed", "Request failed")

    @app.exception_handler(RequestValidationError)
    async def handle_validation_error(request: Request, exc: RequestValidationError) -> JSONResponse:
        return _error_response(request, 400, "invalid-request", "Invalid request.")

    @app.exception_handler(Exception)
    async def handle_unexpected_error(request: Request, exc: Exception) -> JSONResponse:
        return _error_response(request, 500, "internal-error", "Internal server error")

    return app
