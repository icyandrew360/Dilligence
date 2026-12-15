COMPOSE := docker compose --env-file env/.env

.PHONY: db-up db-down db-ps db-logs api test lint

db-up:
	$(COMPOSE) up -d

db-down:
	$(COMPOSE) down

db-ps:
	$(COMPOSE) ps

db-logs:
	$(COMPOSE) logs -f

api:
	uvicorn dilligence.api.main:app --reload --host 0.0.0.0 --port 8000

test:
	pytest

lint:
	ruff check src tests
