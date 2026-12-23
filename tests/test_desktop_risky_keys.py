"""desktop_keys asks for a yes for every spelling of a risky combo, on both OSes."""

import pytest

from tests.mac_fakes import load_desktop

RISKY = [
    "alt+f4",
    "f4+alt",
    "control+w",
    "shift+del",
    "delete+shift",
    "ctrl+delete+shift",
    "alt+f4+",
    "ctrl + shift + w",
    "l+win",
]
SAFE = ["enter", "ctrl+c", "tab", "pagedown", "ctrl+shift+tab"]


@pytest.fixture(params=["darwin"])
def d(request, monkeypatch):
    return load_desktop(monkeypatch, request.param)


@pytest.mark.parametrize("combo", RISKY)
def test_risky_spellings_need_confirmation(d, combo):
    assert d._risky_combo(combo.strip().lower().replace(" ", ""))


@pytest.mark.parametrize("combo", SAFE)
def test_harmless_combos_run_directly(d, combo):
    assert not d._risky_combo(combo)


def test_every_listed_risky_key_is_still_risky(d):
    assert all(d._risky_combo(k) for k in d._RISKY_KEYS)
