"""Command-line interface for Solomon: its server, and the computer step by step."""

from __future__ import annotations

import click

import solomon
from solomon.cli.act_cmd import COMMANDS
from solomon.cli.gui_cmd import gui
from solomon.cli.serve import serve


@click.group(help="Solomon: control your computer by voice.")
@click.version_option(version=solomon.__version__, prog_name="solomon")
@click.option("--verbose", is_flag=True, default=False, help="Enable debug logging")
@click.option("--quiet", is_flag=True, default=False, help="Suppress non-error output")
def cli(verbose: bool, quiet: bool) -> None:
    """Top-level CLI group."""
    from solomon.cli.log_config import setup_logging

    setup_logging(verbose=verbose, quiet=quiet)


cli.add_command(serve, "serve")
cli.add_command(gui, "gui")
for _command in COMMANDS:
    cli.add_command(_command)


def main() -> None:
    """Entry point registered as ``solomon`` console script."""
    cli()


__all__ = ["cli", "main"]
