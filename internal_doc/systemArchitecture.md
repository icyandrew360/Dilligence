| Layer | Component | Description |
| --- | --- | --- |
| External Data Sources | SEC EDGAR / XBRL | Public company filings and structured XBRL financial disclosures |
| External Data Sources | Market Data Provider | Daily market prices, trading volumes, and corporate action feeds |
| External Data Sources | Security Reference Data | Issuer metadata, exchange listings, and security identifiers |
| Data Ingestion Layer | Ingestion Orchestrator | Schedules, coordinates, and tracks ingestion runs across connectors |
| Data Ingestion Layer | SEC Connector | Fetches filings and XBRL submissions from SEC EDGAR |
| Data Ingestion Layer | Market Data Connector | Pulls daily market prices and corporate action feeds |
| Data Ingestion Layer | Reference Data Connector | Retrieves security reference and identifier feeds |
| Raw Data Layer | Immutable Raw Object Storage | Append-only archive of unmodified ingested payloads |
| Raw Data Layer | Source Manifests and Checksums | Integrity hashes and manifest records for raw ingested files |
| Processing Layer | Parsing and Normalization | Extracts and standardizes raw filings, market data, and reference feeds |
| Processing Layer | Security Identity Resolution | Maps external identifiers to canonical issuer, instrument, and listing IDs |
| Processing Layer | Financial Transformations | Standardizes concepts, units, and reporting periods into structured facts |
| Processing Layer | Data Quality Validation | Validates completeness, consistency, and schema rules before publishing |
| Standardized Data Layer | Security Master | Canonical registry of issuers, instruments, listings, and identifiers |
| Standardized Data Layer | Daily Prices and Corporate Actions | Standardized daily pricing, splits, and dividend history |
| Standardized Data Layer | Fundamental Facts | Point-in-time standardized financial statement facts and revisions |
| Standardized Data Layer | Filing and Availability Events | Filing timestamps and knowledge-availability event log |
| Governance and Control | Ingestion Metadata | Operational state, run logs, and watermarks for ingestion jobs |
| Governance and Control | Lineage and Audit Records | End-to-end provenance and validation audit trail |
| Governance and Control | Dataset Snapshots | Point-in-time versioned snapshots of standardized datasets |
| Downstream Consumers | Data Access API | Unified query interface serving standardized datasets to consumers |
| Downstream Consumers | Quantitative Research Engine | Research environment consuming market and fundamental data |
| Downstream Consumers | Backtesting Engine | Strategy simulation engine consuming point-in-time data |

```mermaid
flowchart TB
    subgraph EXT["EXTERNAL DATA SOURCES"]
        SEC["SEC EDGAR / XBRL"]
        MKT["Market Data Provider"]
        REF["Security Reference Data"]
    end

    subgraph ING["DATA INGESTION LAYER"]
        ORCH["Ingestion Orchestrator"]
        SECAD["SEC Connector"]
        MKTAD["Market Data Connector"]
        REFAD["Reference Data Connector"]
    end

    subgraph RAW["RAW DATA LAYER"]
        RAWSTORE[("Immutable Raw Object Storage")]
        MANIFEST["Source Manifests and Checksums"]
    end

    subgraph PROC["PROCESSING LAYER"]
        PARSE["Parsing and Normalization"]
        MAP["Security Identity Resolution"]
        TRANS["Financial Transformations"]
        DQ["Data Quality Validation"]
    end

    subgraph STORE["STANDARDIZED DATA LAYER"]
        MASTER[("Security Master")]
        PRICES[("Daily Prices and Corporate Actions")]
        FACTS[("Fundamental Facts")]
        EVENTS[("Filing and Availability Events")]
    end

    subgraph CONTROL["GOVERNANCE AND CONTROL"]
        META[("Ingestion Metadata")]
        AUDIT[("Lineage and Audit Records")]
        SNAP[("Dataset Snapshots")]
    end

    subgraph CONSUME["DOWNSTREAM CONSUMERS"]
        API["Data Access API"]
        RESEARCH["Quantitative Research Engine"]
        BACKTEST["Backtesting Engine"]
    end

    SEC --> SECAD
    MKT --> MKTAD
    REF --> REFAD

    ORCH --> SECAD
    ORCH --> MKTAD
    ORCH --> REFAD

    SECAD --> RAWSTORE
    MKTAD --> RAWSTORE
    REFAD --> RAWSTORE
    RAWSTORE --> MANIFEST

    RAWSTORE --> PARSE
    PARSE --> MAP
    MAP --> TRANS
    TRANS --> DQ

    DQ --> MASTER
    DQ --> PRICES
    DQ --> FACTS
    DQ --> EVENTS

    ORCH --> META
    DQ --> AUDIT
    STORE --> SNAP

    MASTER --> API
    PRICES --> API
    FACTS --> API
    EVENTS --> API

    API --> RESEARCH
    API --> BACKTEST

```