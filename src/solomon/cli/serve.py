"""``solomon serve`` -- start Solomon's server on this computer."""

from __future__ import annotations

import click


@click.command()
@click.option("--port", default=8000, show_default=True, help="Port to listen on.")
def serve(port: int) -> None:
    """Start Solomon's server (the brain and the built HUD).

    It listens on 127.0.0.1 only and answers requests from this computer only.
    The AI provider comes from SOLOMON_PROVIDER and its key in
    ~/.openjarvis/cloud-keys.env (the desktop app loads that file first).
    """
    try:
        import uvicorn
    except ImportError as exc:
        raise click.ClickException(
            'The server needs its extra: pip install -e ".[server]"'
        ) from exc

    from solomon.server.app import create_app

    app = create_app()
    click.echo(f"Solomon server on http://127.0.0.1:{port}")
    uvicorn.run(app, host="127.0.0.1", port=port, log_level="info")
