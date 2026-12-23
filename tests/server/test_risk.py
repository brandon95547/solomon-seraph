"""What needs a yes: a site the user didn't name, the words that are a yes, a
spoken cancel; and the commands that skip the model go to the app in front."""

from __future__ import annotations

import json

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from solomon.server import pilot_mode
from solomon.server import solomon_brain as brain
from solomon.server.risk import named_site, risky_name, site_name
from solomon.server.solomon_safety import HIDDEN, redact


@pytest.mark.parametrize(
    ("host", "said"),
    [
        ("github.com", "open github"),
        ("gist.github.com", "show my gists on GitHub"),
        ("www.youtube.com", "go to you tube"),
        ("mail.google.com", "check my gmail"),
        ("drive.google.com", "open my drive"),
        ("bbc.co.uk", "open the BBC"),
        ("example.org", "go to example.org please"),
    ],
)
def test_a_site_the_user_named_opens(host, said):
    assert named_site(host, said)


@pytest.mark.parametrize(
    ("host", "said"),
    [
        ("a.evil.example", "open a new tab and check the weather"),  # every "a"
        ("art.example", "start the timer"),  # part of a word
        ("evil.example", "open github"),
        ("github.com.evil.example", "open github.com"),  # not that address
        ("mail.evil.example", "check my mail"),  # the name is "evil"
        ("x.com", "open example"),
    ],
)
def test_a_site_the_user_did_not_name_asks_first(host, said):
    assert not named_site(host, said)


def test_the_name_in_a_host():
    assert (
        site_name("www.bbc.co.uk") == "bbc" and site_name("a.b.github.com") == "github"
    )


def test_one_list_of_risky_names():
    for name in ("Send", "Reply", "Share", "Checkout", "Move to Trash", "Block sender"):
        assert risky_name(name), name
    for name in ("Compose", "Sender", "Next", "Search", "Formatting", "Blocks"):
        assert not risky_name(name), name


# -- hiding secrets must not break what it reads --------------------------------------


def test_hiding_secrets_keeps_a_list_of_controls_whole():
    page = {
        "window": "Sign in - Example",
        "elements": ["#1 Edit Password: ", "#2 Button Sign in", "#3 Text © 2026"],
    }
    assert json.loads(redact(json.dumps(page))) == page


def test_real_secrets_are_still_hidden():
    for raw, gone in (
        ("my password: hunter2!", "hunter2"),
        ("PIN is 4821", "4821"),
        ("Your verification code is 552190", "552190"),
        ('{"text": "api key = abcd1234efgh"}', "abcd1234efgh"),
    ):
        assert gone not in redact(raw) and HIDDEN in redact(raw), raw


# -- Pilot's click flags --------------------------------------------------------------


@pytest.mark.parametrize(
    ("line", "double", "right"),
    [
        ('click "Copyright"', False, False),
        ('click "Align Right (Button)"', False, False),
        ('click "Double Tap Settings"', False, False),
        ('click right "Downloads"', False, True),
        ('click "report.pdf" double', True, False),
        ("click #4 right", False, True),
    ],
)
def test_a_click_s_kind_is_read_beside_the_name_not_in_it(line, double, right):
    _, args = pilot_mode.parse(line)
    assert (args["double"], args["right"]) == (double, right)


# -- commands that skip the model ------------------------------------------------------


def _instant(said):
    """(tool, args) of the instant command *said* matches."""
    for pat, act in brain._INSTANT:
        m = pat.fullmatch(said)
        if m and isinstance(out := act(m), tuple):
            return out
    raise AssertionError(f"no instant command for {said!r}")


@pytest.mark.parametrize(
    "said", ["scroll down", "next tab", "go back", "go forward", "previous tab"]
)
def test_instant_keys_go_to_the_app_in_front(said):
    name, args = _instant(said)
    assert name == "desktop_keys" and args["app"] == ""  # "": the window in front


def test_back_is_this_os_s_own_shortcut():
    mac = brain.sys.platform == "darwin"
    assert _instant("go back")[1]["keys"] == ("cmd+[" if mac else "alt+left")
    assert _instant("go forward")[1]["keys"] == ("cmd+]" if mac else "alt+right")


# -- a spoken cancel ------------------------------------------------------------------


def test_cancel_drops_the_action_waiting_for_a_yes():
    app = FastAPI()
    app.include_router(brain.solomon_router)
    client = TestClient(app, base_url="http://127.0.0.1")
    brain._DRAFTS["desktop"] = {"ts": 0, "action": "click", "args": {}}
    r = client.post("/v1/solomon/cancel", json={"conversation_id": "desktop"})
    assert (
        r.json() == {"cancelled": True, "stopped": False}
        and "desktop" not in brain._DRAFTS
    )
    again = client.post("/v1/solomon/cancel", json={"conversation_id": "desktop"})
    assert again.json() == {"cancelled": False, "stopped": False}
    evil = client.post(
        "/v1/solomon/cancel", json={}, headers={"Origin": "https://evil.example"}
    )
    assert evil.status_code == 403
