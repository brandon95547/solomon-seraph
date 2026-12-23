"""The local Ollama model: its request, and when the brain falls back to it."""

from __future__ import annotations

import contextlib
import json
from typing import Any

import httpx
import pytest

from solomon.server import solomon_brain as b


@pytest.fixture(autouse=True)
def _reset_brain_state(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setitem(b._BRAIN, "model", "")
    monkeypatch.setitem(b._BRAIN, "ms", 0)
    monkeypatch.delitem(b._BRAIN, "t", raising=False)


def _exhaust(gen) -> tuple[list[str], dict[str, Any]]:
    chunks: list[str] = []
    while True:
        try:
            chunks.append(next(gen))
        except StopIteration as stop:
            return chunks, stop.value


def test_local_payload_disables_thinking_sets_cpu_bounds_and_strips_tools(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("SOLOMON_NUM_CTX", raising=False)
    monkeypatch.delenv("SOLOMON_LOCAL_MAX_TOKENS", raising=False)

    messages = [
        {"role": "system", "content": "Be concise."},
        {
            "role": "assistant",
            "content": "Checking status.",
            "tool_calls": [{"id": "call_1", "function": {"name": "status"}}],
        },
        {"role": "tool", "content": '{"ok": true}'},
        {"role": "user", "content": "hi"},
    ]
    payload = b._local_payload(messages, stream=True)

    assert payload["model"] == b.LOCAL_MODEL
    assert payload["stream"] is True
    assert payload["think"] is False
    assert payload["options"] == {"num_ctx": 8192, "num_predict": 300}
    assert payload["messages"] == [
        {"role": "system", "content": "Be concise."},
        {"role": "assistant", "content": "Checking status."},
        {"role": "user", "content": "hi"},
    ]

    monkeypatch.setenv("SOLOMON_NUM_CTX", "4096")
    monkeypatch.setenv("SOLOMON_LOCAL_MAX_TOKENS", "180")
    custom = b._local_payload([{"role": "user", "content": "hi"}], stream=False)
    assert custom["stream"] is False
    assert custom["options"] == {"num_ctx": 4096, "num_predict": 180}

    monkeypatch.setenv("SOLOMON_NUM_CTX", "not-an-int")
    assert b.int_env("SOLOMON_NUM_CTX", 8192) == 8192


def test_local_uses_ollama_api_chat_and_normalizes_message(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen: list[tuple[str, dict[str, Any]]] = []

    class _FakeResp:
        def raise_for_status(self) -> None:
            return None

        def json(self) -> dict[str, Any]:
            return {"message": {"role": "assistant", "content": "Fast local reply."}}

    def fake_post(
        url: str, *, json: dict[str, Any], timeout: Any, **_: Any
    ) -> _FakeResp:
        seen.append((url, json))
        return _FakeResp()

    monkeypatch.setattr(b.httpx, "post", fake_post)
    out = b._local([{"role": "user", "content": "hi"}])

    assert len(seen) == 1
    assert seen[0][0] == f"{b.LOCAL_URL}/api/chat"
    assert seen[0][1]["stream"] is False
    assert seen[0][1]["think"] is False
    assert out == {"role": "assistant", "content": "Fast local reply."}
    assert b._BRAIN["model"] == b.LOCAL_MODEL


def test_chat_stream_streams_local_tokens_when_the_provider_is_unreachable(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen: list[tuple[str, dict[str, Any]]] = []
    monkeypatch.setattr(
        b,
        "_endpoint",
        lambda model: ("https://provider.example/v1/chat/completions", {}, model),
    )

    class _FakeStreamResp:
        def raise_for_status(self) -> None:
            return None

        def iter_lines(self):
            yield json.dumps({"message": {"content": "Hello "}, "done": False})
            yield ""
            yield "not-valid-json"
            yield json.dumps({"message": {"content": "world!"}, "done": True})

    @contextlib.contextmanager
    def fake_stream(
        method: str,
        url: str,
        *,
        json: dict[str, Any],
        timeout: Any,
        headers: dict[str, str] | None = None,
    ):
        seen.append((url, json))
        if url == f"{b.LOCAL_URL}/api/chat":
            yield _FakeStreamResp()
            return
        raise httpx.ConnectError("connection refused")

    monkeypatch.setattr(b.httpx, "stream", fake_stream)
    chunks, reply = _exhaust(
        b._chat_stream([{"role": "user", "content": "hi"}], model="")
    )

    assert seen[0][0] == "https://provider.example/v1/chat/completions"
    assert seen[1][0] == f"{b.LOCAL_URL}/api/chat"
    assert seen[1][1]["stream"] is True
    assert seen[1][1]["think"] is False
    assert chunks == ["Hello ", "world!"]
    assert reply == {"role": "assistant", "content": "Hello world!"}
    assert b._BRAIN["model"] == b.LOCAL_MODEL


def test_local_stream_updates_brain_when_stream_ends_without_text(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class _EmptyStreamResp:
        def raise_for_status(self) -> None:
            return None

        def iter_lines(self):
            yield json.dumps({"done": True})

    @contextlib.contextmanager
    def fake_stream(
        method: str,
        url: str,
        *,
        json: dict[str, Any],
        timeout: Any,
        headers: dict[str, str] | None = None,
    ):
        assert url == f"{b.LOCAL_URL}/api/chat"
        yield _EmptyStreamResp()

    monkeypatch.setattr(b.httpx, "stream", fake_stream)
    chunks, reply = _exhaust(b._local_stream([{"role": "user", "content": "hi"}]))

    assert chunks == []
    assert reply == {"role": "assistant", "content": ""}
    assert b._BRAIN["model"] == b.LOCAL_MODEL
    assert isinstance(b._BRAIN["ms"], int)


def _local_only_stream(seen: list[str]):
    class _Resp:
        def raise_for_status(self) -> None:
            return None

        def iter_lines(self):
            yield json.dumps({"message": {"content": "Local."}, "done": True})

    @contextlib.contextmanager
    def fake_stream(method, url, *, json, timeout, headers=None):
        seen.append(url)
        if url != f"{b.LOCAL_URL}/api/chat":
            raise AssertionError("the provider must not be called")
        yield _Resp()

    return fake_stream


def test_local_flag_skips_the_provider(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SOLOMON_PROVIDER", "deepseek")
    seen: list[str] = []
    monkeypatch.setattr(b.httpx, "stream", _local_only_stream(seen))
    chunks, _ = _exhaust(
        b._chat_stream([{"role": "user", "content": "hi"}], local=True)
    )
    assert chunks == ["Local."] and seen == [f"{b.LOCAL_URL}/api/chat"]


def test_no_provider_uses_local(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("SOLOMON_PROVIDER", raising=False)
    seen: list[str] = []
    monkeypatch.setattr(b.httpx, "stream", _local_only_stream(seen))
    chunks, _ = _exhaust(b._chat_stream([{"role": "user", "content": "hi"}]))
    assert chunks == ["Local."]


def test_no_provider_and_no_local_says_so(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("SOLOMON_PROVIDER", raising=False)

    def down(*a, **k):
        raise httpx.ConnectError("refused")

    monkeypatch.setattr(b.httpx, "stream", down)
    with pytest.raises(b.NoProvider, match="No AI provider is set"):
        _exhaust(b._chat_stream([{"role": "user", "content": "hi"}]))
