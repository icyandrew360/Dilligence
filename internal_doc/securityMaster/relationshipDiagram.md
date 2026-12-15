```mermaid
erDiagram
    ISSUER ||--o{ INSTRUMENT : issues
    INSTRUMENT ||--o{ LISTING : traded_as
    INSTRUMENT ||--o{ SECURITY_IDENTIFIER : identified_by
    LISTING ||--o{ LISTING_IDENTIFIER : has
    ISSUER ||--o{ FILING : publishes

    ISSUER {
        UUID issuer_id PK
        string legal_name
        string cik
        string country
    }

    INSTRUMENT {
        UUID instrument_id PK
        UUID issuer_id FK
        string security_type
        string share_class
        string figi
    }

    LISTING {
        UUID listing_id PK
        UUID instrument_id FK
        string ticker
        string exchange
        string currency
        date valid_from
        date valid_to
    }

    SECURITY_IDENTIFIER {
        UUID identifier_id PK
        UUID instrument_id FK
        string identifier_type
        string identifier_value
    }

    LISTING_IDENTIFIER {
        UUID listing_identifier_id PK
        UUID listing_id FK
        string identifier_type
        string identifier_value
    }

    FILING {
        UUID filing_id PK
        UUID issuer_id FK
        string accession_number
        string filing_type
    }
```
