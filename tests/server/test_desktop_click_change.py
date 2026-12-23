"""A click that changes only the text a window shows (a Mac Calculator's display)
counts as a change, so the brain doesn't refuse the next press of the same key."""

from types import SimpleNamespace as NS

from solomon.server import desktop_control as d


def _click(monkeypatch, texts):
    texts = list(texts)

    def shown():  # each look takes the next text; the last one stays
        return texts.pop(0) if len(texts) > 1 else texts[0]

    keys = [d._El("1", "Button", 5, 5, False)]
    monkeypatch.setattr(
        d, "_os", NS(**{**vars(d._os), "permission_problem": lambda: ""})
    )
    monkeypatch.setattr(
        d, "_window", lambda app: NS(NativeWindowHandle=1, Name="Calculator")
    )
    monkeypatch.setattr(d, "_snapshot", lambda w, fresh=False: keys)
    monkeypatch.setattr(d, "_texts", lambda w: [shown()])
    monkeypatch.setattr(d, "focus", lambda h: True)
    monkeypatch.setattr(d, "click_at", lambda *a, **k: None)
    monkeypatch.setattr(d, "_dialogs", lambda w: set())
    monkeypatch.setattr(d, "_frame", lambda w: (w.Name, (), "", None))
    monkeypatch.setattr(d.time, "sleep", lambda s: None)
    return d.execute("click", {"name": "1", "at": [5, 5]})


def test_a_display_change_counts(monkeypatch):
    assert "; the page changed" in _click(monkeypatch, ["1", "11"])


def test_no_change_still_says_so(monkeypatch):
    assert "nothing on the page changed" in _click(monkeypatch, ["1"])
