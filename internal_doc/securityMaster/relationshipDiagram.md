| Entity | Field | Type | Key | Description |
| --- | --- | --- | --- | --- |
| ISSUER | issuer_id | UUID | PK | Unique identifier for the issuing entity |
| ISSUER | legal_name | string | | Official legal name of the issuer |
| ISSUER | cik | string | | SEC Central Index Key for the issuer |
| ISSUER | country | string | | Country of incorporation or domicile |
| INSTRUMENT | instrument_id | UUID | PK | Unique identifier for the financial instrument |
| INSTRUMENT | issuer_id | UUID | FK | Reference to the issuing entity (`ISSUER.issuer_id`) |
| INSTRUMENT | security_type | string | | Classification of the security (e.g., common stock, preferred, debt) |
| INSTRUMENT | share_class | string | | Share class designation (e.g., Class A, Class B) |
| INSTRUMENT | figi | string | | Financial Instrument Global Identifier |
| LISTING | listing_id | UUID | PK | Unique identifier for the exchange listing |
| LISTING | instrument_id | UUID | FK | Reference to the underlying instrument (`INSTRUMENT.instrument_id`) |
| LISTING | ticker | string | | Trading symbol on the exchange |
| LISTING | exchange | string | | Exchange or market venue code |
| LISTING | currency | string | | Trading currency code (e.g., USD) |
| LISTING | valid_from | date | | Start date of the listing's validity period |
| LISTING | valid_to | date | | End date of the listing's validity period |
| SECURITY_IDENTIFIER | identifier_id | UUID | PK | Unique identifier for the security identifier record |
| SECURITY_IDENTIFIER | instrument_id | UUID | FK | Reference to the instrument (`INSTRUMENT.instrument_id`) |
| SECURITY_IDENTIFIER | identifier_type | string | | Identifier scheme (e.g., ISIN, CUSIP, SEDOL) |
| SECURITY_IDENTIFIER | identifier_value | string | | Identifier value in the specified scheme |
| LISTING_IDENTIFIER | listing_identifier_id | UUID | PK | Unique identifier for the listing identifier record |
| LISTING_IDENTIFIER | listing_id | UUID | FK | Reference to the listing (`LISTING.listing_id`) |
| LISTING_IDENTIFIER | identifier_type | string | | Listing-level identifier scheme (e.g., RIC, BBG ticker) |
| LISTING_IDENTIFIER | identifier_value | string | | Listing-level identifier value in the specified scheme |
| FILING | filing_id | UUID | PK | Unique identifier for the regulatory filing |
| FILING | issuer_id | UUID | FK | Reference to the filing issuer (`ISSUER.issuer_id`) |
| FILING | accession_number | string | | Unique SEC filing accession number |
| FILING | filing_type | string | | Regulatory form type (e.g., 10-K, 10-Q, 8-K) |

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
