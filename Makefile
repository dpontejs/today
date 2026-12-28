.PHONY: install test lint fmt dev

install:
	uv sync

# The layout tests need a browser once: uv run playwright install chromium
test:
	uv run pytest

lint:
	uv run ruff check
	uv run ruff format --check
	uv run mypy

fmt:
	uv run ruff format
	uv run ruff check --fix

dev:
	COOKIE_SECURE=false uv run --env-file .env uvicorn today.app:from_env --factory --reload --port 8000
