# Dilligence

A multi-module quantitative investment research platform specializing in point-in-time equity research & portfolio construction.

## Architecture Foundation

- **PostgreSQL** (`dilligence`): Relational metadata, security master, corporate actions, universe definitions, and OLTP state.
- **ClickHouse** (`dilligence_ts`): High-throughput time-series market data, point-in-time fundamentals, and analytical workloads.
- **Layered Vertical Slice Layout (`sw/`)**:
  - `sw/core/`: Domain-agnostic platform infrastructure (`config`, `hashing`, `database/`, `audit/`, `ingestion/`).
  - `sw/<domain>/` (starting with `sw/security_master/`):
    - `domain/`: Pure Pydantic models, enums, domain exceptions, and deterministic policies (zero `psycopg`/SQL/HTTP).
    - `persistence/`: Concrete PostgreSQL repositories, PIT read-query gateways, advisory locks, error translation, and `UnitOfWork`.
    - `application/`: Use-case orchestration (`SecurityMasterCurationService`, `ResolutionService`, `LineageService`, `UniverseService`, `CorporateActionApplicationService`) and DTOs (zero raw SQL/`psycopg`).
    - `ingestion/`: External connectors, normalization, reconciliation, ingestion-state storage, and batch pipelines.
  - `sw/api/`: Thin FastAPI HTTP delivery layer (`main.py`, pluggable RFC 9457 `errors.py`, `dependencies/`, `schemas/`, `routes/`) delegating exclusively to application services.
  - `sw/cli/`: Thin CLI delivery layer (`python -m sw.cli.security_master` and compatibility shim `python -m sw.security_master.ingestion`).
- **Tests (`tests/`)**: Unit, integration, AST architecture-boundary (`tests/core/test_architecture_boundaries.py`), and full-stack acceptance suites (`tests/acceptance/`).
