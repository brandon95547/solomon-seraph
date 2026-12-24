"""The company's pages: found, read, logged and marked as Screen Pilot does it."""

import os
from datetime import datetime

import pytest

from solomon.server import company, solomon_brain


@pytest.fixture
def home(tmp_path, monkeypatch):
    root = tmp_path / "1. AI Workflows"
    (root / "Media Library").mkdir(parents=True)
    (root / "START HERE.md").write_text("# Start here\n", encoding="utf-8")
    (root / "Workflows.md").write_text("# Workflows\n\n## 2. Instagram\n", "utf-8")
    videos = tmp_path / "Ready to Publish"
    videos.mkdir()
    (videos / "Ascension.mp4").write_bytes(b"0")
    (videos / "notes.md").write_text("private", encoding="utf-8")
    monkeypatch.setenv("SOLOMON_COMPANY_FOLDER", str(root))
    monkeypatch.setenv("SOLOMON_COMPANY_FILES", str(videos))
    monkeypatch.delenv("SOLOMON_COMPANY_READ", raising=False)
    monkeypatch.setattr(company, "setting", lambda n, d="": os.environ.get(n) or d)
    company._FOUND.clear()
    return root


def test_a_page_is_found_by_its_name_and_read_by_its_number(home):
    found = company.run("company_find", {"words": "start here"}, "")
    assert found.startswith("1. 1. AI Workflows/START HERE.md (")
    assert str(home.parent) not in found  # no full path goes to the model
    assert "# Start here" in company.run("company_read", {"number": "1"}, "")
    # the folder's own name is in every path: the page named so comes first
    assert company.run("company_find", {"words": "workflows"}, "").startswith(
        "1. 1. AI Workflows/Workflows.md ("
    )


def test_a_file_outside_the_company_folder_is_found_but_not_read(home, monkeypatch):
    company.run("company_find", {"words": "ready publish notes"}, "")
    assert "cannot be read" in company.run("company_read", {"number": 1}, "")
    copied = []
    monkeypatch.setattr(company.mac_system, "set_clipboard", copied.append)
    company.run("company_find", {"words": "ascension mp4"}, "")
    monkeypatch.setattr(company.browser_link, "connected", lambda: False)
    said = company.run("attach_file", {"number": 1}, "")
    assert copied == [str(home.parent / "Ready to Publish" / "Ascension.mp4")]
    assert said.startswith("The path of Ascension.mp4 is on the clipboard.")
    # with Solomon's extension in Chrome the file goes to the page itself
    monkeypatch.setattr(company.browser_link, "connected", lambda: True)
    given = []
    monkeypatch.setattr(
        company.browser_page, "attach", lambda paths: given.append(paths) or "Attached."
    )
    assert company.run("attach_file", {"number": 1}, "") == "Ascension.mp4: Attached."
    assert given == [copied]


def test_the_work_log_is_written_as_screen_pilot_writes_it(home):
    now = datetime.now()
    day = f"{now:%b} {now.day}, {now.year}"
    old = [f"- Dec 1, 2026: job {n}" for n in range(company.KEPT)]
    (home / "Work log.md").write_text(
        "# Work log\n\nabout\n\n" + "\n".join(old) + "\n", encoding="utf-8"
    )
    assert company.run("log_work", {"entry": "Job 2,\nInstagram: posted DNA."}, "")
    lines = (home / "Work log.md").read_text(encoding="utf-8").splitlines()
    entries = [line for line in lines if line.startswith("- ")]
    assert entries[0] == f"- {day}: Job 2, Instagram: posted DNA."
    assert len(entries) == company.KEPT and lines[0] == "# Work log"
    older = (home / "Work log archive" / "Older work.md").read_text(encoding="utf-8")
    assert older.endswith(f"- Dec 1, 2026: job {company.KEPT - 1}\n")


def test_a_video_is_marked_on_its_platform_and_the_rest_is_left(home):
    page = home / "Media Library" / "Published videos.md"
    page.write_text(
        "# Published videos\n\n## Videos\n\n- Ascension\n  On: YouTube\n"
        "- DNA\n  On: nothing recorded yet\n  Can't go on: X (too long)\n\n"
        "## Series\n\n- Enuma Elish, episode 1\n  On: X (up to post 3)\n",
        encoding="utf-8",
    )
    mark = lambda **a: company.run("mark_published", a, "")  # noqa: E731
    mark(
        videos=["ascension", "DNA", "Freedom"], platform="Instagram", status="published"
    )
    mark(videos=["Enuma Elish, episode 1"], platform="X", status="published", posts=4)
    mark(videos=["DNA"], platform="X", status="removed")
    assert page.read_text(encoding="utf-8") == (
        "# Published videos\n\n## Videos\n\n- Ascension\n  On: YouTube, Instagram\n"
        "- DNA\n  On: Instagram\n- Freedom\n  On: Instagram\n\n"
        "## Series\n\n- Enuma Elish, episode 1\n  On: X (up to post 4)\n"
    )


def test_the_published_list_can_be_kept_outside_the_company_folder(home, monkeypatch):
    page = home.parent / "Content" / "Published videos.md"
    monkeypatch.setenv("SOLOMON_COMPANY_PUBLISHED", str(page))
    marked = {"videos": ["DNA"], "platform": "X", "status": "published"}
    company.run("mark_published", marked, "")
    assert "- DNA\n  On: X\n" in page.read_text(encoding="utf-8")
    assert not (home / "Media Library" / "Published videos.md").exists()


def test_the_company_tools_come_only_with_a_company_folder(home, monkeypatch):
    monkeypatch.setattr(solomon_brain, "desktop_control_enabled", lambda: False)
    names = {t["function"]["name"] for t in solomon_brain._tools()}
    assert company.NAMES <= names and "START HERE" in solomon_brain._guard_prompt()
    monkeypatch.setenv("SOLOMON_COMPANY_FOLDER", "")
    monkeypatch.setattr(company, "setting", lambda name, default="": "")
    names = {t["function"]["name"] for t in solomon_brain._tools()}
    assert not company.NAMES & names
    assert "START HERE" not in solomon_brain._guard_prompt()
