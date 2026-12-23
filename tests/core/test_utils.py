"""Tests for solomon.core.utils."""

from __future__ import annotations

from subprocess import CalledProcessError
from unittest.mock import patch

import pytest

from solomon.core.utils import open_path


class TestOpenPath:
    """Opening an app or file must not claim success when the system refused."""

    TARGET = "/Applications/Safari.app"

    def test_uses_open_without_a_shell(self) -> None:
        with (
            patch("solomon.core.utils.subprocess.run") as run,
        ):
            open_path(self.TARGET)

        assert run.call_args.args[0] == ["open", self.TARGET]
        assert run.call_args.kwargs["check"] is True

    def test_refused_open_raises(self) -> None:
        with (
            patch(
                "solomon.core.utils.subprocess.run",
                side_effect=CalledProcessError(1, "open"),
            ),
            pytest.raises(CalledProcessError),
        ):
            open_path(self.TARGET)
