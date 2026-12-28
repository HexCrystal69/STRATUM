.PHONY: help lint typecheck test build gen-api up down ps smoke

UV ?= .tools/uv/uv.exe

help:
	@echo "STRATUM Phase 01 commands: lint typecheck test build gen-api up down ps smoke"

lint:
	$(UV) run ruff check packages apps/api apps/worker tests scripts
	cd apps/web && npm run lint

typecheck:
	$(UV) run mypy
	cd apps/web && npm run typecheck

test:
	$(UV) run pytest -m "not integration"
	cd apps/web && npm test

build:
	cd apps/web && npm run build

gen-api:
	bash scripts/generate_api_types.sh

up:
	docker compose up --build -d

down:
	docker compose down

ps:
	docker compose ps

smoke:
	bash scripts/smoke_phase01.sh
