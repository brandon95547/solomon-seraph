"""SOLOMON_PROVIDER sends the voice brain straight to a provider."""

import pytest

from solomon.server import solomon_brain as b


def test_no_provider_is_a_plain_sentence(monkeypatch):
    monkeypatch.delenv("SOLOMON_PROVIDER", raising=False)
    with pytest.raises(b.NoProvider, match="No AI provider is set"):
        b._endpoint()
    monkeypatch.setenv("SOLOMON_PROVIDER", "nobody")
    with pytest.raises(b.NoProvider):
        b._endpoint()


def test_the_keys_file_names_the_provider(monkeypatch):
    monkeypatch.delenv("SOLOMON_PROVIDER", raising=False)
    monkeypatch.delenv("DEEPSEEK_API_KEY", raising=False)
    monkeypatch.setattr(
        "solomon.server.provider_keys.load_keys",
        lambda: {"SOLOMON_PROVIDER": "deepseek", "DEEPSEEK_API_KEY": "file-key"},
    )
    url, headers, model = b._endpoint()
    assert url == "https://api.deepseek.com/v1/chat/completions"
    assert headers == {"Authorization": "Bearer file-key"}
    assert model == "deepseek-chat"


def test_each_provider_gets_its_url_key_and_model(monkeypatch):
    for name, (base, key_name, default) in b.PROVIDERS.items():
        if name == "custom":
            continue
        monkeypatch.setenv("SOLOMON_PROVIDER", name.upper())
        monkeypatch.setenv(key_name, "test-key")
        url, headers, model = b._endpoint()
        assert url == f"{base}/chat/completions"
        assert headers == {"Authorization": "Bearer test-key"}
        assert model == default
        assert b._endpoint("my-model")[2] == "my-model"  # SOLOMON_BRAIN_MODEL wins


def test_custom_provider_uses_its_base(monkeypatch):
    monkeypatch.setenv("SOLOMON_PROVIDER", "custom")
    monkeypatch.setenv("SOLOMON_API_BASE", "https://llm.example/v1/")
    monkeypatch.setenv("SOLOMON_API_KEY", "k")
    assert b._endpoint("m")[0] == "https://llm.example/v1/chat/completions"


def test_nvidia_endpoint_drops_a_doubled_prefix(monkeypatch):
    monkeypatch.setenv("SOLOMON_PROVIDER", "nvidia")
    monkeypatch.setenv("NVIDIA_API_KEY", "test-key")
    assert b._endpoint("nvidia/qwen/qwen4-35b-a3b")[2] == "qwen/qwen4-35b-a3b"
    assert (
        b._endpoint("nvidia/nemotron-3.5-lightning-30b-a3b")[2]
        == "nvidia/nemotron-3.5-lightning-30b-a3b"
    )
    # Another provider (openrouter) does NOT strip leading "nvidia/".
    monkeypatch.setenv("SOLOMON_PROVIDER", "openrouter")
    monkeypatch.setenv("OPENROUTER_API_KEY", "test-key")
    assert b._endpoint("nvidia/x/y")[2] == "nvidia/x/y"


def test_paid_providers_that_refuse_a_temperature_never_get_one(monkeypatch):
    sent = {}

    def fake_stream(method, url, **kw):
        sent.update(kw["json"])
        raise b.httpx.ConnectError("stop here")

    monkeypatch.setattr(b.httpx, "stream", fake_stream)
    monkeypatch.setattr(b, "_local", lambda *a, **k: {"content": ""}, raising=False)
    for name, key in (("openai", "OPENAI_API_KEY"), ("claude", "ANTHROPIC_API_KEY")):
        sent.clear()
        monkeypatch.setenv("SOLOMON_PROVIDER", name)
        monkeypatch.setenv(key, "test-key")
        try:
            list(b._chat_stream([{"role": "user", "content": "hi"}]))
        except b.httpx.ConnectError:
            pass
        assert sent["model"] and "temperature" not in sent
