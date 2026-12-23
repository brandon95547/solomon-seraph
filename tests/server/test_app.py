"""The Solomon server: /health, the local-only guard and the HUD's CORS origins."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from solomon.server.app import create_app


def _client(host: str = "127.0.0.1:8000", **kw) -> TestClient:
    return TestClient(create_app(**kw), base_url=f"http://{host}")


def test_health():
    assert _client().get("/health").json() == {"status": "ok", "app": "solomon"}


def test_creating_the_server_calls_nothing_and_has_no_speech_routes(monkeypatch):
    """No model warm-up at start; hearing and speaking are the desktop app's."""
    import httpx

    def no_calls(*_a, **_k):
        raise AssertionError("the server called out while starting")

    monkeypatch.setattr(httpx, "post", no_calls)
    client = TestClient(create_app(), base_url="http://127.0.0.1")
    assert client.get("/v1/solomon/presence").status_code == 200
    for gone in ("/v1/speech/transcribe", "/v1/speech/synthesize", "/v1/solomon/owner"):
        assert client.post(gone, json={}).status_code in (404, 405), gone


def test_the_hud_it_serves_may_call_it():
    """The built HUD at /solomon is same-origin: its Origin is the server itself."""
    r = _client().get(
        "/v1/solomon/presence", headers={"origin": "http://127.0.0.1:8000"}
    )
    assert r.status_code == 200
    other = _client().get(
        "/v1/solomon/presence", headers={"origin": "http://127.0.0.1:9999"}
    )
    assert other.status_code == 403


@pytest.mark.parametrize("host", ["evil.example", "192.168.1.20:8000"])
def test_other_hosts_are_refused(host):
    r = _client(host).get("/health")
    assert r.status_code == 403
    assert r.json() == {"detail": "Only from this computer"}


@pytest.mark.parametrize("header", ["x-forwarded-for", "tailscale-user-login"])
def test_relayed_requests_are_refused(header):
    r = _client().get("/health", headers={header: "203.0.113.7"})
    assert r.status_code == 403


def _preflight(client: TestClient, origin: str):
    return client.options(
        "/v1/solomon/presence",
        headers={"Origin": origin, "Access-Control-Request-Method": "POST"},
    )


def test_hud_origins_are_allowed_and_others_are_not():
    client = _client()
    ok = _preflight(client, "http://localhost:5173")
    assert ok.headers.get("access-control-allow-origin") == "http://localhost:5173"
    other = _preflight(client, "https://evil.example")
    assert "access-control-allow-origin" not in other.headers


def test_cors_origins_from_the_environment_never_allow_any(monkeypatch):
    monkeypatch.setenv("SOLOMON_CORS_ORIGINS", "http://hud.localhost:7000, *")
    client = _client()
    ok = _preflight(client, "http://hud.localhost:7000")
    assert ok.headers.get("access-control-allow-origin") == "http://hud.localhost:7000"
    assert (
        "access-control-allow-origin"
        not in _preflight(client, "https://anyone.example").headers
    )


def test_the_stream_says_when_no_provider_is_set(monkeypatch):
    from solomon.server import solomon_brain

    def no_provider(conv, messages, local=False, spoken=False):
        raise solomon_brain.NoProvider(solomon_brain.NO_PROVIDER)
        yield  # a generator, like the real one

    monkeypatch.setattr(solomon_brain, "reply_events", no_provider)
    r = _client().post(
        "/v1/solomon/reply/stream",
        json={"messages": [{"role": "user", "content": "open notes"}]},
        headers={"origin": "http://localhost:5173"},
    )
    assert r.status_code == 200
    assert "No AI provider is set" in r.text


def test_the_local_flag_reaches_the_brain(monkeypatch):
    from solomon.server import solomon_brain

    seen = {}

    def events(conv, messages, local=False, spoken=False):
        seen["local"], seen["spoken"] = local, spoken
        yield "Okay."

    monkeypatch.setattr(solomon_brain, "reply_events", events)
    r = _client().post(
        "/v1/solomon/reply/stream",
        json={
            "messages": [{"role": "user", "content": "hi"}],
            "local": True,
            "spoken": True,
        },
        headers={"origin": "http://localhost:5173"},
    )
    assert "Okay." in r.text and seen == {"local": True, "spoken": True}
