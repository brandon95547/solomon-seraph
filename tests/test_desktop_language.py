from __future__ import annotations

import pytest

solomon_desktop = pytest.importorskip("solomon.solomon_desktop")


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (None, "en"),
        ("", "en"),
        ("   ", "en"),
        ("pt", "pt"),
        (" PT ", "pt"),
        ("es", "es"),
    ],
)
def test_stt_language(monkeypatch, value, expected):
    if value is None:
        monkeypatch.delenv("SOLOMON_STT_LANGUAGE", raising=False)
    else:
        monkeypatch.setenv("SOLOMON_STT_LANGUAGE", value)
    assert solomon_desktop._stt_language() == expected


def test_system_prompt_without_reply_language(monkeypatch):
    monkeypatch.delenv("SOLOMON_REPLY_LANGUAGE", raising=False)
    assert solomon_desktop.Brain.system_prompt() == solomon_desktop.Brain.SYSTEM


def test_system_prompt_with_reply_language(monkeypatch):
    monkeypatch.setenv("SOLOMON_REPLY_LANGUAGE", "Brazilian Portuguese")
    prompt = solomon_desktop.Brain.system_prompt()
    assert prompt.startswith(solomon_desktop.Brain.SYSTEM)
    expected_suffix = (
        "Always reply in Brazilian Portuguese, whatever language the request is in."
    )
    assert prompt.endswith(expected_suffix)
