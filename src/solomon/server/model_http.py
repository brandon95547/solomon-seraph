"""The one connection to the AI provider.

Every model call (the brain, Pilot, sight) goes through this client, so the
connection to the provider is opened once and kept: a new one for each call cost
about 50 ms each time and 280 ms after a pause (measured, DeepSeek, 2026-12-22).
`warm` opens it ahead, while the user is still speaking.
"""

from __future__ import annotations

import logging
import threading
import time
from typing import Any
from urllib.parse import urlsplit

import httpx

logger = logging.getLogger(__name__)

# How long an unused connection is kept, and how often warming may ask again.
KEEP_S = 120.0
_LOCK = threading.Lock()
_STATE: dict[str, Any] = {"client": None, "warmed": {}}


def client() -> httpx.Client:
    with _LOCK:
        if _STATE["client"] is None:
            _STATE["client"] = httpx.Client(
                timeout=httpx.Timeout(60, connect=2.0),
                limits=httpx.Limits(
                    max_keepalive_connections=4, keepalive_expiry=KEEP_S
                ),
            )
        return _STATE["client"]


def post(url: str, **kw: Any) -> httpx.Response:
    return client().post(url, **kw)


def stream(method: str, url: str, **kw: Any):  # noqa: ANN201 -> a context manager
    return client().stream(method, url, **kw)


def warm(url: str) -> bool:
    """Open the connection to *url*'s server now, so the question that follows does
    not wait for it. Sends no key and no words: a bare request the server may
    refuse. False when it was warmed a moment ago or the server can't be reached."""
    parts = urlsplit(url)
    origin = f"{parts.scheme}://{parts.netloc}"
    now = time.monotonic()
    with _LOCK:
        if now - _STATE["warmed"].get(origin, -KEEP_S) < KEEP_S / 2:
            return False
        _STATE["warmed"][origin] = now
    try:
        client().head(origin, timeout=httpx.Timeout(5, connect=2.0))
    except httpx.HTTPError as exc:
        logger.info("Couldn't reach %s ahead of time: %s", origin, type(exc).__name__)
        return False
    return True
