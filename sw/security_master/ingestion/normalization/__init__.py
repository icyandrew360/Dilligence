"""Normalization helpers for SEC EDGAR and OpenFIGI reference data."""

from sw.security_master.domain.models.issuer import normalize_cik
from sw.security_master.ingestion.normalization.assembler import (
    build_normalized_instruments,
    compute_issuer_input_fingerprint,
    extract_fallback_ticker_entries_from_submissions,
    resolve_effective_ticker_entries,
)
from sw.security_master.ingestion.normalization.corporate_actions_parser import (
    load_corporate_action_file,
    parse_corporate_action_bytes,
)
from sw.security_master.ingestion.normalization.country import normalize_sec_country
from sw.security_master.ingestion.normalization.mic import (
    PRIMARY_MIC_RANK,
    MicInfo,
    map_openfigi_exch_code_to_mic,
    map_sec_exchange_to_mic,
    openfigi_exch_codes_for_mic,
    resolve_mic_info,
)
from sw.security_master.ingestion.normalization.openfigi_matcher import (
    OpenFigiLookupKey,
    OpenFigiLookupResult,
    build_openfigi_lookup_key,
    lookup_key_for_ticker_entry,
    select_best_openfigi_match,
)
from sw.security_master.ingestion.normalization.sec_parser import (
    extract_earliest_filing_date,
    normalize_former_names,
    parse_company_tickers_exchange,
    parse_filings_columnar,
    parse_sec_submissions,
)
from sw.security_master.ingestion.normalization.security_type import (
    SecurityTypeClassification,
    classify_openfigi_security_type,
    extract_share_class,
)
from sw.security_master.ingestion.normalization.ticker import (
    normalize_sec_ticker,
    sec_ticker_to_openfigi_candidates,
)

__all__ = [
    "PRIMARY_MIC_RANK",
    "MicInfo",
    "OpenFigiLookupKey",
    "OpenFigiLookupResult",
    "SecurityTypeClassification",
    "build_normalized_instruments",
    "build_openfigi_lookup_key",
    "classify_openfigi_security_type",
    "compute_issuer_input_fingerprint",
    "extract_earliest_filing_date",
    "extract_fallback_ticker_entries_from_submissions",
    "extract_share_class",
    "load_corporate_action_file",
    "lookup_key_for_ticker_entry",
    "map_openfigi_exch_code_to_mic",
    "map_sec_exchange_to_mic",
    "normalize_cik",
    "normalize_former_names",
    "normalize_sec_country",
    "normalize_sec_ticker",
    "openfigi_exch_codes_for_mic",
    "parse_company_tickers_exchange",
    "parse_corporate_action_bytes",
    "parse_filings_columnar",
    "parse_sec_submissions",
    "resolve_effective_ticker_entries",
    "resolve_mic_info",
    "sec_ticker_to_openfigi_candidates",
    "select_best_openfigi_match",
]
