"""Tests for the CLI skeleton."""

from __future__ import annotations

import io
import sys
from unittest import mock

from click.testing import CliRunner

import solomon
from solomon.cli import cli, main


class TestMainEntryPoint:
    """Tests for the ``solomon`` console script entry point."""

    def test_main_runs_the_cli_and_leaves_the_streams_alone(self) -> None:
        stdout_mock = mock.MagicMock(spec=io.TextIOWrapper)
        with (
            mock.patch.object(sys, "stdout", stdout_mock),
            mock.patch("solomon.cli.cli") as cli_mock,
        ):
            main()
        stdout_mock.reconfigure.assert_not_called()
        cli_mock.assert_called_once()


class TestCLI:
    def test_help(self) -> None:
        result = CliRunner().invoke(cli, ["--help"])
        assert result.exit_code == 0
        assert "Solomon" in result.output

    def test_version(self) -> None:
        result = CliRunner().invoke(cli, ["--version"])
        assert result.exit_code == 0
        assert solomon.__version__ in result.output

    def test_the_commands(self) -> None:
        assert sorted(cli.commands) == [
            *(
                "answer",
                "attach",
                "click",
                "gui",
                "keys",
                "look",
                "open",
                "save-image",
                "serve",
                "show",
                "type",
            )
        ]
