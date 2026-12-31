COMPOSE := docker compose --env-file env/.env

.PHONY: all down build db-ps db-logs db-migrate api test test-acceptance test-fast lint web-dev web-build web-test web-lint web-gen-types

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

web-dev:
	npm --prefix web run dev

web-build:
	npm --prefix web run build

web-test:
	npm --prefix web test

web-lint:
	npm --prefix web run lint

web-gen-types:
	@tmp_spec=$$(mktemp "$${TMPDIR:-/tmp}/dilligence-openapi.XXXXXX.json"); \
	trap 'rm -f "$$tmp_spec"' EXIT; \
	if curl -fsS http://localhost:8000/openapi.json -o "$$tmp_spec" 2>/dev/null; then \
		echo "Using running API at http://localhost:8000/openapi.json"; \
	else \
		echo "Exporting OpenAPI schema from FastAPI container..."; \
		$(COMPOSE) run --rm --no-deps --entrypoint python api -c "import json; from sw.api.main import app; print(json.dumps(app.openapi()))" > "$$tmp_spec"; \
	fi; \
	npm --prefix web run gen:api -- "$$tmp_spec"
