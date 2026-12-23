"""FastAPI application factory for the Solomon server."""

from __future__ import annotations

import logging
import os
import pathlib

from fastapi import FastAPI
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

logger = logging.getLogger(__name__)

# No-cache headers applied to static file responses
_NO_CACHE_HEADERS = {
    "Cache-Control": "no-cache, no-store, must-revalidate",
    "Pragma": "no-cache",
    "Expires": "0",
}


class _NoCacheStaticFiles(StaticFiles):
    """StaticFiles subclass that adds no-cache headers to every response."""

    async def __call__(self, scope, receive, send):
        async def _send_with_headers(message):
            if message["type"] == "http.response.start":
                extra = [(k.encode(), v.encode()) for k, v in _NO_CACHE_HEADERS.items()]
                # Remove etag and last-modified
                existing = [
                    (k, v)
                    for k, v in message.get("headers", [])
                    if k.lower() not in (b"etag", b"last-modified")
                ]
                message = {**message, "headers": existing + extra}
            await send(message)

        await super().__call__(scope, receive, _send_with_headers)


def _cors_origins(cors_origins: list[str] | None) -> list[str]:
    """The HUD's origins. SOLOMON_CORS_ORIGINS (comma-separated) replaces them;
    a literal "*" is never allowed, since requests carry credentials."""
    env = os.environ.get("SOLOMON_CORS_ORIGINS", "").strip()
    if cors_origins is not None:
        origins = cors_origins
    elif env:
        origins = [o.strip() for o in env.split(",") if o.strip()]
    else:
        origins = [
            f"http://{host}:{port}"
            for host in ("localhost", "127.0.0.1")
            for port in range(5173, 5183)  # the desktop app moves the HUD off 5173
        ]
    return [o for o in origins if o != "*"]


def create_app(*, cors_origins: list[str] | None = None) -> FastAPI:
    """The Solomon server: the brain's routes, /health and the built HUD.

    cors_origins: browser origins allowed to call the API (default: the HUD's
    local ports).
    """
    from fastapi.middleware.cors import CORSMiddleware

    from solomon.server import act, browser_link
    from solomon.server.local_only import guard_middleware
    from solomon.server.solomon_brain import solomon_router

    app = FastAPI(title="Solomon", version="0.1.0")

    @app.get("/health")
    async def health() -> dict[str, str]:
        return {"status": "ok", "app": "solomon"}

    app.include_router(solomon_router)
    app.include_router(browser_link.router)
    app.include_router(act.router)

    # Security headers
    try:
        from solomon.server.middleware import create_security_middleware

        middleware_cls = create_security_middleware()
        if middleware_cls is not None:
            app.add_middleware(middleware_cls)
    except Exception as exc:
        logger.debug("Security middleware init skipped: %s", exc)

    # Only this computer may call the server. Inside CORS, so preflights are
    # answered before this runs.
    app.add_middleware(guard_middleware)

    # Registered last so it is the outermost middleware: browser clients can
    # then read 403 responses instead of seeing an opaque CORS error.
    app.add_middleware(
        CORSMiddleware,
        allow_origins=_cors_origins(cors_origins),
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    # Serve the built HUD if the static/ directory exists
    static_dir = pathlib.Path(__file__).parent / "static"
    if static_dir.is_dir():
        assets_dir = static_dir / "assets"
        if assets_dir.is_dir():
            app.mount(
                "/assets",
                _NoCacheStaticFiles(directory=assets_dir),
                name="static-assets",
            )

        @app.get("/{full_path:path}")
        async def spa_catch_all(full_path: str):
            """Serve static files directly, fall back to index.html for HUD routes."""
            if full_path:
                candidate = (static_dir / full_path).resolve()
                # Path traversal prevention
                resolved_root = static_dir.resolve()
                if candidate.is_relative_to(resolved_root) and candidate.is_file():
                    return FileResponse(candidate, headers=_NO_CACHE_HEADERS)
            return FileResponse(
                static_dir / "index.html",
                headers=_NO_CACHE_HEADERS,
            )

    return app


__all__ = ["create_app"]
