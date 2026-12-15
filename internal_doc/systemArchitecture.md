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