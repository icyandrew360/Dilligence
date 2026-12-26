-- Security Master DDL (reference schema)
-- Source: internal_doc/securityMaster/relationshipDiagram.md
--
-- Conventions:
--   - All valid_from / valid_to intervals are half-open [valid_from, valid_to),
--     with valid_to IS NULL denoting a currently active record.
--   - Non-overlapping temporal intervals are enforced via EXCLUDE USING gist
--     constraints backed by btree_gist.
--   - status / is_primary flags represent current state only; historical and
--     backtest queries must filter by validity/lifecycle dates.

CREATE EXTENSION IF NOT EXISTS pgcrypto;
CREATE EXTENSION IF NOT EXISTS btree_gist;

CREATE SCHEMA IF NOT EXISTS reference;

CREATE OR REPLACE FUNCTION reference.set_updated_at()
RETURNS TRIGGER
LANGUAGE plpgsql
AS $$
BEGIN
    NEW.updated_at := now();
    RETURN NEW;
END;
$$;

CREATE TABLE IF NOT EXISTS reference.issuer (
    issuer_id   UUID        PRIMARY KEY DEFAULT gen_random_uuid(),
    status      TEXT        NOT NULL DEFAULT 'active',
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at  TIMESTAMPTZ NOT NULL DEFAULT now(),

    CONSTRAINT chk_issuer_status
        CHECK (status IN ('active', 'merged', 'bankrupt', 'inactive'))
);

DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_trigger WHERE tgname = 'trg_issuer_set_updated_at') THEN
        CREATE TRIGGER trg_issuer_set_updated_at
            BEFORE UPDATE ON reference.issuer
            FOR EACH ROW
            EXECUTE FUNCTION reference.set_updated_at();
    END IF;
END;
$$;

CREATE TABLE IF NOT EXISTS reference.issuer_history (
    issuer_history_id UUID        PRIMARY KEY DEFAULT gen_random_uuid(),
    issuer_id         UUID        NOT NULL
        REFERENCES reference.issuer (issuer_id) ON DELETE RESTRICT,
    legal_name        TEXT        NOT NULL,
    cik               TEXT,
    country           TEXT,
    valid_from        DATE        NOT NULL,
    valid_to          DATE,
    created_at        TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at        TIMESTAMPTZ NOT NULL DEFAULT now(),

    CONSTRAINT chk_issuer_history_legal_name_nonempty
        CHECK (length(trim(legal_name)) > 0),
    CONSTRAINT chk_issuer_history_valid_range
        CHECK (valid_to IS NULL OR valid_from < valid_to),
    CONSTRAINT excl_issuer_history_no_overlap
        EXCLUDE USING gist (
            issuer_id WITH =,
            daterange(valid_from, valid_to, '[)') WITH &&
        )
);

CREATE INDEX IF NOT EXISTS idx_issuer_history_cik_valid
    ON reference.issuer_history (cik, valid_from, valid_to)
    WHERE cik IS NOT NULL;

CREATE INDEX IF NOT EXISTS idx_issuer_history_current
    ON reference.issuer_history (issuer_id)
    WHERE valid_to IS NULL;

DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_trigger WHERE tgname = 'trg_issuer_history_set_updated_at') THEN
        CREATE TRIGGER trg_issuer_history_set_updated_at
            BEFORE UPDATE ON reference.issuer_history
            FOR EACH ROW
            EXECUTE FUNCTION reference.set_updated_at();
    END IF;
END;
$$;

CREATE TABLE IF NOT EXISTS reference.instrument (
    instrument_id    UUID        PRIMARY KEY DEFAULT gen_random_uuid(),
    issuer_id        UUID        NOT NULL
        REFERENCES reference.issuer (issuer_id) ON DELETE RESTRICT,
    security_type    TEXT        NOT NULL,
    share_class      TEXT,
    share_class_figi TEXT,
    is_primary       BOOLEAN     NOT NULL DEFAULT FALSE,
    status           TEXT        NOT NULL DEFAULT 'active',
    created_at       TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at       TIMESTAMPTZ NOT NULL DEFAULT now(),

    CONSTRAINT chk_instrument_security_type
        CHECK (security_type IN ('common_stock', 'preferred_stock', 'adr', 'etf', 'debt')),
    CONSTRAINT chk_instrument_status
        CHECK (status IN ('active', 'delisted', 'merged', 'bankrupt', 'matured'))
);

CREATE INDEX IF NOT EXISTS idx_instrument_issuer_id
    ON reference.instrument (issuer_id);

CREATE UNIQUE INDEX IF NOT EXISTS uq_instrument_share_class_figi
    ON reference.instrument (share_class_figi)
    WHERE share_class_figi IS NOT NULL;

CREATE UNIQUE INDEX IF NOT EXISTS uq_instrument_primary_per_issuer
    ON reference.instrument (issuer_id)
    WHERE is_primary;

DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_trigger WHERE tgname = 'trg_instrument_set_updated_at') THEN
        CREATE TRIGGER trg_instrument_set_updated_at
            BEFORE UPDATE ON reference.instrument
            FOR EACH ROW
            EXECUTE FUNCTION reference.set_updated_at();
    END IF;
END;
$$;

CREATE TABLE IF NOT EXISTS reference.instrument_lineage (
    lineage_id                UUID        PRIMARY KEY DEFAULT gen_random_uuid(),
    predecessor_instrument_id UUID        NOT NULL
        REFERENCES reference.instrument (instrument_id) ON DELETE RESTRICT,
    successor_instrument_id   UUID
        REFERENCES reference.instrument (instrument_id) ON DELETE RESTRICT,
    event_type                TEXT        NOT NULL,
    effective_date            DATE        NOT NULL,
    ratio                     NUMERIC,
    notes                     TEXT,
    created_at                TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at                TIMESTAMPTZ NOT NULL DEFAULT now(),

    CONSTRAINT chk_instrument_lineage_event_type
        CHECK (event_type IN ('merger', 'acquisition', 'spinoff', 'conversion', 'bankruptcy')),
    CONSTRAINT chk_instrument_lineage_ratio
        CHECK (ratio IS NULL OR ratio >= 0),
    CONSTRAINT chk_instrument_lineage_not_self
        CHECK (successor_instrument_id IS NULL OR predecessor_instrument_id <> successor_instrument_id)
);

CREATE INDEX IF NOT EXISTS idx_instrument_lineage_predecessor
    ON reference.instrument_lineage (predecessor_instrument_id, effective_date);

CREATE INDEX IF NOT EXISTS idx_instrument_lineage_successor
    ON reference.instrument_lineage (successor_instrument_id, effective_date)
    WHERE successor_instrument_id IS NOT NULL;

CREATE INDEX IF NOT EXISTS idx_instrument_lineage_effective_date
    ON reference.instrument_lineage (effective_date);

DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_trigger WHERE tgname = 'trg_instrument_lineage_set_updated_at') THEN
        CREATE TRIGGER trg_instrument_lineage_set_updated_at
            BEFORE UPDATE ON reference.instrument_lineage
            FOR EACH ROW
            EXECUTE FUNCTION reference.set_updated_at();
    END IF;
END;
$$;

CREATE TABLE IF NOT EXISTS reference.listing (
    listing_id       UUID        PRIMARY KEY DEFAULT gen_random_uuid(),
    instrument_id    UUID        NOT NULL
        REFERENCES reference.instrument (instrument_id) ON DELETE RESTRICT,
    exchange         TEXT        NOT NULL,
    currency         TEXT        NOT NULL,
    is_primary       BOOLEAN     NOT NULL DEFAULT FALSE,
    status           TEXT        NOT NULL DEFAULT 'active',
    listed_date      DATE,
    delisted_date    DATE,
    delisting_reason TEXT,
    created_at       TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at       TIMESTAMPTZ NOT NULL DEFAULT now(),

    CONSTRAINT uq_listing_id_exchange
        UNIQUE (listing_id, exchange),
    CONSTRAINT chk_listing_exchange_nonempty
        CHECK (length(trim(exchange)) > 0),
    CONSTRAINT chk_listing_currency_nonempty
        CHECK (length(trim(currency)) > 0),
    CONSTRAINT chk_listing_status
        CHECK (status IN ('active', 'delisted', 'suspended')),
    CONSTRAINT chk_listing_delisting_reason
        CHECK (
            delisting_reason IS NULL
            OR delisting_reason IN ('merger', 'bankruptcy', 'voluntary', 'non_compliance')
        ),
    CONSTRAINT chk_listing_dates
        CHECK (
            delisted_date IS NULL
            OR listed_date IS NULL
            OR listed_date <= delisted_date
        )
);

CREATE INDEX IF NOT EXISTS idx_listing_instrument_id
    ON reference.listing (instrument_id);

CREATE INDEX IF NOT EXISTS idx_listing_exchange_dates
    ON reference.listing (exchange, listed_date, delisted_date);

CREATE UNIQUE INDEX IF NOT EXISTS uq_listing_primary_per_instrument
    ON reference.listing (instrument_id)
    WHERE is_primary;

DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_trigger WHERE tgname = 'trg_listing_set_updated_at') THEN
        CREATE TRIGGER trg_listing_set_updated_at
            BEFORE UPDATE ON reference.listing
            FOR EACH ROW
            EXECUTE FUNCTION reference.set_updated_at();
    END IF;
END;
$$;

CREATE TABLE IF NOT EXISTS reference.listing_ticker (
    listing_ticker_id UUID        PRIMARY KEY DEFAULT gen_random_uuid(),
    listing_id        UUID        NOT NULL,
    exchange          TEXT        NOT NULL,
    ticker            TEXT        NOT NULL,
    valid_from        DATE        NOT NULL,
    valid_to          DATE,
    created_at        TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at        TIMESTAMPTZ NOT NULL DEFAULT now(),

    CONSTRAINT fk_listing_ticker_listing_exchange
        FOREIGN KEY (listing_id, exchange)
        REFERENCES reference.listing (listing_id, exchange)
        ON DELETE RESTRICT,
    CONSTRAINT chk_listing_ticker_nonempty
        CHECK (length(trim(ticker)) > 0),
    CONSTRAINT chk_listing_ticker_valid_range
        CHECK (valid_to IS NULL OR valid_from < valid_to),
    CONSTRAINT excl_listing_ticker_exchange_ticker_no_overlap
        EXCLUDE USING gist (
            exchange WITH =,
            ticker WITH =,
            daterange(valid_from, valid_to, '[)') WITH &&
        ),
    CONSTRAINT excl_listing_ticker_listing_no_overlap
        EXCLUDE USING gist (
            listing_id WITH =,
            daterange(valid_from, valid_to, '[)') WITH &&
        )
);

CREATE INDEX IF NOT EXISTS idx_listing_ticker_listing_exchange
    ON reference.listing_ticker (listing_id, exchange);

CREATE INDEX IF NOT EXISTS idx_listing_ticker_ticker_valid
    ON reference.listing_ticker (ticker, valid_from, valid_to);

DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_trigger WHERE tgname = 'trg_listing_ticker_set_updated_at') THEN
        CREATE TRIGGER trg_listing_ticker_set_updated_at
            BEFORE UPDATE ON reference.listing_ticker
            FOR EACH ROW
            EXECUTE FUNCTION reference.set_updated_at();
    END IF;
END;
$$;

CREATE TABLE IF NOT EXISTS reference.security_identifier (
    identifier_id    UUID        PRIMARY KEY DEFAULT gen_random_uuid(),
    instrument_id    UUID        NOT NULL
        REFERENCES reference.instrument (instrument_id) ON DELETE RESTRICT,
    identifier_type  TEXT        NOT NULL,
    identifier_value TEXT        NOT NULL,
    valid_from       DATE        NOT NULL,
    valid_to         DATE,
    created_at       TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at       TIMESTAMPTZ NOT NULL DEFAULT now(),

    CONSTRAINT chk_security_identifier_type
        CHECK (identifier_type IN ('ISIN', 'CUSIP', 'FIGI_COMPOSITE')),
    CONSTRAINT chk_security_identifier_value_nonempty
        CHECK (length(trim(identifier_value)) > 0),
    CONSTRAINT chk_security_identifier_valid_range
        CHECK (valid_to IS NULL OR valid_from < valid_to),
    CONSTRAINT excl_security_identifier_value_no_overlap
        EXCLUDE USING gist (
            identifier_type WITH =,
            identifier_value WITH =,
            daterange(valid_from, valid_to, '[)') WITH &&
        ),
    CONSTRAINT excl_security_identifier_instrument_type_no_overlap
        EXCLUDE USING gist (
            instrument_id WITH =,
            identifier_type WITH =,
            daterange(valid_from, valid_to, '[)') WITH &&
        ) WHERE (identifier_type IN ('ISIN', 'CUSIP'))
);

CREATE INDEX IF NOT EXISTS idx_security_identifier_instrument_type_valid
    ON reference.security_identifier (instrument_id, identifier_type, valid_from, valid_to);

DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_trigger WHERE tgname = 'trg_security_identifier_set_updated_at') THEN
        CREATE TRIGGER trg_security_identifier_set_updated_at
            BEFORE UPDATE ON reference.security_identifier
            FOR EACH ROW
            EXECUTE FUNCTION reference.set_updated_at();
    END IF;
END;
$$;

CREATE TABLE IF NOT EXISTS reference.listing_identifier (
    listing_identifier_id UUID        PRIMARY KEY DEFAULT gen_random_uuid(),
    listing_id            UUID        NOT NULL
        REFERENCES reference.listing (listing_id) ON DELETE RESTRICT,
    identifier_type       TEXT        NOT NULL,
    identifier_value      TEXT        NOT NULL,
    valid_from            DATE        NOT NULL,
    valid_to              DATE,
    created_at            TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at            TIMESTAMPTZ NOT NULL DEFAULT now(),

    CONSTRAINT chk_listing_identifier_type
        CHECK (identifier_type IN ('SEDOL', 'RIC', 'BBG_TICKER', 'FIGI_EXCHANGE')),
    CONSTRAINT chk_listing_identifier_value_nonempty
        CHECK (length(trim(identifier_value)) > 0),
    CONSTRAINT chk_listing_identifier_valid_range
        CHECK (valid_to IS NULL OR valid_from < valid_to),
    CONSTRAINT excl_listing_identifier_value_no_overlap
        EXCLUDE USING gist (
            identifier_type WITH =,
            identifier_value WITH =,
            daterange(valid_from, valid_to, '[)') WITH &&
        ),
    CONSTRAINT excl_listing_identifier_listing_type_no_overlap
        EXCLUDE USING gist (
            listing_id WITH =,
            identifier_type WITH =,
            daterange(valid_from, valid_to, '[)') WITH &&
        )
);

DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_trigger WHERE tgname = 'trg_listing_identifier_set_updated_at') THEN
        CREATE TRIGGER trg_listing_identifier_set_updated_at
            BEFORE UPDATE ON reference.listing_identifier
            FOR EACH ROW
            EXECUTE FUNCTION reference.set_updated_at();
    END IF;
END;
$$;

CREATE TABLE IF NOT EXISTS reference.filing (
    filing_id        UUID        PRIMARY KEY DEFAULT gen_random_uuid(),
    issuer_id        UUID        NOT NULL
        REFERENCES reference.issuer (issuer_id) ON DELETE RESTRICT,
    accession_number TEXT        NOT NULL,
    filing_type      TEXT        NOT NULL,
    period_end_date  DATE,
    filing_date      DATE        NOT NULL,
    accepted_at      TIMESTAMPTZ NOT NULL,
    source_url       TEXT,
    created_at       TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at       TIMESTAMPTZ NOT NULL DEFAULT now(),

    CONSTRAINT uq_filing_accession_number
        UNIQUE (accession_number),
    CONSTRAINT chk_filing_accession_number_nonempty
        CHECK (length(trim(accession_number)) > 0),
    CONSTRAINT chk_filing_type_nonempty
        CHECK (length(trim(filing_type)) > 0)
);

CREATE INDEX IF NOT EXISTS idx_filing_issuer_accepted_at
    ON reference.filing (issuer_id, accepted_at DESC);

CREATE INDEX IF NOT EXISTS idx_filing_issuer_type_period
    ON reference.filing (issuer_id, filing_type, period_end_date DESC);

CREATE INDEX IF NOT EXISTS idx_filing_accepted_at
    ON reference.filing (accepted_at);

DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_trigger WHERE tgname = 'trg_filing_set_updated_at') THEN
        CREATE TRIGGER trg_filing_set_updated_at
            BEFORE UPDATE ON reference.filing
            FOR EACH ROW
            EXECUTE FUNCTION reference.set_updated_at();
    END IF;
END;
$$;
