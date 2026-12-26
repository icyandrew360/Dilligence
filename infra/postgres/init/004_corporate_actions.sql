-- Corporate Actions & Lifecycle Maintenance DDL (reference + ingestion schemas)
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

-- 1. Database-level idempotency for reference.instrument_lineage (handles NULL successor)
CREATE UNIQUE INDEX IF NOT EXISTS uq_instrument_lineage_natural_edge
    ON reference.instrument_lineage (
        predecessor_instrument_id,
        COALESCE(successor_instrument_id, '00000000-0000-0000-0000-000000000000'::uuid),
        event_type,
        effective_date
    );

-- 2. Corporate action event ledger & replay audit log
CREATE TABLE IF NOT EXISTS ingestion.corporate_action_event (
    event_id                 UUID        PRIMARY KEY DEFAULT gen_random_uuid(),
    source                   TEXT        NOT NULL,
    external_event_id        TEXT        NOT NULL,
    event_fingerprint_sha256 TEXT        NOT NULL,
    action_type              TEXT        NOT NULL,
    effective_date           DATE        NOT NULL,
    announced_date           DATE,
    sequence_no              INTEGER     NOT NULL DEFAULT 0,
    status                   TEXT        NOT NULL DEFAULT 'pending',
    payload_json             JSONB       NOT NULL,
    result_json              JSONB       NOT NULL DEFAULT '{}'::jsonb,
    error_code               TEXT,
    error_detail             TEXT,
    raw_artifact_id          UUID
        REFERENCES ingestion.raw_artifact (artifact_id) ON DELETE SET NULL,
    run_id                   UUID
        REFERENCES ingestion.ingestion_run (run_id) ON DELETE SET NULL,
    applied_at               TIMESTAMPTZ,
    created_at               TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at               TIMESTAMPTZ NOT NULL DEFAULT now(),

    CONSTRAINT uq_corporate_action_source_ext_id
        UNIQUE (source, external_event_id),
    CONSTRAINT chk_corporate_action_source_nonempty
        CHECK (length(trim(source)) > 0),
    CONSTRAINT chk_corporate_action_ext_id_nonempty
        CHECK (length(trim(external_event_id)) > 0),
    CONSTRAINT chk_corporate_action_type
        CHECK (action_type IN (
            'ticker_change',
            'identifier_change',
            'delisting',
            'merger',
            'acquisition',
            'spinoff',
            'conversion',
            'bankruptcy',
            'exchange_transfer',
            'issuer_rename',
            'primary_update',
            'status_update'
        )),
    CONSTRAINT chk_corporate_action_status
        CHECK (status IN (
            'pending', 'applied', 'skipped_noop', 'quarantined', 'failed', 'superseded'
        )),
    CONSTRAINT chk_corporate_action_dates
        CHECK (announced_date IS NULL OR announced_date <= effective_date)
);

CREATE INDEX IF NOT EXISTS idx_corporate_action_effective_status
    ON ingestion.corporate_action_event (effective_date, status, sequence_no);

CREATE INDEX IF NOT EXISTS idx_corporate_action_fingerprint
    ON ingestion.corporate_action_event (event_fingerprint_sha256);

CREATE INDEX IF NOT EXISTS idx_corporate_action_run_id
    ON ingestion.corporate_action_event (run_id)
    WHERE run_id IS NOT NULL;

DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1
        FROM pg_trigger
        WHERE tgname = 'trg_corporate_action_event_set_updated_at'
    ) THEN
        CREATE TRIGGER trg_corporate_action_event_set_updated_at
            BEFORE UPDATE ON ingestion.corporate_action_event
            FOR EACH ROW
            EXECUTE FUNCTION ingestion.set_updated_at();
    END IF;
END;
$$;

-- 3. Fast entity-level audit index for corporate action provenance
CREATE TABLE IF NOT EXISTS ingestion.corporate_action_affected_entity (
    event_id    UUID NOT NULL
        REFERENCES ingestion.corporate_action_event (event_id) ON DELETE CASCADE,
    entity_type TEXT NOT NULL,
    entity_id   UUID NOT NULL,
    role        TEXT NOT NULL,

    PRIMARY KEY (event_id, entity_type, entity_id, role),
    CONSTRAINT chk_ca_affected_entity_type
        CHECK (entity_type IN ('issuer', 'instrument', 'listing', 'lineage')),
    CONSTRAINT chk_ca_affected_role
        CHECK (role IN (
            'target', 'predecessor', 'successor', 'created', 'cascaded', 'promoted_primary'
        ))
);

CREATE INDEX IF NOT EXISTS idx_ca_affected_entity_lookup
    ON ingestion.corporate_action_affected_entity (entity_type, entity_id);
