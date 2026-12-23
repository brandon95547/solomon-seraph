"""The question before a risky action is short and private, and only a yes runs it."""

from __future__ import annotations

import time

import pytest

from solomon.server import solomon_brain as brain

SPAM = {
    "confirm": "I'm about to click “Delete all spam messages now” in Spam (12) - "
    "jane.doe@gmail.com - Gmail. From: Lucky Winner <win@prize.example>, "
    "call +1 (555) 012-3456. That may delete, send, buy, install or change "
    "something. Say yes to click it, or cancel.",
    "action": "click",
    "args": {"name": "Delete all spam messages now", "app": "Chrome"},
}


def test_a_click_is_asked_by_the_control_name_only():
    said = brain.spoken_confirm(SPAM)
    assert said == "Click Delete all spam messages now? Say my name, then yes or no."


@pytest.mark.parametrize(
    "name",
    [
        "Report spam from Lucky Winner <win@prize.example>",
        "Unread, Lucky Winner, You won! Claim your prize today, 10:42 AM",
        "",
    ],
)
def test_a_control_named_after_page_text_is_not_read_out(name):
    said = brain.spoken_confirm({**SPAM, "args": {"name": name}})
    assert "@" not in said and "Lucky" not in said and "Claim" not in said
    assert said.endswith("? Say my name, then yes or no.")


def test_keys_are_said_as_keys():
    said = brain.spoken_confirm({"action": "keys", "args": {"keys": "cmd+q"}})
    assert said == "Press command Q? Say my name, then yes or no."


def test_other_questions_lose_addresses_and_numbers():
    said = brain.spoken_confirm(
        {
            "confirm": "I'd like to email bob@example.com at 555-012-3456 now. "
            "Say yes to send it, or cancel.",
            "action": "x",
        }
    )
    assert (
        "@" not in said
        and "555" not in said
        and said.endswith("Say my name, then yes or no.")
    )


@pytest.mark.parametrize(
    "said",
    ["yes", "Yeah.", "Yep.", "yup", "Yes, yes.", "Yes, do it.", "Go ahead."],
)
def test_misheard_yes_is_still_a_yes(said):
    assert brain._YES.match(said)


@pytest.mark.parametrize(
    "said",
    ["Email Chrome", "yes but not now", "compose", "Ha.", "Okay.", "Sure.", "send"],
)
def test_anything_else_is_not_a_yes(said):
    """Speech-to-text writes "Ha.", "Okay." and "Sure." from a cough or the TV."""
    assert not brain._YES.match(said)
    assert not brain._restates(said, "Click Send? Say my name, then yes or no.")


def test_the_question_never_says_solomons_name():
    """Its own voice saying "Solomon, yes" must not be there to be heard back."""
    assert "solomon" not in brain.spoken_confirm(SPAM).lower()


@pytest.mark.parametrize("said", ["ok", "Sure.", "yes"])
def test_typed_the_loose_words_still_count(said):
    assert brain._is_yes(said, spoken=False)


def test_a_spoken_answer_that_is_not_yes_cancels_without_running(monkeypatch):
    """The bug: Solomon's own voice came back as "Email Chrome" while a delete was
    pending and ran as a new command. Now it only cancels the delete."""
    monkeypatch.setattr(brain, "_DRAFTS", {})
    ran = []
    monkeypatch.setattr(brain, "_instant", lambda *a: ran.append(a))
    brain._DRAFTS["desktop"] = {"ts": time.time(), "say": "?", "action": "click"}
    out = "".join(
        brain.reply_stream(
            "desktop", [{"role": "user", "content": "Email Chrome"}], spoken=True
        )
    )
    assert "cancelled" in out and not ran and "desktop" not in brain._DRAFTS
