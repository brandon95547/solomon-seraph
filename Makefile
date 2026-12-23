.PHONY: setup test lint format app

# Mirrors .github/workflows/ci.yml so `make test` matches CI locally.

setup:
	uv sync --extra dev

test:
	uv run pytest tests/ -n auto -q --tb=short

lint:
	uv run ruff check src/ tests/ macapp/
	uv run ruff format --check src/ tests/ macapp/

format:
	uv run ruff format src/ tests/ macapp/

# Solomon.app in Applications. Not rebuilt when nothing changed (see macapp/build.py).
app:
	.venv/bin/python macapp/build.py
