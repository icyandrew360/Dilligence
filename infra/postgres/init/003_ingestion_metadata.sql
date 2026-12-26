-- Ingestion Operational Metadata & Audit DDL (ingestion schema)
-- Idempotent by design so it can run both via docker-entrypoint-initdb.d on fresh
-- volumes and via `make db-migrate` / CLI `--ensure-schema` on existing volumes.

CREATE EXTENSION IF NOT EXISTS pgcrypto;

CREATE SCHEMA IF NOT EXISTS ingestion;

CREATE OR REPLACE FUNCTION ingestion.set_updated_at()
RETURNS TRIGGER
LANGUAGE plpgsql
AS $$
BEGIN
    NEW.updated_at := now();
    RETURN NEW;
END;
$$;

-- 1. Pipeline execution audit log & metrics
CREATE TABLE IF NOT EXISTS ingestion.ingestion_run (
    run_id        UUID        PRIMARY KEY DEFAULT gen_random_uuid(),
    pipeline_name TEXT        NOT NULL,
    mode          TEXT        NOT NULL,
    scope         TEXT        NOT NULL,
    status        TEXT        NOT NULL DEFAULT 'running',
    as_of_date    DATE        NOT NULL,
    config_json   JSONB       NOT NULL DEFAULT '{}'::jsonb,
    metrics_json  JSONB       NOT NULL DEFAULT '{}'::jsonb,
    started_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
    completed_at  TIMESTAMPTZ,
    error_summary TEXT,

    CONSTRAINT chk_ingestion_run_mode
        CHECK (mode IN ('bootstrap', 'incremental', 'replay')),
    CONSTRAINT chk_ingestion_run_scope
        CHECK (scope IN ('full', 'subset')),
    CONSTRAINT chk_ingestion_run_status
        CHECK (status IN ('running', 'succeeded', 'partial_success', 'failed'))
);

CREATE INDEX IF NOT EXISTS idx_ingestion_run_started_at
    ON ingestion.ingestion_run (started_at DESC);

CREATE INDEX IF NOT EXISTS idx_ingestion_run_pipeline_status
    ON ingestion.ingestion_run (pipeline_name, status, started_at DESC);

-- 2. Strictly immutable raw payload manifest + checksums + HTTP cache validators
CREATE TABLE IF NOT EXISTS ingestion.raw_artifact (
    artifact_id        UUID        PRIMARY KEY DEFAULT gen_random_uuid(),
    run_id             UUID        NOT NULL
        REFERENCES ingestion.ingestion_run (run_id) ON DELETE RESTRICT,
    source             TEXT        NOT NULL,
    artifact_type      TEXT        NOT NULL,
    entity_key         TEXT        NOT NULL,
    content_sha256     TEXT        NOT NULL,
    storage_uri        TEXT        NOT NULL,
    http_etag          TEXT,
    http_last_modified TEXT,
    byte_size          BIGINT      NOT NULL DEFAULT 0,
    fetched_at         TIMESTAMPTZ NOT NULL DEFAULT now(),

    CONSTRAINT uq_raw_artifact_identity
        UNIQUE (source, artifact_type, entity_key, content_sha256),
    CONSTRAINT chk_raw_artifact_byte_size_nonneg
        CHECK (byte_size >= 0)
);

CREATE INDEX IF NOT EXISTS idx_raw_artifact_lookup_latest
    ON ingestion.raw_artifact (source, artifact_type, entity_key, fetched_at DESC);

-- 3. Per-request-item OpenFIGI lookup cache (decoupled from HTTP batch boundaries)
CREATE TABLE IF NOT EXISTS ingestion.openfigi_mapping_cache (
    id_type         TEXT        NOT NULL,
    id_value        TEXT        NOT NULL,
    exchange_filter TEXT        NOT NULL DEFAULT '',
    response_json   JSONB       NOT NULL,
    response_sha256 TEXT        NOT NULL,
    raw_artifact_id UUID
        REFERENCES ingestion.raw_artifact (artifact_id) ON DELETE SET NULL,
    fetched_at      TIMESTAMPTZ NOT NULL DEFAULT now(),

    PRIMARY KEY (id_type, id_value, exchange_filter)
);

CREATE INDEX IF NOT EXISTS idx_openfigi_mapping_cache_fetched_at
    ON ingestion.openfigi_mapping_cache (fetched_at DESC);

-- 4. Composite per-issuer reconciliation checkpoint & paginated filing watermark
CREATE TABLE IF NOT EXISTS ingestion.issuer_sync_state (
    source                   TEXT        NOT NULL,
    cik                      TEXT        NOT NULL,
    input_fingerprint_sha256 TEXT        NOT NULL,
    parser_version           TEXT        NOT NULL,
    filings_backfilled       BOOLEAN     NOT NULL DEFAULT FALSE,
    last_run_id              UUID
        REFERENCES ingestion.ingestion_run (run_id) ON DELETE SET NULL,
    last_synced_at           TIMESTAMPTZ NOT NULL DEFAULT now(),

    PRIMARY KEY (source, cik)
);

-- 5. Deterministic external-to-internal crosswalk + anchor provenance
CREATE TABLE IF NOT EXISTS ingestion.source_entity_map (
    source            TEXT        NOT NULL,
    entity_type       TEXT        NOT NULL,
    external_key      TEXT        NOT NULL,
    internal_id       UUID        NOT NULL,
    metadata_json     JSONB       NOT NULL DEFAULT '{}'::jsonb,
    first_seen_run_id UUID
        REFERENCES ingestion.ingestion_run (run_id) ON DELETE SET NULL,
    last_seen_run_id  UUID
        REFERENCES ingestion.ingestion_run (run_id) ON DELETE SET NULL,
    created_at        TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at        TIMESTAMPTZ NOT NULL DEFAULT now(),

    PRIMARY KEY (source, entity_type, external_key),
    CONSTRAINT chk_source_entity_map_entity_type
        CHECK (entity_type IN ('issuer', 'instrument', 'listing'))
);

CREATE INDEX IF NOT EXISTS idx_source_entity_map_internal
    ON ingestion.source_entity_map (entity_type, internal_id);

DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1
        FROM pg_trigger
        WHERE tgname = 'trg_source_entity_map_set_updated_at'
    ) THEN
        CREATE TRIGGER trg_source_entity_map_set_updated_at
            BEFORE UPDATE ON ingestion.source_entity_map
            FOR EACH ROW
            EXECUTE FUNCTION ingestion.set_updated_at();
    END IF;
END;
$$;

-- 6. Dead-letter queue & anomaly audit log
CREATE TABLE IF NOT EXISTS ingestion.quarantine_record (
    quarantine_id UUID        PRIMARY KEY DEFAULT gen_random_uuid(),
    run_id        UUID        NOT NULL
        REFERENCES ingestion.ingestion_run (run_id) ON DELETE RESTRICT,
    source        TEXT        NOT NULL,
    entity_key    TEXT        NOT NULL,
    stage         TEXT        NOT NULL,
    severity      TEXT        NOT NULL,
    failure_code  TEXT        NOT NULL,
    detail        TEXT        NOT NULL,
    payload_json  JSONB       NOT NULL DEFAULT '{}'::jsonb,
    created_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
    resolved_at   TIMESTAMPTZ,

    CONSTRAINT chk_quarantine_stage
        CHECK (stage IN ('fetch', 'parse', 'resolve', 'persist', 'monitor')),
    CONSTRAINT chk_quarantine_severity
        CHECK (severity IN ('error', 'warning', 'info'))
);

CREATE INDEX IF NOT EXISTS idx_quarantine_record_run_severity
    ON ingestion.quarantine_record (run_id, severity, created_at DESC);

CREATE INDEX IF NOT EXISTS idx_quarantine_record_unresolved
    ON ingestion.quarantine_record (failure_code, created_at DESC)
    WHERE resolved_at IS NULL;
