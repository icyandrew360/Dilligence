# Dilligence
## (Formerly DrewDilligence)
A multi-module quantitative investment research platform specializing in point-in-time equity research & portfolio construction.

## Architecture Foundation

- **PostgreSQL** (`dilligence`): Relational metadata, security master, corporate actions, universe definitions, and OLTP state.
- **ClickHouse** (`dilligence_ts`): High-throughput time-series market data, point-in-time fundamentals, and analytical workloads.
- **FastAPI** (`src/dilligence/api`): Async HTTP API connected to both PostgreSQL (`psycopg` async pool) and ClickHouse (`clickhouse-connect` async client with Arrow/Polars helpers).
 