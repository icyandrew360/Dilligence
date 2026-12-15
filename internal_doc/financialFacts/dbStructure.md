| Field | Description |
| --- | --- |
| fact_id | Unique fact observation |
| issuer_id | Reporting entity |
| concept_id | Standardized financial concept |
| source_concept | Original XBRL concept |
| value | Reported numerical value |
| unit | USD, shares, USD/share, etc. |
| period_start | Reporting period beginning |
| period_end | Reporting period ending |
| period_type | Instantaneous or duration |
| fiscal_year | Reported fiscal year |
| fiscal_period | Annual, quarterly or other |
| accession_number | Source filing reference |
| filed_at | Filing timestamp |
| available_at | Eligible knowledge timestamp |
| ingested_at | Dilligence ingestion timestamp |
| source_revision | Version or revision reference |
| mapping_version | Concept mapping version |

```mermaid

erDiagram
    ISSUER ||--o{ FINANCIAL_FACT : reports
    FINANCIAL_CONCEPT ||--o{ FINANCIAL_FACT : classifies
    FILING ||--o{ FINANCIAL_FACT : supports
    FINANCIAL_FACT ||--o{ FACT_REVISION : revised_by

    ISSUER {
        UUID issuer_id PK
        string legal_name
    }

    FINANCIAL_CONCEPT {
        UUID concept_id PK
        string standardized_name
        string canonical_unit
    }

    FILING {
        UUID filing_id PK
        string accession_number
        timestamp available_at
        string form_type
    }

    FINANCIAL_FACT {
        UUID fact_id PK
        UUID issuer_id FK
        UUID concept_id FK
        UUID filing_id FK
        decimal value
        string unit
        date period_start
        date period_end
        timestamp available_at
    }

    FACT_REVISION {
        UUID revision_id PK
        UUID fact_id FK
        UUID replacement_fact_id FK
        string revision_reason
    }

```