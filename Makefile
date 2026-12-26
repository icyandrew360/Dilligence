COMPOSE := docker compose --env-file env/.env

.PHONY: all down build db-ps db-logs db-migrate api test test-acceptance test-fast lint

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

db-migrate:
	@for f in infra/postgres/init/*.sql; do \
		echo "Applying $$f..."; \
		$(COMPOSE) exec -T postgres sh -c 'psql -v ON_ERROR_STOP=1 -U "$$POSTGRES_USER" -d "$$POSTGRES_DB"' < "$$f" || exit 1; \
	done

api:
	$(COMPOSE) up api

test:
	$(COMPOSE) run --rm test

test-acceptance:
	$(COMPOSE) run --rm test pytest -m acceptance

test-fast:
	$(COMPOSE) run --rm test pytest -m "not acceptance"

lint:
	ruff check sw tests
