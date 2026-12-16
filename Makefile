.PHONY: sync lint format typecheck test smoke showdown

UV ?= uv

sync:
	$(UV) sync --all-groups

lint:
	$(UV) run ruff check .
	$(UV) run ruff format --check .

format:
	$(UV) run ruff format .
	$(UV) run ruff check --fix .

typecheck:
	$(UV) run mypy

test:
	$(UV) run pytest -m "not integration"

showdown:
	./scripts/start-showdown.sh

smoke: showdown
	$(UV) run pytest -m integration -o addopts=
