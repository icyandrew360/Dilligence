# Dilligence Frontend Architecture Contract & Implementation Stories

> [!IMPORTANT]
> **How to use this document in a new chat session:**
> Hand a fresh agent **Section 1 (Architecture & Cohesion Contract)**, the **Visual Design Reference** ([`internal_doc/design/helveticaArchiveDesignSystem.md`](design/helveticaArchiveDesignSystem.md) + [`helvetica_archive_fe02_reference.jpg`](design/helvetica_archive_fe02_reference.jpg)), plus **one Story (e.g., `FE-07`)**. Every story specifies its exact Linear issue ID, dependencies, backend endpoints, file paths, reusable components to consume vs. create, cache invalidation rules, edge cases, and acceptance criteria so work across separate chats stays cohesive.
>
> **Linear Tracking (`Dilligence Frontend` · Team `IcyAndrew` / `ICY`):**
> - **When starting a story:** Move its Linear issue (`ICY-XX`) to **In Progress**.
> - **When completing a story:** After all acceptance criteria and tests pass, update this document (`[COMPLETED]` heading suffix, `* **Status**: Completed`, and Section 2 Mermaid `completed` class), move the Linear issue to **Done** (checking off acceptance criteria or posting a brief summary comment), and promote any newly unblocked downstream issues from **Backlog** to **Todo**.

---

## 1. Architecture & Cohesion Contract (Shared Across All Stories)

### 1.1 Recommended Tech Stack
To mirror the strict typing, vertical-slice modularity, and testability of `sw/`, standardize on:

* **Build & Core**: Vite + React 19 + TypeScript (`strict: true`)
* **Routing**: React Router v7 (data/URL-param driven routes so every view is deep-linkable)
* **Server State**: TanStack Query v5 (centralized query key factories + deterministic invalidation)
* **API Types**: `openapi-typescript` generated directly from FastAPI's `/openapi.json` (zero hand-duplicated DTOs)
* **UI Primitives & Styling**: Tailwind CSS + shadcn/ui (Radix primitives) styled strictly to the **Helvetica Archive** design language ([`internal_doc/design/helveticaArchiveDesignSystem.md`](design/helveticaArchiveDesignSystem.md), visual mockup [`helvetica_archive_fe02_reference.jpg`](design/helvetica_archive_fe02_reference.jpg)) for accessible forms, dialogs, drawers, tabs, and command palette
* **Data Grids**: TanStack Table v8 (+ TanStack Virtual for 1,000+ row batch/universe grids)
* **Forms & Validation**: React Hook Form + Zod (mirroring Pydantic constraints like `valid_from < valid_to`, uppercase codes, `Decimal >= 0`)
* **Graph & Charts**: React Flow (for Corporate-Action Lineage DAGs) + Recharts (for Universe composition/turnover & Replay metrics)
* **Testing**: Vitest + React Testing Library + MSW (Mock Service Worker) for API contract tests

### 1.2 Directory Structure (Vertical Slices Mirroring `sw/`)

```text
web/
├── package.json
├── vite.config.ts               # Dev proxy: /api & /health -> http://localhost:8000
├── src/
│   ├── main.tsx
│   ├── App.tsx                  # Router + QueryClientProvider + PointInTimeProvider
│   ├── core/                    # Domain-agnostic platform primitives (mirrors sw/core/)
│   │   ├── api/
│   │   │   ├── client.ts        # Typed fetch wrapper, X-Request-ID, RFC 9457 parser
│   │   │   ├── health.ts        # Live GET /health polling & diagnostics summary
│   │   │   ├── timeline.ts      # FE-17: Historical listing density for TimeMachineBar
│   │   │   ├── problem.ts       # ApiProblemError & ProblemDetail types
│   │   │   ├── queryClient.ts   # Shared TanStack Query defaults & retry policy
│   │   │   └── generated/       # Auto-generated OpenAPI schema types (do not hand-edit)
│   │   │       └── schema.d.ts
│   │   ├── context/
│   │   │   ├── PointInTimeContext.tsx  # Global as_of date & workspace mode (read/curate)
│   │   │   └── QueryKeys.ts            # Root key registry
│   │   ├── utils/
│   │   │   ├── dates.ts         # ISO YYYY-MM-DD & UTC timestamp helpers, [from, to) formatting
│   │   │   ├── formatters.ts    # CIK padding, decimal ratio formatting, uppercase normalization
│   │   │   └── csv.ts           # Safe CSV parse & export utilities
│   │   └── layout/
│   │       ├── AppShell.tsx     # Persistent sidebar, top bar, health pill, Cmd+K trigger
│   │       ├── TimeMachineBar.tsx
│   │       └── HealthStatusDrawer.tsx
│   ├── components/              # Shared reusable UI & domain-agnostic/cross-domain widgets
│   │   ├── ui/                  # shadcn/ui primitives (Button, Dialog, Drawer, Input, Badge...)
│   │   ├── data-display/
│   │   │   ├── DataTable.tsx
│   │   │   ├── StatusBadge.tsx
│   │   │   ├── EntityLinkChip.tsx
│   │   │   ├── TemporalIntervalBar.tsx
│   │   │   ├── TemporalRangeBadge.tsx
│   │   │   └── JsonDiffViewer.tsx
│   │   ├── feedback/
│   │   │   ├── ProblemAlert.tsx
│   │   │   ├── AmbiguityResolutionDialog.tsx
│   │   │   └── EmptyState.tsx
│   │   └── forms/
│   │       ├── TemporalIntervalFormFields.tsx
│   │       ├── TemporalTransitionFormFields.tsx
│   │       └── EntityRefPickers.tsx    # IssuerRef / InstrumentRef / ListingRef selectors
│   └── features/                # Vertical domain slices (no cross-feature internal imports!)
│       ├── search/              # FE-04: Global Cmd+K palette
│       ├── issuers/             # FE-05, FE-06
│       ├── instruments/         # FE-07
│       ├── listings/            # FE-08
│       ├── resolution/          # FE-09, FE-10
│       ├── universe/            # FE-11
│       ├── lineage/             # FE-12, FE-13
│       ├── filings/             # FE-14
│       └── corporate-actions/   # FE-15, FE-16
└── tests/
    ├── setup.ts                 # Vitest + MSW lifecycle
    └── mocks/                   # Reusable MSW handlers & fixture factories per domain
```

### 1.3 Cohesion & Boundary Rules (Enforce via ESLint)
1. **Strict Import Boundaries** (analogous to [`test_architecture_boundaries.py`](file:///Users/andrew/Work/Dilligence/tests/core/test_architecture_boundaries.py)):
   * `core/` may **never** import from `components/` or `features/`.
   * `components/` may import from `core/` only (never `features/`).
   * Each `features/<name>/` exposes a single `index.ts` barrel (routes + intentionally shared embeddable tabs like `EntityCorporateActionHistory` or `IssuerFilingsPanel`). Features must **never** reach into another feature's private internals.
2. **One API Module + One Query-Key Factory per Feature**:
   * Every feature slice follows the exact same internal layout:
     `api.ts` → `queries.ts` (TanStack Query hooks + `queryKeys`) → `schemas.ts` (Zod form schemas) → `components/` → `pages/` → `index.ts`.
3. **Canonical Route Map**:
   * `/` → Redirect to `/universe` (or Dashboard overview)
   * `/issuers` & `/issuers/:issuerId` (tabs: `history`, `instruments`, `filings`, `corporate-actions`)
   * `/instruments/:instrumentId` (tabs: `listings`, `identifiers`, `lineage`, `corporate-actions`)
   * `/listings/:listingId` (tabs: `tickers`, `identifiers`, `corporate-actions`)
   * `/resolve` (tabs: `single`, `batch`)
   * `/universe` (tabs: `snapshot`, `range`, `diff`)
   * `/lineage/:instrumentId`
   * `/filings` & `/filings/:filingId`
   * `/corporate-actions` (tabs: `ledger`, `apply`, `replay`)
4. **URL-First Filter State**:
   * Point-in-time dates (`as_of`), universe filters, active tabs, and ledger filters live in URL search parameters so every research view is shareable and browser Back/Forward works cleanly.
5. **RFC 9457 Error Contract**:
   * Every non-2xx HTTP response is parsed into `ApiProblemError` carrying `status`, `code`, `title`, `detail`, `constraint`, `item_index`, `matches`, `errors`, and `requestId` (from `X-Request-ID` header or `instance`).
   * Forms map `422 errors[]` directly to React Hook Form field errors; `409 ambiguous_resolution` opens `AmbiguityResolutionDialog` using `matches[]`.

---

## 2. Story Dependency Map

```mermaid
flowchart TD
    BE01["BE-01: CORS, Issuer Summaries & Pagination Headers"] --> FE01["FE-01: Scaffold, OpenAPI & API Client"]
    BE01 --> FE05["FE-05: Issuers Read & History Timeline"]
    BE01 --> FE14["FE-14: Filings Browser, PIT Cutoff & Curation"]
    BE01 --> FE15["FE-15: Corporate Action Ledger & Quarantine"]

    BE02["BE-02: Historical Listing Timeline Density API"] --> FE17["FE-17: Dynamic Time Machine Frieze & Scrubber"]

    FE01 --> FE02["FE-02: App Shell, PIT Bar & Health"]
    FE01 --> FE03["FE-03: Shared Domain UI Kit"]
    FE02 --> FE04["FE-04: Global Cmd+K Search"]
    FE03 --> FE04
    FE02 --> FE17

    FE02 --> FE05
    FE03 --> FE05
    FE05 --> FE06["FE-06: Issuer & History Curation"]
    FE05 --> FE07["FE-07: Instruments & Security IDs"]
    FE07 --> FE08["FE-08: Listings, Tickers, IDs & Delist"]

    FE02 --> FE09["FE-09: Single PIT Resolution Studio"]
    FE03 --> FE09
    FE09 --> FE10["FE-10: Batch Resolution Workbench"]

    FE02 --> FE11["FE-11: Universe Snapshot, Range & Diff"]
    FE03 --> FE11

    FE07 --> FE12["FE-12: Lineage DAG, Paths & Effective Holdings"]
    FE12 --> FE13["FE-13: Lineage Edge Curation"]

    FE05 --> FE14

    FE03 --> FE15
    FE05 --> FE15
    FE07 --> FE15
    FE08 --> FE15
    FE15 --> FE16["FE-16: CA 12-Type Wizard & Batch Replay"]

    classDef completed fill:#E6F4EA,stroke:#0F766E,color:#1C1B18,stroke-width:2px
    class BE01,BE02,FE01,FE02,FE03,FE04,FE05 completed
```

> [!TIP]
> Implement **BE-01** first (or in parallel with **FE-01–FE-03**), so OpenAPI codegen immediately picks up `/api/v1/issuers/summaries`, CORS headers, and `X-Total-Count`. Once **BE-01** and **FE-01–FE-03** are complete, five independent tracks can run in parallel across separate chats:
> 1. **Entity Hierarchy** (`FE-05 → FE-06 / FE-07 → FE-08`)
> 2. **Resolution** (`FE-09 → FE-10`)
> 3. **Universe** (`FE-11`)
> 4. **Search** (`FE-04`)
> 5. **Dynamic Time Machine Frieze** (`BE-02 → FE-17`)

---

## 3. Detailed Implementation Stories

### Epic 0: Platform Foundation & Shared Shell

---

#### BE-01: Frontend-Readiness Backend Prerequisites (CORS, Issuer Summaries & Pagination Headers) [COMPLETED]
* **Linear Issue**: `ICY-2`
* **Status**: Completed
* **Depends on**: None (small, non-breaking backend prerequisite for `FE-01`, `FE-04`, `FE-05`, `FE-14`, `FE-15`)
* **Goal**: Make the FastAPI server browser-ready and eliminate N+1 directory queries / blind offset pagination without breaking any existing API routes, schemas, or integration tests.
* **Backend Endpoints Added / Enhanced**:
  * **Middleware**: Configurable `CORSMiddleware` mounted in [`sw/api/main.py`](file:///Users/andrew/Work/Dilligence/sw/api/main.py) exposing `X-Request-ID` and `X-Total-Count`.
  * **New Endpoint**: `GET /api/v1/issuers/summaries` (same filters as `GET /api/v1/issuers`: `status`, `country`, `q`, `as_of`, `limit` 1–500, `offset`) returning a typed paginated envelope (`items`, `total`, `limit`, `offset`) where each item includes active/PIT `legal_name`, `cik`, `country`, `history_valid_from`, `history_valid_to`, and `instrument_count`.
  * **Non-Breaking Header Enhancement**: Emit `X-Total-Count` response header on existing offset-paginated list routes:
    * `GET /api/v1/issuers`
    * `GET /api/v1/issuers/{issuer_id}/filings`
    * `GET /api/v1/corporate-actions/events`
* **Files to Modify / Create**:
  * [`sw/core/config.py`](file:///Users/andrew/Work/Dilligence/sw/core/config.py): Add `cors_allow_origins: list[str] | None = None` and `cors_allow_credentials: bool = False`, plus a computed `effective_cors_origins` property that defaults to `["http://localhost:5173", "http://127.0.0.1:5173"]` when `app_env == "development"` and `[]` in `production` unless explicitly configured via `CORS_ALLOW_ORIGINS`.
  * [`sw/api/main.py`](file:///Users/andrew/Work/Dilligence/sw/api/main.py): Register FastAPI `CORSMiddleware` when `effective_cors_origins` is non-empty, with `allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"]`, `allow_headers=["Content-Type", "Authorization", "X-Request-ID"]`, and `expose_headers=["X-Request-ID", "X-Total-Count"]`.
  * [`sw/security_master/application/dto.py`](file:///Users/andrew/Work/Dilligence/sw/security_master/application/dto.py): Add pure `DomainModel` DTOs `IssuerSummary` and `IssuerSummaryPage` (keep `sw.security_master.application` free of `psycopg`/FastAPI).
  * [`sw/security_master/persistence/repositories/issuer.py`](file:///Users/andrew/Work/Dilligence/sw/security_master/persistence/repositories/issuer.py): Add `list_issuer_summaries(...)` and `count_issuers(...)` reusing the exact same filter/escape predicate helper as `list_issuers`.
  * [`sw/security_master/persistence/repositories/filing.py`](file:///Users/andrew/Work/Dilligence/sw/security_master/persistence/repositories/filing.py) & [`corporate_action_ledger.py`](file:///Users/andrew/Work/Dilligence/sw/security_master/persistence/repositories/corporate_action_ledger.py): Add matching `count_filings_by_issuer(...)` and `count_events(...)` helpers sharing filter builders with their list queries.
  * [`sw/security_master/application/curation_service.py`](file:///Users/andrew/Work/Dilligence/sw/security_master/application/curation_service.py) & Corporate Actions application service: Expose `list_issuer_summaries(...)` and paired `(items, total)` read methods executed inside a single `repeatable_read=True` read UoW so `items` and `total` come from the exact same PostgreSQL snapshot.
  * [`sw/api/schemas/security_master/issuers.py`](file:///Users/andrew/Work/Dilligence/sw/api/schemas/security_master/issuers.py): Add `IssuerSummaryResponse(ApiResponseModel)` and `IssuerSummaryPageResponse(ApiResponseModel)` (must subclass `ApiResponseModel`, never directly subclass domain/DTO models, per [`test_architecture_boundaries.py`](file:///Users/andrew/Work/Dilligence/tests/core/test_architecture_boundaries.py)).
  * [`sw/api/routes/security_master/issuers.py`](file:///Users/andrew/Work/Dilligence/sw/api/routes/security_master/issuers.py), [`filings.py`](file:///Users/andrew/Work/Dilligence/sw/api/routes/security_master/filings.py), [`corporate_actions.py`](file:///Users/andrew/Work/Dilligence/sw/api/routes/security_master/corporate_actions.py): Mount `GET /api/v1/issuers/summaries` (declared **before** `GET /api/v1/issuers/{issuer_id}` so FastAPI does not match `"summaries"` as a UUID!) and set `response.headers["X-Total-Count"] = str(total)` on the three list endpoints.
  * `tests/api/test_cors.py` (or extend `tests/api/test_error_handling.py`), [`tests/api/test_issuers.py`](file:///Users/andrew/Work/Dilligence/tests/api/test_issuers.py), [`tests/api/test_filings.py`](file:///Users/andrew/Work/Dilligence/tests/api/test_filings.py), [`tests/api/test_corporate_actions.py`](file:///Users/andrew/Work/Dilligence/tests/api/test_corporate_actions.py).
* **Design Considerations**:
  * **Middleware Ordering**: In Starlette/FastAPI, the **last** middleware added via `add_middleware(...)` executes **outermost**. Register `CORSMiddleware` *after* `RequestContextMiddleware` so preflight `OPTIONS` requests and `4xx`/`5xx` RFC 9457 error responses always include `Access-Control-Allow-Origin` and `Access-Control-Expose-Headers`.
  * **Snapshot-Consistent Total Counts**: Do **not** use `COUNT(*) OVER()` for `total` — when `offset >= total`, the query returns zero rows and `total` disappears. Instead, run a paired `SELECT COUNT(*)` + `SELECT ... LIMIT/OFFSET` inside the same `repeatable_read=True` transaction.
  * **PIT `LEFT JOIN LATERAL` Semantics for Summaries**: When `as_of` is `None`, join the active `issuer_history` row (`valid_to IS NULL`); when `as_of` is provided, join the interval where `valid_from <= as_of AND (valid_to IS NULL OR as_of < valid_to)`. Keep bare issuers (those with no history row yet) visible when no history filter (`country`/`q`) is applied by using `LEFT JOIN LATERAL`, with nullable `legal_name`/`cik`/`country`.
  * **Strict Backward Compatibility**: Leave `GET /api/v1/issuers` JSON response shape (`list[Issuer]`) completely unchanged; `GET /api/v1/issuers/summaries` is purely additive, and `X-Total-Count` is an additive header.
  * **Architecture Guardrails**: Run `pytest tests/core/test_architecture_boundaries.py` and `ruff check sw tests` to guarantee zero layer leaks.
* **Acceptance Criteria**:
  * Preflight `OPTIONS` and cross-origin `GET` from `http://localhost:5173` return `Access-Control-Allow-Origin` and expose `X-Request-ID` & `X-Total-Count`; disallowed origins do not receive CORS headers; production env defaults to no wildcard origins.
  * `GET /api/v1/issuers/summaries` returns accurate `legal_name`, `cik`, `country`, `instrument_count`, and `total` for both live (`as_of=None`) and historical `as_of` queries (including `offset >= total` returning `items: []` with the real `total`).
  * `X-Total-Count` is accurate on `GET /api/v1/issuers`, `GET /api/v1/issuers/{id}/filings`, and `GET /api/v1/corporate-actions/events`.
  * All existing unit, integration, architecture-boundary, and acceptance tests pass unchanged.

---

#### FE-01: Frontend Workspace Scaffold, OpenAPI Typegen & Typed HTTP Client [COMPLETED]
* **Linear Issue**: `ICY-3`
* **Status**: Completed
* **Depends on**: `BE-01` (recommended first so OpenAPI schema includes `/issuers/summaries` and CORS is active; can also start in parallel using Vite proxy)
* **Goal**: Establish the `web/` workspace, build/test toolchain, automated OpenAPI type generation from FastAPI, typed HTTP client with RFC 9457 error parsing, and ESLint architectural boundaries.
* **Backend Endpoints**: `GET /`, `GET /openapi.json` (dev/codegen)
* **Files to Create**:
  * `web/package.json`, `web/tsconfig.json`, `web/vite.config.ts`, `web/eslint.config.js`
  * `web/src/core/api/generated/schema.d.ts` (generated via `npm run gen:api`)
  * `web/src/core/api/problem.ts` (`ApiProblemError`, `ProblemDetail`, `isApiProblemError`)
  * `web/src/core/api/client.ts` (generic `apiRequest<T>()` + `apiRequestWithMeta<T>()` exposing `X-Request-ID` and `X-Total-Count`, query-param serializer supporting repeated array keys like `exchanges=XNAS&exchanges=XNYS`)
  * `web/src/core/api/queryClient.ts` (TanStack Query config: no auto-retry on `4xx`, retry only on transient `503`/`504`)
  * `web/src/core/utils/dates.ts`, `web/src/core/utils/formatters.ts`, `web/src/core/utils/csv.ts`
  * `web/tests/setup.ts`, `web/tests/core/client.test.ts`
  * Root [`Makefile`](file:///Users/andrew/Work/Dilligence/Makefile) targets (`web-dev`, `web-test`, `web-lint`, `web-gen-types`)
* **Reusable Primitives Introduced**:
  * `apiClient` (`get`, `getWithMeta`, `post`, `put`, `patch`) with automatic array-param encoding matching FastAPI `Query()` lists and typed header extraction (`totalCount`, `requestId`).
  * `ApiProblemError` preserving all fields from [`sw/api/schemas/common.py`](file:///Users/andrew/Work/Dilligence/sw/api/schemas/common.py) (`code`, `constraint`, `item_index`, `matches`, `errors`, `requestId`).
* **Design Considerations**:
  * FastAPI expects repeated query keys (`?exchanges=XNYS&exchanges=XNAS`), not comma-separated values — bake this into the central query serializer so no feature builds URLs manually.
  * Support both direct API origin via `VITE_API_BASE_URL` (powered by `BE-01` CORS) and same-origin Vite dev proxy (`/api` and `/health` → `http://localhost:8000`).
  * Add ESLint `no-restricted-imports` rules enforcing the `core → components → features` DAG from day one.
* **Acceptance Criteria**:
  * `npm run build`, `npm run lint`, and `npm test` pass cleanly.
  * Unit tests verify RFC 9457 `application/problem+json` parsing (404, 409 with `matches`, 422 with `errors[]`, 503), `X-Total-Count` extraction, and repeated query-param serialization.

---

#### FE-02: Application Shell, Global Point-in-Time ("Time Machine") Context & System Health Drawer [COMPLETED]
* **Linear Issue**: `ICY-4`
* **Status**: Completed
* **Depends on**: `FE-01`
* **Goal**: Build the persistent navigation layout, URL-synced global `as_of` date context, read/curate workspace mode switch, and live backend health monitor.
* **Backend Endpoints**: `GET /`, `GET /health` ([`health.py`](file:///Users/andrew/Work/Dilligence/sw/api/routes/health.py))
* **Files to Create**:
  * `web/src/core/context/PointInTimeContext.tsx`
  * `web/src/core/layout/AppShell.tsx`
  * `web/src/core/layout/SidebarNav.tsx`
  * `web/src/core/layout/TimeMachineBar.tsx`
  * `web/src/core/layout/HealthStatusDrawer.tsx`
  * `web/src/App.tsx` (route skeleton with lazy-loaded feature placeholders)
  * `web/tests/core/appShell.test.tsx`
* **Reusable Primitives Introduced**:
  * `usePointInTime()` hook returning `{ asOfDate: string | null, setAsOfDate, isHistorical, curationEnabled, setCurationEnabled }`.
  * `<CurationGuard>` wrapper that hides or disables mutation buttons cleanly when the user is in read-only research mode.
* **Design Considerations**:
  * When `as_of` is set to a past date, tint the top bar subtly (e.g., amber "PIT Mode: 2022-06-30" badge + 1-click "Return to Live") so analysts always know they are viewing historical state.
  * Poll `GET /health` softly (e.g., every 30s when tab is visible) and handle `503` gracefully (note: `GET /health` returns valid `HealthResponse` JSON even on `503`, so `HealthStatusDrawer` must parse the body on 503 to show which backing store—Postgres vs. ClickHouse—is degraded along with `latency_ms` and `error`).
  * Reserve disabled/coming-soon sidebar nav items under a "Platform Roadmap" section for Prices, Fundamentals, and Ingestion Runs per [`systemArchitecture.md`](file:///Users/andrew/Work/Dilligence/internal_doc/systemArchitecture.md).
* **Acceptance Criteria**:
  * Changing the global `as_of` date updates `?as_of=YYYY-MM-DD` in the URL and persists across sidebar navigation.
  * Health opens a drawer showing per-service `ok`, `latency_ms`, and `error` for both healthy (`200`) and degraded (`503`) MSW responses.
  * Health state should be small and unassuming, do not give it an explicit pill.

---

#### FE-03: Shared Domain Design System & Temporal UI Primitives [COMPLETED]
* **Linear Issue**: `ICY-5`
* **Status**: Completed
* **Depends on**: `FE-01`
* **Goal**: Create the reusable cross-feature UI component library tailored to bi-temporal Security Master data so every downstream story shares consistent visual semantics and behavior.
* **Backend Endpoints**: None (uses generated OpenAPI enums & `ProblemDetail` schema)
* **Files to Create**:
  * `web/src/components/ui/*` (base shadcn/ui primitives: Button, Input, Select, Dialog, Sheet/Drawer, Tabs, Badge, Tooltip, Switch, Skeleton, Toast)
  * `web/src/components/data-display/StatusBadge.tsx`
  * `web/src/components/data-display/TemporalRangeBadge.tsx`
  * `web/src/components/data-display/TemporalIntervalBar.tsx`
  * `web/src/components/data-display/EntityLinkChip.tsx`
  * `web/src/components/data-display/DataTable.tsx`
  * `web/src/components/data-display/JsonDiffViewer.tsx`
  * `web/src/components/feedback/ProblemAlert.tsx`
  * `web/src/components/feedback/AmbiguityResolutionDialog.tsx`
  * `web/src/components/feedback/EmptyState.tsx`
  * `web/src/components/forms/TemporalIntervalFormFields.tsx`
  * `web/src/components/forms/TemporalTransitionFormFields.tsx`
  * `web/tests/components/*.test.tsx`
* **Reusable Primitives Introduced**:
  * `TemporalRangeBadge`: Always formats half-open `[valid_from, valid_to)` intervals consistently (e.g., `2020-01-01 → Present` when `valid_to === null`, with tooltip explaining half-open exclusivity).
  * `TemporalIntervalBar`: Horizontal timeline track visualizing contiguous/gapped SCD2 versions for issuer history, tickers, and identifiers, highlighting the current `as_of` cursor date.
  * `EntityLinkChip`: Renders `[Icon] Label (short UUID)` with 1-click copy and navigation to `/issuers/:id`, `/instruments/:id`, `/listings/:id`, `/lineage/:id`, or `/filings/:id`.
  * `DataTable`: Standardized sortable, filterable table with client/server pagination modes, loading skeletons, and built-in "Export CSV / JSON" toolbar slot.
  * `ProblemAlert` & `AmbiguityResolutionDialog`: Renders structured RFC 9457 errors, copyable `X-Request-ID`, DB `constraint` badges, and interactive candidate selection on `409 ambiguous_resolution`.
  * `TemporalIntervalFormFields` / `TemporalTransitionFormFields`: Shared React Hook Form fieldsets enforcing `valid_from < valid_to` and `effective_date < valid_to` + `require_active` toggle.
* **Design Considerations**:
  * Centralize enum color/label maps (`IssuerStatus`, `InstrumentStatus`, `ListingStatus`, `SecurityType`, `DelistingReason`, `CorporateActionStatus`, `CorporateActionType`, `LineageEventType`, `AffectedEntityRole`) inside `StatusBadge.tsx` so status semantics never drift across pages.
  * Format UUIDs consistently (truncated `8-char` monospace with full-UUID tooltip + copy button).
* **Acceptance Criteria**:
  * Unit tests cover half-open temporal formatting, `valid_from >= valid_to` validation errors, `DataTable` CSV export, and `AmbiguityResolutionDialog` match selection callback.

---

#### FE-04: Global Quick-Jump Command Palette (`Cmd+K`) [COMPLETED]
* **Linear Issue**: `ICY-6`
* **Status**: Completed
* **Depends on**: `FE-02`, `FE-03`
* **Goal**: Provide instant universal lookup from anywhere in the app to jump directly to an Issuer, Instrument, or Listing using any external identifier, ticker, CIK, or company name.
* **Backend Endpoints**:
  * `GET /api/v1/resolve/ticker/matches`
  * `GET /api/v1/resolve/identifier`
  * `GET /api/v1/resolve/issuer/cik/{cik}`
  * `GET /api/v1/issuers/summaries?q=...` (from `BE-01`, returning inline `legal_name` & `cik` in one call)
* **Files to Create**:
  * `web/src/features/search/api.ts`
  * `web/src/features/search/detectQueryKind.ts` (heuristics: 1–10 digits / `CIK...` → CIK; 12-char alphanumeric → ISIN/FIGI; 9-char → CUSIP; 7-char → SEDOL; short uppercase token → Ticker; free text → Issuer search)
  * `web/src/features/search/components/CommandPalette.tsx`
  * `web/src/features/search/index.ts`
  * `web/tests/features/search/commandPalette.test.tsx`
* **Reusable Components Consumed**: `EntityLinkChip`, `StatusBadge`, `usePointInTime()`.
* **Design Considerations**:
  * Debounce queries (250ms) and cancel stale in-flight requests via `AbortSignal` from TanStack Query.
  * Use `as_of` from `usePointInTime()` (falling back to today's ISO date for `/resolve/*` endpoints which require `as_of`).
  * Allow explicit prefix overrides (`cik:0000320193`, `isin:US0378331005`, `ticker:AAPL`) when users want exact scheme targeting, and gracefully ignore `404` on secondary speculative lookups without firing error toasts.
* **Acceptance Criteria**:
  * `Cmd+K` / `Ctrl+K` opens the modal, keyboard arrows navigate grouped results (Issuers, Listings/Tickers, Identifiers), and `Enter` routes to the target detail page.

---

### Epic 1: Security Master Registry & Entity Workbench

---

#### FE-05: Issuer Directory, Detail Overview & Temporal History Timeline (Read-Only) [COMPLETED]
* **Linear Issue**: `ICY-7`
* **Status**: Completed
* **Depends on**: `BE-01`, `FE-02`, `FE-03`
* **Goal**: Enable browsing, searching, and inspecting Issuers alongside their full SCD2 legal name, CIK, and country history.
* **Backend Endpoints**:
  * `GET /api/v1/issuers/summaries` (`status`, `country`, `q`, `as_of`, `limit`, `offset` — from `BE-01`)
  * `GET /api/v1/issuers/{issuer_id}`
  * `GET /api/v1/issuers/{issuer_id}/history` (`as_of`)
  * `GET /api/v1/issuers/{issuer_id}/history/active`
* **Files to Create**:
  * `web/src/features/issuers/api.ts`
  * `web/src/features/issuers/queries.ts` (`issuerKeys`: `all`, `summaries(filters)`, `detail(id)`, `history(id, asOf)`, `activeHistory(id)`)
  * `web/src/features/issuers/components/IssuerFiltersBar.tsx`
  * `web/src/features/issuers/components/IssuerHistoryTimeline.tsx`
  * `web/src/features/issuers/pages/IssuersListPage.tsx`
  * `web/src/features/issuers/pages/IssuerDetailPage.tsx` (tabbed shell exposing slots for Instruments, Filings, Corporate Actions)
  * `web/src/features/issuers/index.ts`
  * `web/tests/features/issuers/issuersRead.test.tsx`
* **Reusable Components Consumed**: `DataTable`, `StatusBadge`, `TemporalIntervalBar`, `TemporalRangeBadge`, `EntityLinkChip`, `ProblemAlert`, `usePointInTime()`.
* **Design Considerations**:
  * Consume `GET /api/v1/issuers/summaries` (from `BE-01`) so the directory table displays `legal_name`, `cik`, `country`, `instrument_count`, and exact server-side pagination (`Page X of Y` using `total`, `limit`, `offset`) in a single request with zero N+1 fan-out. Handle bare issuers (where `legal_name` is `null`) with an italicized `"No active history"` fallback badge.
  * Structure `IssuerDetailPage` with declarative tab outlets so `FE-07` (Instruments), `FE-14` (Filings), and `FE-15` (Corporate Actions) plug into it cleanly without rewriting the page layout.
* **Acceptance Criteria**:
  * Filtering by `status`, `country`, `q`, and global `as_of` updates URL params, triggers `GET /api/v1/issuers/summaries`, and displays exact total counts and page navigation.
  * `IssuerHistoryTimeline` renders both the visual interval bar and chronological table, clearly marking the active interval and `as_of` highlighted row.

---

#### FE-06: Issuer & Temporal History Curation Workflows
* **Linear Issue**: `ICY-10`
* **Depends on**: `FE-05`
* **Goal**: Provide full data-steward creation, status update, and SCD2 temporal maintenance workflows for Issuers and Issuer History.
* **Backend Endpoints**:
  * `POST /api/v1/issuers/with-history` (primary flow) & `POST /api/v1/issuers` (advanced toggle)
  * `PATCH /api/v1/issuers/{issuer_id}`
  * `POST /api/v1/issuers/{issuer_id}/history`
  * `POST /api/v1/issuers/{issuer_id}/history/transition`
  * `POST /api/v1/issuers/{issuer_id}/history/close`
* **Files to Create**:
  * `web/src/features/issuers/schemas.ts`
  * `web/src/features/issuers/mutations.ts`
  * `web/src/features/issuers/components/CreateIssuerDrawer.tsx`
  * `web/src/features/issuers/components/EditIssuerStatusDialog.tsx`
  * `web/src/features/issuers/components/IssuerHistoryMutationDrawers.tsx` (Add Interval, Transition/Rename, Close Active)
  * `web/tests/features/issuers/issuersMutations.test.tsx`
* **Reusable Components Consumed**: `CurationGuard`, `TemporalIntervalFormFields`, `TemporalTransitionFormFields`, `ProblemAlert`.
* **Design Considerations**:
  * Default "New Issuer" to atomic `POST /issuers/with-history` (with an "Advanced: create bare issuer without history" checkbox) so curators rarely create orphan issuers.
  * On `POST /history/transition`, pre-fill `legal_name`, `cik`, and `country` from the current active history record so renaming only requires editing the changed field + picking `effective_date`.
  * **Cache Invalidation**: Mutations must invalidate `issuerKeys.detail(issuerId)`, `issuerKeys.history(issuerId)`, `issuerKeys.activeHistory(issuerId)`, and `issuerKeys.summaries(...)`.
  * Guard against strict `ApiPatchModel` rules: never send `status: null` in `PATCH`; send only dirty fields.
* **Acceptance Criteria**:
  * All curation buttons respect `<CurationGuard>`.
  * `409 temporal_overlap` and `422 validation_error` responses render inline without closing the drawer or losing user input.

---

#### FE-07: Instrument Workbench & Security Identifier Lifecycle
* **Linear Issue**: `ICY-11`
* **Depends on**: `FE-05`
* **Goal**: Display and curate financial instruments under an issuer, primary-instrument designation, and temporal instrument-level identifiers (`ISIN`, `CUSIP`, `FIGI_COMPOSITE`).
* **Backend Endpoints**:
  * `GET /api/v1/issuers/{issuer_id}/instruments`
  * `POST /api/v1/issuers/{issuer_id}/instruments`
  * `GET /api/v1/instruments/{instrument_id}`
  * `PATCH /api/v1/instruments/{instrument_id}`
  * `POST /api/v1/issuers/{issuer_id}/instruments/{instrument_id}/set-primary`
  * `GET /api/v1/instruments/{instrument_id}/identifiers` (`identifier_type`, `as_of`)
  * `POST /api/v1/instruments/{instrument_id}/identifiers`
  * `POST /api/v1/instruments/{instrument_id}/identifiers/transition`
  * `POST /api/v1/instruments/{instrument_id}/identifiers/close`
  * `POST /api/v1/security-identifiers/{identifier_id}/close`
* **Files to Create**:
  * `web/src/features/instruments/api.ts`
  * `web/src/features/instruments/queries.ts` (`instrumentKeys`)
  * `web/src/features/instruments/mutations.ts`
  * `web/src/features/instruments/schemas.ts`
  * `web/src/features/instruments/components/IssuerInstrumentsTab.tsx` (exported via `index.ts` for `IssuerDetailPage`)
  * `web/src/features/instruments/components/InstrumentFormDrawer.tsx` (Create with `replace_primary` toggle & Edit PATCH)
  * `web/src/features/instruments/components/SecurityIdentifiersPanel.tsx` (type filter, `TemporalIntervalBar` grouped by scheme, Add/Transition/Close drawers)
  * `web/src/features/instruments/pages/InstrumentDetailPage.tsx` (breadcrumb `Issuer → Instrument`, tabs for Listings, Security Identifiers, Lineage, Corporate Actions)
  * `web/src/features/instruments/index.ts`
  * `web/tests/features/instruments/instruments.test.tsx`
* **Reusable Components Consumed**: `DataTable`, `StatusBadge`, `EntityLinkChip`, `TemporalIntervalBar`, `TemporalIntervalFormFields`, `TemporalTransitionFormFields`, `ProblemAlert`, `CurationGuard`.
* **Design Considerations**:
  * **Multi-Active Identifier Disambiguation**: Because an instrument can occasionally have overlapping/multiple identifiers of the same type or require targeted closure, provide two closure UX paths: row-level "Close this interval" (`POST /security-identifiers/{identifier_id}/close`) and scheme-level "Close active by type/value" (`POST /instruments/{id}/identifiers/close`).
  * Similarly, in the Identifier Transition form, let the user optionally pick a specific `previous_identifier_id` from currently active rows (mutually exclusive with `previous_value`, enforced by Zod).
  * Promoting a primary instrument (`set-primary`) invalidates both `instrumentKeys.byIssuer(issuerId)` and `instrumentKeys.detail(id)` so the previous primary badge updates immediately.
* **Acceptance Criteria**:
  * Users can navigate `Issuer → Instruments Tab → Instrument Detail`, create/edit instruments, promote primary, and add/transition/close `ISIN`/`CUSIP`/`FIGI_COMPOSITE` intervals.

---

#### FE-08: Exchange Listings, Temporal Tickers, Listing Identifiers & Delist Wizard
* **Linear Issue**: `ICY-14`
* **Depends on**: `FE-07`
* **Goal**: Display and curate exchange listings, primary-listing promotion, atomic delisting with cascading closures, temporal ticker timelines, and venue-level identifiers (`SEDOL`, `RIC`, `BBG_TICKER`, `FIGI_EXCHANGE`).
* **Backend Endpoints**:
  * `GET /api/v1/instruments/{instrument_id}/listings`
  * `POST /api/v1/instruments/{instrument_id}/listings`
  * `POST /api/v1/instruments/{instrument_id}/listings/with-ticker`
  * `GET /api/v1/listings/{listing_id}`
  * `PATCH /api/v1/listings/{listing_id}`
  * `POST /api/v1/instruments/{instrument_id}/listings/{listing_id}/set-primary`
  * `POST /api/v1/listings/{listing_id}/delist`
  * `GET /api/v1/listings/{listing_id}/tickers` (`as_of`), `GET .../tickers/active`, `POST .../tickers`, `POST .../tickers/transition`, `POST .../tickers/close`
  * `GET /api/v1/listings/{listing_id}/identifiers` (`identifier_type`, `as_of`), `POST .../identifiers`, `POST .../identifiers/transition`, `POST .../identifiers/close`, `POST /api/v1/listing-identifiers/{listing_identifier_id}/close`
* **Files to Create**:
  * `web/src/features/listings/api.ts`
  * `web/src/features/listings/queries.ts` (`listingKeys`)
  * `web/src/features/listings/mutations.ts`
  * `web/src/features/listings/schemas.ts`
  * `web/src/features/listings/components/InstrumentListingsTab.tsx` (exported for `InstrumentDetailPage`)
  * `web/src/features/listings/components/CreateListingDrawer.tsx` (supports atomic `with-ticker` mode & `replace_primary`)
  * `web/src/features/listings/components/EditListingDrawer.tsx` (note: `exchange` is immutable after creation — render read-only)
  * `web/src/features/listings/components/DelistListingDialog.tsx` (`delisted_date`, `reason`, `close_active_tickers`, `close_active_identifiers`)
  * `web/src/features/listings/components/ListingTickersPanel.tsx`
  * `web/src/features/listings/components/ListingIdentifiersPanel.tsx`
  * `web/src/features/listings/pages/ListingDetailPage.tsx` (breadcrumb `Issuer → Instrument → Listing`)
  * `web/src/features/listings/index.ts`
  * `web/tests/features/listings/listings.test.tsx`
* **Reusable Components Consumed**: `DataTable`, `StatusBadge`, `EntityLinkChip`, `TemporalIntervalBar`, `TemporalIntervalFormFields`, `TemporalTransitionFormFields`, `ProblemAlert`, `CurationGuard`.
* **Design Considerations**:
  * In `CreateListingDrawer`, mirror [`ListingWithTickerCreateRequest`](file:///Users/andrew/Work/Dilligence/sw/api/schemas/security_master/listings.py): require `ticker_valid_from` when `listed_date` is empty, and validate `listed_date <= delisted_date`.
  * In `DelistListingDialog`, show a clear confirmation preview summarizing what will be closed (active ticker + active listing identifiers) and invalidate `listingKeys.detail`, `listingKeys.tickers`, `listingKeys.identifiers`, and `listingKeys.byInstrument` upon completion.
  * Uppercase-normalize `exchange`, `currency`, `ticker`, and `identifier_value` on blur/submit to match `UpperCodeStr`.
* **Acceptance Criteria**:
  * Full CRUD + temporal transitions/closures work for listings, tickers, and listing identifiers; delisting updates status, `delisted_date`, and closes child timelines in UI state immediately.

---

### Epic 2: Point-in-Time Resolution & Survivorship-Bias-Free Universe

---

#### FE-09: Single-Security PIT Resolution Studio & Cross-Exchange Disambiguator
* **Linear Issue**: `ICY-8`
* **Depends on**: `FE-02`, `FE-03`
* **Goal**: Give researchers an interactive tool to resolve a Ticker, multi-scheme Identifier, or SEC CIK at any historical date into canonical internal UUIDs and PIT context.
* **Backend Endpoints**:
  * `GET /api/v1/resolve/ticker`
  * `GET /api/v1/resolve/ticker/matches`
  * `GET /api/v1/resolve/identifier`
  * `GET /api/v1/resolve/issuer/cik/{cik}`
* **Files to Create**:
  * `web/src/features/resolution/api.ts`
  * `web/src/features/resolution/queries.ts` (`resolutionKeys`)
  * `web/src/features/resolution/components/SingleResolverPanel.tsx` (sub-tabs: Ticker | Identifier | CIK)
  * `web/src/features/resolution/components/PreferredExchangesInput.tsx` (reusable ordered tag input for `preferred_exchanges` — also reused in `FE-10` and `FE-11`)
  * `web/src/features/resolution/components/ResolvedSecurityCard.tsx` (structured card displaying `issuer_id`, `instrument_id`, `listing_id`, matched scheme/interval, exchange/currency/ticker, security type, legal name, CIK, country + deep-link buttons)
  * `web/src/features/resolution/components/ResolvedIssuerCard.tsx` (shows PIT issuer details + expandable `instruments[]` list)
  * `web/src/features/resolution/pages/ResolutionStudioPage.tsx` (tabs: Single | Batch)
  * `web/src/features/resolution/index.ts`
  * `web/tests/features/resolution/singleResolution.test.tsx`
* **Reusable Components Consumed**: `EntityLinkChip`, `StatusBadge`, `TemporalRangeBadge`, `ProblemAlert`, `AmbiguityResolutionDialog`, `usePointInTime()`.
* **Design Considerations**:
  * Sync lookup form fields (`mode`, `value`, `scheme`, `as_of`, `exchange`, `resolve_canonical_listing`, `preferred_exchanges`) to URL search params so analysts can bookmark or share exact PIT resolution queries.
  * When `GET /resolve/ticker` returns `409 ambiguous_resolution` with `matches[]`, open `AmbiguityResolutionDialog` (or show an inline comparison table via `/resolve/ticker/matches`) so clicking a candidate populates `exchange` and re-resolves deterministically.
  * Export `PreferredExchangesInput` (or place it in `components/forms/`) so `FE-10` and `FE-11` share the exact same ordered MIC input widget.
* **Acceptance Criteria**:
  * All 8 `ResolutionIdentifierType` schemes work; `404` renders a clear "Not active / Not found on `<as_of>`" state; `409` ambiguity displays selectable exchange candidates.

---

#### FE-10: Batch Resolution Workbench (CSV Upload / Paste-In)
* **Linear Issue**: `ICY-12`
* **Depends on**: `FE-09`
* **Goal**: Enable high-throughput PIT resolution of up to 1,000 tickers or mixed-scheme identifiers in a single workflow with match-rate analytics and CSV/JSON export.
* **Backend Endpoints**:
  * `POST /api/v1/resolve/tickers/batch`
  * `POST /api/v1/resolve/identifiers/batch`
* **Files to Create**:
  * `web/src/features/resolution/components/BatchResolverPanel.tsx`
  * `web/src/features/resolution/components/BatchInputEditor.tsx` (CSV drag-and-drop + raw CSV/TSV paste + downloadable template CSV)
  * `web/src/features/resolution/components/BatchResultsTable.tsx` (virtualized 1,000-row table preserving exact input index)
  * `web/tests/features/resolution/batchResolution.test.tsx`
* **Reusable Components Consumed**: `DataTable`, `EntityLinkChip`, `ProblemAlert`, `PreferredExchangesInput`, `core/utils/csv.ts`.
* **Design Considerations**:
  * Enforce the backend cap (`MAX_RESOLUTION_BATCH_SIZE = 1000`): if a user uploads >1,000 rows, display a clear validation banner (or offer optional sequential client-side chunking with progress bar).
  * Show KPI strip: **Total Submitted**, **Matched (%)**, **Unmatched (`null`)**, plus quick filter pills (`All | Matched | Unmatched`).
  * Highlight the exact offending row when the API returns `409 ambiguous_resolution` with `item_index` (0-based) or `422` validation errors referencing `keys.<idx>`.
  * Offer a "Default `as_of_date`" fallback field for CSVs that omit the date column.
* **Acceptance Criteria**:
  * Uploading a CSV of tickers or mixed identifiers posts the exact `BatchTickerResolveRequest` / `BatchIdentifierResolveRequest` schema, preserves row ordering, flags `null` rows cleanly, and exports an enriched CSV containing canonical UUIDs.

---

#### FE-11: Survivorship-Bias-Free Universe Explorer, Range View & Diff Lab
* **Linear Issue**: `ICY-9`
* **Depends on**: `FE-02`, `FE-03` (and optionally shares `PreferredExchangesInput` from `FE-09`)
* **Goal**: Provide quantitative researchers with survivorship-bias-free universe construction, historical range auditing, and two-date turnover/diff comparison.
* **Backend Endpoints**:
  * `GET /api/v1/universe`
  * `GET /api/v1/universe/range`
  * `GET /api/v1/universe/diff`
* **Files to Create**:
  * `web/src/features/universe/api.ts`
  * `web/src/features/universe/queries.ts` (`universeKeys`)
  * `web/src/features/universe/components/UniverseFilterSidebar.tsx` (`exchanges`, `security_types`, `currencies`, `countries`, `grain` [`listing`|`instrument`], `require_active_ticker`, `preferred_exchanges`)
  * `web/src/features/universe/components/UniverseSnapshotTab.tsx` (KPI cards + Recharts breakdown bars by Exchange/Security Type/Country + virtualized member grid + CSV export)
  * `web/src/features/universe/components/UniverseRangeTab.tsx` (`start_date`–`end_date` picker + grid highlighting subsequently delisted securities with `delisted_date` & `delisting_reason` badges)
  * `web/src/features/universe/components/UniverseDiffTab.tsx` (`from_date`–`to_date` picker + KPI cards for Added / Removed / Retained / Turnover % + Entrants & Exits tables + Exit-Reason breakdown chart)
  * `web/src/features/universe/pages/UniverseExplorerPage.tsx`
  * `web/src/features/universe/index.ts`
  * `web/tests/features/universe/universeExplorer.test.tsx`
* **Reusable Components Consumed**: `DataTable`, `StatusBadge`, `EntityLinkChip`, `ProblemAlert`, `EmptyState`, `usePointInTime()`.
* **Design Considerations**:
  * Keep `UniverseFilterSidebar` shared across all 3 tabs and URL-synced so switching from Snapshot → Range → Diff preserves the exact universe filter criteria.
  * When `grain === "instrument"`, visually explain (via tooltip) that `preferred_exchanges` breaks ties when selecting the canonical representative listing per instrument.
  * In Snapshot view, note explicitly in the UI badge that members are **survivorship-bias-free** (no future delisting fields leak into `UniverseMember`).
  * Client-side table virtualization is important since active equity universes easily exceed thousands of rows.
* **Acceptance Criteria**:
  * All three tabs query their exact endpoints with repeated query parameters, enforce `start_date <= end_date` / valid date pairs, render accurate counts/charts, and export filtered members to CSV.

---

### Epic 3: Corporate-Action Lineage & Regulatory Filings

---

#### FE-12: Interactive Lineage DAG Viewer, Path Breakdown & Effective Holdings Simulator
* **Linear Issue**: `ICY-15`
* **Depends on**: `FE-07`
* **Goal**: Visualize multi-hop corporate-action lineage graphs, trace cumulative conversion/spinoff ratios, and simulate what economic holdings an investor ends up with at a future `as_of` date.
* **Backend Endpoints**:
  * `GET /api/v1/instruments/{instrument_id}/lineage/graph`
  * `GET /api/v1/instruments/{instrument_id}/lineage/paths`
  * `GET /api/v1/instruments/{instrument_id}/lineage/effective`
  * `GET /api/v1/instruments/{instrument_id}/lineage/predecessors`
  * `GET /api/v1/instruments/{instrument_id}/lineage/successors`
* **Files to Create**:
  * `web/src/features/lineage/api.ts`
  * `web/src/features/lineage/queries.ts` (`lineageKeys`)
  * `web/src/features/lineage/utils/layoutGraph.ts` (deterministic Dagre/ELK left-to-right topological layout converting `LineageGraph.nodes` + `edges` into React Flow nodes/edges, handling `successor_instrument_id === null` terminal liquidation nodes)
  * `web/src/features/lineage/components/LineageControlsBar.tsx` (`direction`, `from_date`, `as_of`, `event_types` multi-select, `max_depth` 1–100)
  * `web/src/features/lineage/components/LineageGraphCanvas.tsx` (React Flow canvas + custom `InstrumentNode` + `TerminalLiquidationNode` + labeled `LineageEdge`)
  * `web/src/features/lineage/components/LineagePathsTable.tsx` (expandable step-by-step edge sequence, `cumulative_ratio`, `is_liquidated`)
  * `web/src/features/lineage/components/EffectiveHoldingsSimulator.tsx` (initial share quantity input, `from_date`, `as_of`, `include_spinoffs`, resulting positions & terminal liquidation card)
  * `web/src/features/lineage/components/InstrumentLineageTab.tsx` (embeddable summary + "Open Full Graph" button for `InstrumentDetailPage`)
  * `web/src/features/lineage/pages/LineageExplorerPage.tsx`
  * `web/src/features/lineage/index.ts`
  * `web/tests/features/lineage/lineageExplorer.test.tsx`
* **Reusable Components Consumed**: `EntityLinkChip`, `StatusBadge`, `DataTable`, `ProblemAlert`, `usePointInTime()`.
* **Design Considerations**:
  * **Null Successor Handling**: Mergers for cash or bankruptcies have `successor_instrument_id: null`. Synthesize a distinct visual "Terminal / Liquidated" sink node in `layoutGraph.ts` keyed by `edge.lineage_id` so those edges render clearly on the canvas.
  * Surface prominent non-blocking alert banners if `LineageGraph.truncated === true` (suggesting increasing `max_depth`) or `cycle_detected === true`.
  * Keep decimal ratios as strings/high-precision decimals when multiplying by user-entered hypothetical share counts in `EffectiveHoldingsSimulator` (avoid ugly floating-point artifacts like `0.30000000000000004`).
  * Clicking any instrument node selects it in a side inspector with a 1-click **"Re-center Graph Here"** action and 1-hop Predecessors/Successors view.
* **Acceptance Criteria**:
  * Multi-hop graphs (including spinoff branches, diamond merges, and null-successor liquidations) lay out cleanly without overlapping nodes, and all 3 views (Graph, Paths, Effective Holdings) stay synchronized with filter controls.

---

#### FE-13: Lineage Edge Curation Drawer
* **Linear Issue**: `ICY-17`
* **Depends on**: `FE-12`
* **Goal**: Allow curators to manually create, inspect, and update corporate-action lineage edges directly from the Lineage Explorer.
* **Backend Endpoints**:
  * `POST /api/v1/lineage`
  * `GET /api/v1/lineage/{lineage_id}`
  * `PATCH /api/v1/lineage/{lineage_id}`
* **Files to Create**:
  * `web/src/features/lineage/schemas.ts`
  * `web/src/features/lineage/mutations.ts`
  * `web/src/features/lineage/components/LineageEdgeDrawer.tsx` (Create & Edit modes, triggered by "+ Add Edge" button or clicking an edge on the DAG)
  * `web/tests/features/lineage/lineageMutations.test.tsx`
* **Reusable Components Consumed**: `CurationGuard`, `EntityLinkChip`, `ProblemAlert`.
* **Design Considerations**:
  * Mirror [`LineageEdgeCreateRequest`](file:///Users/andrew/Work/Dilligence/sw/api/schemas/security_master/lineage.py): validate `predecessor_instrument_id !== successor_instrument_id`, `ratio >= 0` (allow empty/`null`), and allow toggling **"Terminal Event (No Successor)"** which sets `successor_instrument_id: null`.
  * On `PATCH`, `event_type` and `effective_date` are non-nullable; only submit modified fields.
  * Invalidate `lineageKeys.all` for both predecessor and successor instruments on success so the DAG, paths, and effective holdings immediately refresh.
* **Acceptance Criteria**:
  * Self-edge attempts are caught client-side before submission; creating or editing an edge updates the live React Flow canvas immediately.

---

#### FE-14: Regulatory Filings Browser, Timestamp PIT Filter & Filing Curation
* **Linear Issue**: `ICY-13`
* **Depends on**: `BE-01`, `FE-05`
* **Goal**: Expose issuer regulatory filing histories with exact second-level `accepted_at` PIT filtering, direct SEC accession lookup, and filing create/upsert/edit workflows.
* **Backend Endpoints**:
  * `GET /api/v1/issuers/{issuer_id}/filings` (`filing_type`, `as_of` [ISO-8601 aware timestamp OR `YYYY-MM-DD`], `limit`, `offset`, plus `X-Total-Count` header from `BE-01`)
  * `GET /api/v1/filings/by-accession/{accession_number}`
  * `GET /api/v1/filings/{filing_id}`
  * `POST /api/v1/filings`
  * `PUT /api/v1/filings/by-accession/{accession_number}`
  * `PATCH /api/v1/filings/{filing_id}`
* **Files to Create**:
  * `web/src/features/filings/api.ts`
  * `web/src/features/filings/queries.ts` (`filingKeys`)
  * `web/src/features/filings/mutations.ts`
  * `web/src/features/filings/schemas.ts`
  * `web/src/features/filings/components/IssuerFilingsTab.tsx` (exported for `IssuerDetailPage`)
  * `web/src/features/filings/components/FilingPitCutoffInput.tsx` (supports date-only `YYYY-MM-DD` [end-of-day UTC] OR exact timestamp with timezone selector, matching [`parse_filing_as_of`](file:///Users/andrew/Work/Dilligence/sw/api/dependencies/security_master.py))
  * `web/src/features/filings/components/FilingFormDrawer.tsx` (Create, Idempotent Upsert by Accession showing `created: true/false` feedback, and Patch)
  * `web/src/features/filings/pages/FilingsLookupPage.tsx` (Accession Number / UUID lookup + Filing detail card with external `source_url` link)
  * `web/src/features/filings/index.ts`
  * `web/tests/features/filings/filings.test.tsx`
* **Reusable Components Consumed**: `DataTable`, `EntityLinkChip`, `ProblemAlert`, `CurationGuard`, `usePointInTime()`.
* **Design Considerations**:
  * **Timezone Safety**: `accepted_at` is a `AwareDatetime` (`TIMESTAMPTZ`). Always serialize timezone offsets explicitly (e.g., `Z` or `-05:00`) — never send naive datetimes, which the backend rejects with `422`. Display both UTC and local browser time in tooltips so researchers verifying market-open vs. after-hours availability avoid timezone mistakes.
  * When `PUT /filings/by-accession/{accession_number}` completes, read `FilingUpsertResponse.created` to show a distinct toast ("Filing created" vs. "Existing filing updated").
* **Acceptance Criteria**:
  * `IssuerFilingsTab` renders inside `IssuerDetailPage`, supports form-type quick pills (`10-K`, `10-Q`, `8-K`, `All`) + exact timestamp PIT cutoff, and idempotent upsert displays accurate created/updated state.

---

### Epic 4: Corporate Actions Operations Console

---

#### FE-15: Corporate Action Audit Ledger, Quarantine Queue & Entity History Tab
* **Linear Issue**: `ICY-18`
* **Depends on**: `BE-01`, `FE-03`, `FE-05`, `FE-07`, `FE-08`
* **Goal**: Provide full observability over every corporate action processed by the platform, a dedicated Quarantine/Error triage queue, and entity-scoped audit trails embedded on Issuer, Instrument, and Listing pages.
* **Backend Endpoints**:
  * `GET /api/v1/corporate-actions/events` (`source`, `status`, `action_type`, `effective_from`, `effective_to`, `entity_type`, `entity_id`, `run_id`, `limit`, `offset`, plus `X-Total-Count` header from `BE-01`)
  * `GET /api/v1/corporate-actions/events/{event_id}`
* **Files to Create**:
  * `web/src/features/corporate-actions/api.ts`
  * `web/src/features/corporate-actions/queries.ts` (`corporateActionKeys`)
  * `web/src/features/corporate-actions/components/LedgerFiltersBar.tsx` (includes 1-click preset pills: `All`, `Quarantined & Failed`, `Applied`, `Skipped No-Op`)
  * `web/src/features/corporate-actions/components/CorporateActionLedgerTable.tsx`
  * `web/src/features/corporate-actions/components/CorporateActionDetailDrawer.tsx` (displays `event_fingerprint_sha256`, `announced_date`, `effective_date`, `applied_at`, `run_id` filter link, `affected_entities` grouped by `AffectedEntityRole` as clickable `EntityLinkChip`s, `error_code`/`error_detail`, and `JsonDiffViewer` for `payload_json` & `result_json`)
  * `web/src/features/corporate-actions/components/EntityCorporateActionHistory.tsx` (exported via `index.ts` and mounted in `IssuerDetailPage`, `InstrumentDetailPage`, and `ListingDetailPage`)
  * `web/src/features/corporate-actions/pages/CorporateActionsPage.tsx` (tabs: Ledger | Apply Single | Batch Replay)
  * `web/src/features/corporate-actions/index.ts`
  * `web/tests/features/corporate-actions/ledger.test.tsx`
* **Reusable Components Consumed**: `DataTable`, `StatusBadge`, `EntityLinkChip`, `JsonDiffViewer`, `ProblemAlert`, `EmptyState`.
* **Design Considerations**:
  * Clicking a `run_id` chip in `CorporateActionDetailDrawer` filters the ledger immediately to all events from that replay run (`?run_id=...`).
  * `EntityCorporateActionHistory` passes fixed `entity_type` and `entity_id` to `GET /corporate-actions/events` and hides those two filter controls to keep the embedded tab clean.
* **Acceptance Criteria**:
  * All 9 query filters map cleanly to URL params and API requests; clicking any row opens `CorporateActionDetailDrawer` with working deep links for all `affected_entities`.

---

#### FE-16: Single Corporate Action Wizard (12 Event Types) & Batch Replay Workbench
* **Linear Issue**: `ICY-20`
* **Depends on**: `FE-15`
* **Goal**: Build an operator-safe workflow for applying individual corporate actions across all 12 discriminated event types with Dry-Run previews, plus a chronological Batch Replay runner for up to 1,000 events.
* **Backend Endpoints**:
  * `POST /api/v1/corporate-actions/apply`
  * `POST /api/v1/corporate-actions/replay`
* **Files to Create**:
  * `web/src/components/forms/EntityRefPickers.tsx` (reusable natural-key/UUID selectors for `IssuerRef`, `InstrumentRef`, and `ListingRef` matching [`refs.py`](file:///Users/andrew/Work/Dilligence/sw/security_master/domain/models/corporate_action/refs.py))
  * `web/src/features/corporate-actions/schemas.ts` (discriminated Zod union mirroring all 12 classes in [`events.py`](file:///Users/andrew/Work/Dilligence/sw/security_master/domain/models/corporate_action/events.py))
  * `web/src/features/corporate-actions/mutations.ts`
  * `web/src/features/corporate-actions/components/SuccessorEntitySpecForm.tsx` (reusable sub-form for bootstrapping new issuer/instrument/identifiers/listings in `merger`, `acquisition`, `spinoff`, `conversion`, `bankruptcy`)
  * `web/src/features/corporate-actions/components/ApplyCorporateActionWizard.tsx` (Step 1: Choose `action_type` grouped by Lifecycle / Restructuring / Governance; Step 2: Target + Payload fields + Envelope metadata `source`, `external_event_id`, `effective_date`, `announced_date`, `sequence_no`, `notes`; Step 3: **Dry-Run Preview** (`dry_run: true`) → inspect `CorporateActionOutcome` → Confirm & Apply live)
  * `web/src/features/corporate-actions/components/OutcomeSummaryCard.tsx` (renders `CorporateActionOutcome`: `status`, `changed`, `dry_run` badge, `summary`, `affected_entities`, `lineage_edge_id`, `error_code`/`error_detail`)
  * `web/src/features/corporate-actions/components/BatchReplayWorkbench.tsx` (JSON file upload / code editor for 1–1,000 events + `as_of_date`, `dry_run`, `atomic_batch`, `allow_historical_splice` toggles + `CorporateActionReplaySummary` metrics dashboard & filterable outcomes table)
  * `web/tests/features/corporate-actions/applyAndReplay.test.tsx`
* **Reusable Components Consumed**: `CurationGuard`, `StatusBadge`, `EntityLinkChip`, `DataTable`, `JsonDiffViewer`, `ProblemAlert`, `CorporateActionDetailDrawer`.
* **Design Considerations**:
  * **Safety-First UX**:
    * Default both Single Apply and Batch Replay to `dry_run: true` ("Preview Changes") with a distinct primary action button to commit (`dry_run: false`) only after reviewing the preview outcome.
    * Gate `allow_historical_splice` behind an explicit warning tooltip explaining that historical splicing rewrites past temporal windows.
  * **Reusable Target Pickers (`EntityRefPickers`)**: Support switching lookup modes cleanly (`UUID` vs. `CIK` for `IssuerRef`; `UUID` vs. `Share Class FIGI` vs. `(type, value)` vs. `CIK` for `InstrumentRef`; `UUID` vs. `(exchange, ticker)` vs. `(type, value)` vs. `(instrument, exchange)` for `ListingRef`) while strictly emitting only the selected mode's fields so Pydantic's mutual-exclusivity validators never fail.
  * **Cross-Domain Cache Invalidation**: Because a single corporate action can cascade across issuers, instruments, listings, lineage, and universe snapshots, a non-dry-run apply/replay should invalidate `corporateActionKeys.all`, `issuerKeys.all`, `instrumentKeys.all`, `listingKeys.all`, `lineageKeys.all`, and `universeKeys.all`.
  * **Batch Replay Dashboard**: Display all 8 metric counters from `CorporateActionReplaySummary.metrics` (`events_seen`, `events_applied`, `events_skipped_noop`, `events_quarantined`, `events_failed`, `events_causal_blocked`, `lineage_edges_created`, `swap_groups_applied`) and link every persisted outcome's `event_id` directly to `CorporateActionDetailDrawer`.
* **Acceptance Criteria**:
  * All 12 `CorporateActionType` forms pass client-side Zod validation matching backend discriminated union constraints (including `StatusUpdateEvent` target-status exclusivity and `SpinoffEvent` `child` XOR `child_spec`).
  * Dry-run executes with `dry_run: true` and renders the preview card without mutating caches; live commit invalidates affected query caches and displays the resulting ledger `event_id` / `run_id`.

---

### Epic 5: Dynamic Archival Time Machine Frieze

---

#### BE-02: Historical Listing Timeline Density Endpoint [COMPLETED]
* **Linear Issue**: `ICY-16`
* **Status**: Completed
* **Depends on**: None (additive backend endpoint powering `FE-17`)
* **Goal**: Expose a fast, survivorship-bias-free aggregate endpoint returning bucketed historical active listing (or instrument) counts from the earliest recorded listing through the current date so the global `TimeMachineBar` archival frieze reflects real Security Master history and automatically advances as years pass.
* **Backend Endpoints Added**:
  * `GET /api/v1/universe/timeline`
    * Query parameters:
      * `start_date: date | None = None` — optional inclusive start date (`YYYY-MM-DD`). When omitted, derived dynamically from `MIN(listed_date)` in `reference.listing` (snapped to January 1 of that earliest year), falling back to a default 10-year window ending on `end_date` when no listings exist yet.
      * `end_date: date | None = None` — optional inclusive end date (`YYYY-MM-DD`), defaulting to today's UTC date (`datetime.now(UTC).date()`).
      * `buckets: int = 48` — number of evenly spaced sample points across `[start_date, end_date]` (`ge=12`, `le=120`).
      * `grain: UniverseGrain = UniverseGrain.LISTING` — count active exchange listings (`listing`) or distinct active instruments (`instrument`).
    * Response shape (`UniverseTimelineResponse`): `{ start_date, end_date, earliest_listed_date, max_active_count, grain, buckets: [{ bucket_date, active_count }] }`.
* **Files to Modify / Create**:
  * [`sw/security_master/application/dto.py`](file:///Users/andrew/Work/Dilligence/sw/security_master/application/dto.py): Add pure `DomainModel` DTOs `UniverseTimelineBucket` and `UniverseTimeline` (zero `psycopg`/FastAPI imports).
  * [`sw/security_master/persistence/queries/universe.py`](file:///Users/andrew/Work/Dilligence/sw/security_master/persistence/queries/universe.py): Add `query_timeline_density(...)` on `UniverseQueryGateway` that fetches `MIN(l.listed_date)` and computes active counts across evenly spaced bucket dates in a single PostgreSQL `generate_series` aggregation using the exact survivorship-bias-free predicate (`l.listed_date IS NOT NULL AND l.listed_date <= bucket_date AND (l.delisted_date IS NULL OR bucket_date < l.delisted_date)`), counting `COUNT(*)` for `listing` grain or `COUNT(DISTINCT l.instrument_id)` for `instrument` grain.
  * [`sw/security_master/application/universe_service.py`](file:///Users/andrew/Work/Dilligence/sw/security_master/application/universe_service.py): Add `get_universe_timeline(start_date=None, end_date=None, *, buckets=48, grain=UniverseGrain.LISTING) -> UniverseTimeline` executed inside a single `repeatable_read=True` read UoW; raise `InvalidQueryError` if `start_date > end_date`.
  * `sw/api/schemas/security_master/universe.py`: Create `UniverseTimelineBucketResponse(ApiResponseModel)` and `UniverseTimelineResponse(ApiResponseModel)` (must subclass `ApiResponseModel`, never domain/DTO models, per [`test_architecture_boundaries.py`](file:///Users/andrew/Work/Dilligence/tests/core/test_architecture_boundaries.py)).
  * [`sw/api/routes/security_master/universe.py`](file:///Users/andrew/Work/Dilligence/sw/api/routes/security_master/universe.py): Mount `GET /api/v1/universe/timeline` returning `UniverseTimelineResponse`.
  * [`tests/api/test_universe.py`](file:///Users/andrew/Work/Dilligence/tests/api/test_universe.py): Add integration tests covering IPO/delisting count evolution over time, `listing` vs. `instrument` grain, empty-database fallback, explicit `start_date`/`end_date`/`buckets` overrides, and `start_date > end_date` (`422`) validation.
* **Design Considerations**:
  * **Zero Hardcoded Years**: Never pin a fixed start or end year; default `end_date` to current UTC date and let `start_date` follow the database's earliest `listed_date` (or a rolling fallback when empty).
  * **Single-Query Aggregation & Snapshot Consistency**: Compute `earliest_listed_date` and all bucket counts inside one `repeatable_read=True` read UoW using SQL `generate_series` rather than issuing `N` separate `query_active_universe` calls.
  * **Survivorship-Bias-Free Semantics**: Filter strictly on `listed_date` and `delisted_date` (never on current `status`), matching every other `UniverseService` query.
  * **Architecture Guardrails**: Run `pytest tests/core/test_architecture_boundaries.py` and `ruff check sw tests` to verify zero layer violations.
* **Acceptance Criteria**:
  * `GET /api/v1/universe/timeline` returns chronologically ordered `buckets` spanning `start_date` through `end_date` with accurate active listing and distinct instrument counts across additions and delistings.
  * On an empty `reference.listing` table, the endpoint returns HTTP `200` with `earliest_listed_date: null`, `max_active_count: 0`, and zero-count buckets over a valid fallback range.
  * Invalid query bounds (`start_date > end_date`, `buckets < 12`, or `buckets > 120`) return RFC 9457 `422`.
  * All existing unit, integration, and architecture-boundary tests continue to pass.

---

#### FE-17: Dynamic Time Machine Archival Frieze, Hover Tooltips & Click-to-Jump Scrubber
* **Linear Issue**: `ICY-19`
* **Depends on**: `BE-02`, `FE-02`
* **Goal**: Replace the static `2000–2027` decorative bar array in `TimeMachineBar` with real historical listing-density data from `GET /api/v1/universe/timeline`, dynamic year labels that advance automatically as years progress, hover/focus tooltips showing exact bucket counts, and click-to-jump Point-in-Time scrubbing.
* **Backend Endpoints**:
  * `GET /api/v1/universe/timeline` (from `BE-02`)
* **Files to Create / Modify**:
  * `web/src/core/api/generated/schema.d.ts` (regenerate via `npm run gen:api` to pick up `UniverseTimelineResponse` and `UniverseTimelineBucketResponse`)
  * `web/src/core/api/timeline.ts` (`fetchUniverseTimeline`, `useUniverseTimelineQuery`, plus pure date-axis helpers `computeTimelinePercent(isoDate, startDate, endDate)` and `buildTimelineYearTicks(startDate, endDate)`)
  * `web/src/core/layout/TimeMachineBar.tsx` (consume `useUniverseTimelineQuery()`, remove hardcoded `TIMELINE_START_YEAR`, `TIMELINE_END_YEAR`, `TIMELINE_TICKS`, and `ARCHIVAL_FRIEZE_HEIGHTS`, render proportionally scaled interactive density bars with hover/focus tooltips and click-to-jump scrubbing, proportionally positioned dynamic year tick labels, and aligned vermilion `as_of` cursor)
  * `web/tests/core/timeMachineBar.test.tsx` (Vitest + MSW tests for dynamic years, bar scaling, hover/focus tooltips, click-to-jump `?as_of` sync, empty-DB fallback, and error resilience)
  * `web/tests/core/appShell.test.tsx` (register default MSW handler for `GET /api/v1/universe/timeline` so existing shell tests remain deterministic)
* **Reusable Primitives Introduced**:
  * `useUniverseTimelineQuery()` in `web/src/core/api/timeline.ts`, keyed under `[...rootQueryKeys.universe, 'timeline', params]` with a long `staleTime` (e.g., 5 minutes) so downstream mutations in `FE-08` (listing create/delist) and `FE-16` (corporate actions) that invalidate `rootQueryKeys.universe` automatically refresh the archival frieze.
  * Pure temporal-scale projection helpers (`computeTimelinePercent`, `buildTimelineYearTicks`) reusable across core shell components.
* **Design Considerations**:
  * **Strict `core/` Architecture Boundary**: Per Section 1.3 and `web/eslint.config.js`, `web/src/core/` may **never** import from `web/src/components/` or `web/src/features/`. Place the API client/query hook in `web/src/core/api/timeline.ts` (alongside `health.ts`) and build the frieze hover/focus tooltip self-contained inside `TimeMachineBar.tsx` (using Helvetica Archive ivory/carbon-ink hairline styling) rather than importing `@/components/ui/Tooltip`.
  * **Dynamic Horizon & Proportional Axis Alignment**:
    * Derive `[startDate, endDate]` from the API response (falling back to `[currentYear - 10]-01-01` → `todayIsoDate()` while loading or if the request fails — zero hardcoded year literals).
    * Position both year tick labels (`left: ${tick.pct}%`) and the vermilion `as_of` cursor using exact timestamp math (`(dateMs - startMs) / (endMs - startMs) * 100`) instead of `justify-between`, selecting a clean year cadence (e.g., 1, 2, 4, 5, or 10-year step based on total span) while avoiding overlapping labels at the right edge.
  * **Interactive Click-to-Jump & Hover/Focus Tooltips**:
    * Remove `aria-hidden="true"` from the frieze and render each bucket as a keyboard-accessible `<button>` with descriptive `aria-label` (e.g., `Jump to 2019-06-15 · 4,120 active listings`).
    * Clicking a bar calls `setAsOfDate(bucket.bucket_date)` (updating `?as_of=YYYY-MM-DD` via `usePointInTime()`).
    * Hovering or keyboard-focusing a bar highlights it in crisp carbon ink / vermilion accent and shows a compact Helvetica Archive tooltip (ivory surface, `1px` ink border, tabular monospace `YYYY-MM-DD` and formatted `N active listings`) clamped inside the frieze bounds so it never clips off-screen.
  * **Graceful Empty, Loading & Error States**:
    * When `max_active_count === 0` (fresh/empty database), render minimal `2px` baseline bars so tooltips (`0 active listings`), year labels, and click-to-jump still work cleanly.
    * When loading or on network error, render a subtle neutral baseline scale without firing noisy error banners in the persistent top bar; the `<input type="date">` remains fully operational.
* **Acceptance Criteria**:
  * `TimeMachineBar` loads bucketed counts from `GET /api/v1/universe/timeline`, scales bar heights proportionally to `active_count / max_active_count`, and dynamically updates year ticks for future horizons (verified in unit tests with a mocked response extending into `2032`).
  * Hovering or focusing a bar renders a tooltip with its exact `bucket_date` and formatted `active_count`, and hides it on pointer leave / blur.
  * Clicking a bar sets `?as_of=<bucket_date>`, enters Historical PIT mode (`data-pit-mode="historical"`), and aligns the vermilion vertical cursor to the corresponding proportional position on the axis.
  * Empty-DB (`max_active_count === 0`) and failed API responses degrade cleanly without throwing or disabling manual date entry.
  * `npm run build`, `npm run lint`, and `npm test` pass with zero `core/` import-boundary violations.

---


