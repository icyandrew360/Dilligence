COMPOSE := docker compose --env-file env/.env

.PHONY: all down build db-ps db-logs api test lint

all:
	$(COMPOSE) up -d

down:
	$(COMPOSE) down

build:
	$(COMPOSE) --profile test build

db-ps:
	$(COMPOSE) ps

db-logs:
	$(COMPOSE) logs -f

api:
	$(COMPOSE) up api

test:
	$(COMPOSE) run --rm test

lint:
	ruff check sw tests
