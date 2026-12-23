"""'Solomon, quit' closes Solomon itself (orb and all), with no model call; it
never reaches for the Mac's power."""

from __future__ import annotations

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from solomon.server import solomon_brain as b


@pytest.fixture(autouse=True)
def _not_quit(monkeypatch):
    monkeypatch.setitem(b._QUIT, "at", 0.0)
    monkeypatch.setattr(
        b, "_run_tool", lambda *a, **k: pytest.fail("a tool ran for a quit")
    )


@pytest.mark.parametrize(
    "said",
    [
        "quit",
        "Quit.",
        "Solomon, quit",
        "quit Solomon",
        "exit",
        "shut yourself down",
        "turn yourself off please",
        "close yourself",
        "Goodbye Solomon",
    ],
)
def test_it_quits(said):
    assert b._instant("t", said) == "Goodbye."
    assert b._QUIT["at"] > 0


@pytest.mark.parametrize(
    "said", ["shut down", "turn off the computer", "quit Chrome", "close this window"]
)
def test_the_mac_and_other_apps_are_not_solomon(said, monkeypatch):
    monkeypatch.setattr(b, "_run_tool", lambda *a, **k: "ran")
    b._instant("t", said)
    assert b._QUIT["at"] == 0


def test_the_desktop_app_is_told():
    app = FastAPI()
    app.include_router(b.solomon_router)
    client = TestClient(app, base_url="http://127.0.0.1")
    assert client.get("/v1/solomon/events").json()["quit_at"] == 0
    b._quit()
    assert client.get("/v1/solomon/events").json()["quit_at"] > 0
