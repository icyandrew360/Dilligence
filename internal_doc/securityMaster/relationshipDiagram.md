| Entity | Field | Type | Key | Description |
| --- | --- | --- | --- | --- |
| ISSUER | issuer_id | UUID | PK | Immutable internal identifier for the issuing legal entity |
| ISSUER | status | string | | Current entity lifecycle status (`active`, `merged`, `bankrupt`, `inactive`) |
| ISSUER | created_at | timestamptz | | Record creation timestamp |
| ISSUER | updated_at | timestamptz | | Record last-updated timestamp |
| ISSUER_HISTORY | issuer_history_id | UUID | PK | Unique identifier for the issuer attribute version |
| ISSUER_HISTORY | issuer_id | UUID | FK | Reference to the issuer (`ISSUER.issuer_id`) |
| ISSUER_HISTORY | legal_name | string | | Official legal name of the issuer during this period |
| ISSUER_HISTORY | cik | string | | SEC Central Index Key during this period |
| ISSUER_HISTORY | country | string | | Country of incorporation or domicile during this period |
| ISSUER_HISTORY | valid_from | date | | Start date of validity (inclusive) |
| ISSUER_HISTORY | valid_to | date | | End date of validity (exclusive; `NULL` if currently active) |
| ISSUER_HISTORY | created_at | timestamptz | | Record creation timestamp |
| ISSUER_HISTORY | updated_at | timestamptz | | Record last-updated timestamp |
| INSTRUMENT | instrument_id | UUID | PK | Immutable internal identifier for the financial instrument |
| INSTRUMENT | issuer_id | UUID | FK | Reference to the issuing entity (`ISSUER.issuer_id`) |
| INSTRUMENT | security_type | string | | Classification (`common_stock`, `preferred_stock`, `adr`, `etf`, `debt`) |
| INSTRUMENT | share_class | string | | Share class designation (e.g., `Class A`, `Class B`) |
| INSTRUMENT | share_class_figi | string | | OpenFIGI Share Class FIGI (global instrument-level identifier) |
| INSTRUMENT | is_primary | boolean | | Whether this is the *current* primary equity instrument for the issuer |
| INSTRUMENT | status | string | | Current lifecycle status (`active`, `delisted`, `merged`, `bankrupt`, `matured`) |
| INSTRUMENT | created_at | timestamptz | | Record creation timestamp |
| INSTRUMENT | updated_at | timestamptz | | Record last-updated timestamp |
| INSTRUMENT_LINEAGE | lineage_id | UUID | PK | Unique identifier for the corporate action / lineage edge |
| INSTRUMENT_LINEAGE | predecessor_instrument_id | UUID | FK | Originating instrument (`INSTRUMENT.instrument_id`) |
| INSTRUMENT_LINEAGE | successor_instrument_id | UUID | FK | Resulting instrument (`INSTRUMENT.instrument_id`, nullable for liquidations) |
| INSTRUMENT_LINEAGE | event_type | string | | Event classification (`merger`, `acquisition`, `spinoff`, `conversion`, `bankruptcy`) |
| INSTRUMENT_LINEAGE | effective_date | date | | Effective date of the corporate action |
| INSTRUMENT_LINEAGE | ratio | numeric | | Conversion or split ratio where applicable |
| INSTRUMENT_LINEAGE | notes | string | | Optional event metadata or details |
| INSTRUMENT_LINEAGE | created_at | timestamptz | | Record creation timestamp |
| INSTRUMENT_LINEAGE | updated_at | timestamptz | | Record last-updated timestamp |
| LISTING | listing_id | UUID | PK | Immutable internal identifier for the exchange listing |
| LISTING | instrument_id | UUID | FK | Reference to the underlying instrument (`INSTRUMENT.instrument_id`) |
| LISTING | exchange | string | | Exchange / market venue MIC code (e.g., `XNAS`, `XNYS`); unique with `listing_id` |
| LISTING | currency | string | | Trading currency code (e.g., `USD`) |
| LISTING | is_primary | boolean | | Whether this is the *current* primary listing for the instrument |
| LISTING | status | string | | Current listing status (`active`, `delisted`, `suspended`) |
| LISTING | listed_date | date | | Initial listing date on this exchange |
| LISTING | delisted_date | date | | Delisting date (`NULL` if active) |
| LISTING | delisting_reason | string | | Reason for delisting (`merger`, `bankruptcy`, `voluntary`, `non_compliance`) |
| LISTING | created_at | timestamptz | | Record creation timestamp |
| LISTING | updated_at | timestamptz | | Record last-updated timestamp |
| LISTING_TICKER | listing_ticker_id | UUID | PK | Unique identifier for the ticker validity period |
| LISTING_TICKER | listing_id | UUID | FK | Reference to the listing (composite FK `(listing_id, exchange)` → `LISTING`) |
| LISTING_TICKER | exchange | string | FK | Denormalized exchange MIC matching `LISTING.exchange` for temporal exclusion |
| LISTING_TICKER | ticker | string | | Trading symbol on the exchange during this period |
| LISTING_TICKER | valid_from | date | | Start date of ticker validity (inclusive) |
| LISTING_TICKER | valid_to | date | | End date of ticker validity (exclusive; `NULL` if currently active) |
| LISTING_TICKER | created_at | timestamptz | | Record creation timestamp |
| LISTING_TICKER | updated_at | timestamptz | | Record last-updated timestamp |
| SECURITY_IDENTIFIER | identifier_id | UUID | PK | Unique identifier for the security identifier record |
| SECURITY_IDENTIFIER | instrument_id | UUID | FK | Reference to the instrument (`INSTRUMENT.instrument_id`) |
| SECURITY_IDENTIFIER | identifier_type | string | | Instrument-level scheme (`ISIN`, `CUSIP`, `FIGI_COMPOSITE`) |
| SECURITY_IDENTIFIER | identifier_value | string | | Identifier value in the specified scheme |
| SECURITY_IDENTIFIER | valid_from | date | | Start date of identifier validity (inclusive) |
| SECURITY_IDENTIFIER | valid_to | date | | End date of identifier validity (exclusive; `NULL` if currently active) |
| SECURITY_IDENTIFIER | created_at | timestamptz | | Record creation timestamp |
| SECURITY_IDENTIFIER | updated_at | timestamptz | | Record last-updated timestamp |
| LISTING_IDENTIFIER | listing_identifier_id | UUID | PK | Unique identifier for the listing identifier record |
| LISTING_IDENTIFIER | listing_id | UUID | FK | Reference to the listing (`LISTING.listing_id`) |
| LISTING_IDENTIFIER | identifier_type | string | | Listing-level scheme (`SEDOL`, `RIC`, `BBG_TICKER`, `FIGI_EXCHANGE`) |
| LISTING_IDENTIFIER | identifier_value | string | | Listing-level identifier value in the specified scheme |
| LISTING_IDENTIFIER | valid_from | date | | Start date of identifier validity (inclusive) |
| LISTING_IDENTIFIER | valid_to | date | | End date of identifier validity (exclusive; `NULL` if currently active) |
| LISTING_IDENTIFIER | created_at | timestamptz | | Record creation timestamp |
| LISTING_IDENTIFIER | updated_at | timestamptz | | Record last-updated timestamp |
| FILING | filing_id | UUID | PK | Unique identifier for the regulatory filing |
| FILING | issuer_id | UUID | FK | Reference to the filing issuer (`ISSUER.issuer_id`) |
| FILING | accession_number | string | UK | Unique SEC filing accession number |
| FILING | filing_type | string | | Regulatory form type (e.g., `10-K`, `10-Q`, `8-K`) |
| FILING | period_end_date | date | | Fiscal period end date covered by the filing |
| FILING | filing_date | date | | Official filing date |
| FILING | accepted_at | timestamptz | | Exact SEC acceptance timestamp for point-in-time availability |
| FILING | source_url | string | | Source document URL |
| FILING | created_at | timestamptz | | Record creation timestamp |
| FILING | updated_at | timestamptz | | Record last-updated timestamp |

```mermaid
erDiagram
    ISSUER ||--o{ ISSUER_HISTORY : has_history
    ISSUER ||--o{ INSTRUMENT : issues
    ISSUER ||--o{ FILING : publishes
    INSTRUMENT ||--o{ LISTING : traded_as
    INSTRUMENT ||--o{ SECURITY_IDENTIFIER : identified_by
    INSTRUMENT ||--o{ INSTRUMENT_LINEAGE : predecessor_of
    INSTRUMENT |o--o{ INSTRUMENT_LINEAGE : successor_of
    LISTING ||--o{ LISTING_TICKER : uses_ticker
    LISTING ||--o{ LISTING_IDENTIFIER : has

    ISSUER {
        UUID issuer_id PK
        string status
        timestamptz created_at
        timestamptz updated_at
    }

    ISSUER_HISTORY {
        UUID issuer_history_id PK
        UUID issuer_id FK
        string legal_name
        string cik
        string country
        date valid_from
        date valid_to
        timestamptz created_at
        timestamptz updated_at
    }

    INSTRUMENT {
        UUID instrument_id PK
        UUID issuer_id FK
        string security_type
        string share_class
        string share_class_figi
        boolean is_primary
        string status
        timestamptz created_at
        timestamptz updated_at
    }

    INSTRUMENT_LINEAGE {
        UUID lineage_id PK
        UUID predecessor_instrument_id FK
        UUID successor_instrument_id FK
        string event_type
        date effective_date
        numeric ratio
        string notes
        timestamptz created_at
        timestamptz updated_at
    }

    LISTING {
        UUID listing_id PK
        UUID instrument_id FK
        string exchange
        string currency
        boolean is_primary
        string status
        date listed_date
        date delisted_date
        string delisting_reason
        timestamptz created_at
        timestamptz updated_at
    }

    LISTING_TICKER {
        UUID listing_ticker_id PK
        UUID listing_id FK
        string exchange FK
        string ticker
        date valid_from
        date valid_to
        timestamptz created_at
        timestamptz updated_at
    }

    SECURITY_IDENTIFIER {
        UUID identifier_id PK
        UUID instrument_id FK
        string identifier_type
        string identifier_value
        date valid_from
        date valid_to
        timestamptz created_at
        timestamptz updated_at
    }

    LISTING_IDENTIFIER {
        UUID listing_identifier_id PK
        UUID listing_id FK
        string identifier_type
        string identifier_value
        date valid_from
        date valid_to
        timestamptz created_at
        timestamptz updated_at
    }

    FILING {
        UUID filing_id PK
        UUID issuer_id FK
        string accession_number UK
        string filing_type
        date period_end_date
        date filing_date
        timestamptz accepted_at
        string source_url
        timestamptz created_at
        timestamptz updated_at
    }
```

## Temporal & Constraint Conventions

- **Half-open validity intervals**: All `valid_from` / `valid_to` ranges follow `[valid_from, valid_to)`, where `valid_to IS NULL` indicates a currently active record.
- **Non-overlapping temporal uniqueness (PostgreSQL `EXCLUDE USING gist`)**:
  - `LISTING` carries a unique constraint on `(listing_id, exchange)` so `LISTING_TICKER` can enforce a composite foreign key `(listing_id, exchange) REFERENCES listing(listing_id, exchange)` and an exclusion constraint `EXCLUDE USING gist (exchange WITH =, ticker WITH =, daterange(valid_from, valid_to, '[)') WITH &&)`. This prevents two listings on the same exchange from sharing a ticker simultaneously while allowing ticker reuse after delisting or symbol change.
  - Apply equivalent `EXCLUDE USING gist` constraints on `ISSUER_HISTORY`, `SECURITY_IDENTIFIER`, and `LISTING_IDENTIFIER` to prevent overlapping validity intervals.
- **Current-state flags vs. survivorship bias**: `status` (on `ISSUER`, `INSTRUMENT`, `LISTING`) and `is_primary` (on `INSTRUMENT`, `LISTING`) represent *current* state only. Historical and backtest queries must filter using validity/lifecycle dates (`listed_date`, `delisted_date`, `valid_from`/`valid_to`, `INSTRUMENT_LINEAGE.effective_date`) and never `WHERE status = 'active'`.
- **Audit & point-in-time timestamps**: Reference tables use valid-time intervals plus `created_at` / `updated_at` audit columns (v1). Strict point-in-time knowledge timestamps are tracked via `FILING.accepted_at` (and on market/fundamental time-series data) to prevent look-ahead bias.
