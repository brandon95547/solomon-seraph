"""Solomon's server answers this computer only.

It controls the computer, so a request addressed to any other host (a
DNS-rebinding page, a tunnel, a reverse proxy, another machine on the
network) is refused on every route.
"""

from __future__ import annotations

LOCAL_HOSTS = {"127.0.0.1", "localhost", "[::1]"}


def host_of(header: str | None) -> str:
    """Host header without its port ("[::1]:8001" -> "[::1]")."""
    host = (header or "").lower()
    return host[: host.find("]") + 1] if host.startswith("[") else host.split(":")[0]


def is_local(headers) -> bool:  # noqa: ANN001  (any mapping with lowercase .get)
    """Addressed to this computer and not relayed: a proxy or `tailscale serve`
    may forward with a local Host, but its X-Forwarded-For or
    Tailscale-User-Login still marks the request as remote."""
    return (
        host_of(headers.get("host")) in LOCAL_HOSTS
        and not headers.get("x-forwarded-for")
        and not headers.get("tailscale-user-login")
    )


def guard_middleware(app):  # noqa: ANN001, ANN201
    """ASGI guard: every request not addressed to this computer gets a 403.

    CORS preflights never reach here: CORSMiddleware sits outside and answers
    them itself.
    """

    async def guarded(scope, receive, send):  # noqa: ANN001
        if scope["type"] in ("http", "websocket"):
            headers = {
                k.decode("latin-1"): v.decode("latin-1") for k, v in scope["headers"]
            }
            if not is_local(headers):
                if scope["type"] == "websocket":
                    await receive()  # the connect message
                    await send({"type": "websocket.close", "code": 1008})
                    return
                from starlette.responses import JSONResponse

                await JSONResponse(
                    {"detail": "Only from this computer"}, status_code=403
                )(scope, receive, send)
                return
        await app(scope, receive, send)

    return guarded
