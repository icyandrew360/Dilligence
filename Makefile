COMPOSE := docker compose --env-file env/.env

.PHONY: all down db-ps db-logs api test lint

all:
	$(COMPOSE) up -d

down:
	$(COMPOSE) down

db-ps:
	$(COMPOSE) ps

db-logs:
	$(COMPOSE) logs -f

api:
	uvicorn sw.database.api.main:app --reload --host 0.0.0.0 --port 8000

test:
	pytest

lint:
	ruff check sw tests
