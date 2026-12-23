"""Shared fixtures: an isolated Solomon home."""

from __future__ import annotations

import os
import shutil
import tempfile
from pathlib import Path

import pytest

# Set BEFORE importing solomon: modules resolve files under the home directory
# (owner.key, solomon.db, voiceid) at import time, so without this the first
# import would bind them to the developer's real ~/.openjarvis.
_MISSING = object()
_ORIGINAL_OPENJARVIS_HOME = os.environ.get("OPENJARVIS_HOME", _MISSING)
_TEST_HOME = Path(tempfile.mkdtemp(prefix="solomon-test-home-"))
_TEST_HOME_CLEANED = False
os.environ["OPENJARVIS_HOME"] = str(_TEST_HOME)

from solomon.server import local_only  # noqa: E402


def _cleanup_test_home() -> None:
    """Restore import-time process state exactly once (also after --collect-only)."""
    global _TEST_HOME_CLEANED

    if _TEST_HOME_CLEANED:
        return
    _TEST_HOME_CLEANED = True
    shutil.rmtree(_TEST_HOME, ignore_errors=True)
    if _ORIGINAL_OPENJARVIS_HOME is _MISSING:
        os.environ.pop("OPENJARVIS_HOME", None)
    else:
        os.environ["OPENJARVIS_HOME"] = str(_ORIGINAL_OPENJARVIS_HOME)


def pytest_unconfigure(config: pytest.Config) -> None:
    _cleanup_test_home()


@pytest.fixture(scope="session", autouse=True)
def _cleanup_session_test_home():
    yield
    _cleanup_test_home()


@pytest.fixture(autouse=True)
def _isolated_openjarvis_home(monkeypatch: pytest.MonkeyPatch) -> None:
    """Re-assert the test home every test, whatever changed it."""
    monkeypatch.setenv("OPENJARVIS_HOME", str(_TEST_HOME))


@pytest.fixture(autouse=True)
def _testclient_is_local():
    """TestClient sends Host: testserver; treat it as this computer so the
    local-only guard bites only in tests that send another Host on purpose.
    Not via monkeypatch: some fixtures call monkeypatch.undo() mid-test."""
    local_only.LOCAL_HOSTS.add("testserver")
    yield
    local_only.LOCAL_HOSTS.discard("testserver")


@pytest.fixture(autouse=True)
def _model_calls_use_the_tests_stubs():
    """Model calls go through model_http's kept connection; tests stub
    httpx.post / httpx.stream. Sent on to those, so a stub is always what answers
    and no test opens a connection to a provider."""
    import httpx

    from solomon.server import model_http

    real = model_http.post, model_http.stream
    model_http.post = lambda url, **kw: httpx.post(url, **kw)
    model_http.stream = lambda method, url, **kw: httpx.stream(method, url, **kw)
    yield
    model_http.post, model_http.stream = real
