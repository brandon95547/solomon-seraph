"""What lies under an open panel is not numbered: the numbers go to what can be
clicked, the panel's own fields among them (Gmail's search panel, 2026-12-22)."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

hit = pytest.importorskip("solomon.server.desktop_mac_hit")


def _el(name, x, y):
    return SimpleNamespace(name=name, x=x, y=y, w=60, h=16)


@pytest.fixture
def page(monkeypatch):
    """A page of rows with a panel over the middle. The browser says "the panel"
    at most covered rows, and now and then names the row underneath."""
    panel, box = "panel", (100, 100, 500, 400)
    guessed_wrong = {"row 3"}
    parents = {"From": ["From", "panel", "page"], "panel": ["panel", "page"]}

    def cover(_win, el):
        inside = box[0] <= el.x < box[2] and box[1] <= el.y < box[3]
        if el.name.startswith("row") and inside and el.name not in guessed_wrong:
            return panel, box
        return None

    monkeypatch.setattr(hit, "_cover", cover)
    monkeypatch.setattr(hit, "element_of", lambda el: el.name)
    monkeypatch.setattr(hit, "_up", lambda e, _n: parents.get(e, [e, "page"]))
    monkeypatch.setattr(hit, "CFEqual", lambda a, b: a == b)
    return [
        _el("row 1", 200, 50),  # above the panel
        _el("row 2", 200, 150),
        _el("row 3", 200, 200),  # under it, though the browser named the row
        _el("row 4", 200, 250),
        _el("row 5", 200, 450),  # below the panel
        _el("From", 300, 150),  # the panel's own field
    ]


def test_what_is_under_a_panel_is_hidden_and_the_panels_fields_are_not(page):
    lay = hit.layers(None, page)
    assert [page[i].name for i in sorted(lay.under)] == ["row 2", "row 3", "row 4"]
    assert [page[i].name for i in lay.panel] == ["From"] and not lay.astray


def test_a_panel_control_reported_elsewhere_is_astray(page):
    """Gmail's check boxes: in the panel, their spot reported at the window's
    edge. They stay listed, among the panel's own."""
    page.append(_el("From", 5, 300))  # the panel's, by its parents; its spot is not
    lay = hit.layers(None, page)
    assert lay.panel == [5, 6] and lay.astray == {6}


def test_one_odd_answer_is_not_taken_for_a_panel(page, monkeypatch):
    """A thing found over a single control hides that one alone."""
    only = {"row 2"}
    was = hit._cover
    monkeypatch.setattr(
        hit, "_cover", lambda w, el: was(w, el) if el.name in only else None
    )
    lay = hit.layers(None, page)
    assert [page[i].name for i in lay.under] == ["row 2"] and lay.panel == []


def test_an_open_panels_controls_are_numbered_first(monkeypatch):
    """They come last in page order and were cut off at the limit of 120."""
    dc = pytest.importorskip("solomon.server.desktop_control")
    els = [SimpleNamespace(name=f"row {i}") for i in range(200)]
    els += [SimpleNamespace(name="Choose label"), SimpleNamespace(name="Create filter")]
    win = SimpleNamespace(NativeWindowHandle=7)
    monkeypatch.setattr(dc, "_snapshot", lambda w, fresh=False: els)
    monkeypatch.setattr(
        dc._os,
        "layers",
        lambda w, e: hit.Layers({3, 4}, [200, 201], set()),
        raising=False,
    )
    shown = dc._elements(win)
    assert [e.name for e in shown[:3]] == ["Choose label", "Create filter", "row 0"]
    assert len(shown) == 120 and "row 3" not in [e.name for e in shown]


@pytest.mark.parametrize("read", ["Choose label…", "Choose label.", "Choose label..."])
def test_words_are_found_whatever_the_dots(read, monkeypatch):
    """ "Choose label..." was asked for three times and never matched."""
    ocr = pytest.importorskip("solomon.server.desktop_mac_ocr")
    part = SimpleNamespace(boundingBoxForRange_error_=lambda r, e: (None, None))
    lines = [(f"Apply the label: {read}", (0.1, 0.5, 0.4, 0.02), part)]
    monkeypatch.setattr(ocr, "_lines", lambda win: lines)
    monkeypatch.setattr(ocr, "_on_screen", lambda win, box: (10, 20, 30, 40))
    assert ocr.spot(None, "Choose label...", inside=True) == (10, 20)
    assert ocr.spot(None, "Remove label", inside=True) is None
