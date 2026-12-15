
## Quickstart

It is recommended that you use a virtual environment.

### 1. Environment Configuration

Copy the template if you don't already have `env/.env`:

```bash
cp env/.env.example env/.env
```

### 2. Start PostgreSQL & ClickHouse

```bash
docker compose --env-file env/.env up -d
docker compose --env-file env/.env ps
```

Or using `make`:

```bash
make db-up
make db-ps
```

### 4. Run the API & Verify Connectivity

```bash
make api
# In another terminal:
curl http://localhost:8000/health
```

Interactive API docs are available at `http://localhost:8000/docs`.
