"""Operating MIC (ISO 10383) and default trading currency registry for US venues."""

from __future__ import annotations

from dataclasses import dataclass

from sw.security_master.domain.policies.rankings import PRIMARY_MIC_RANK


@dataclass(frozen=True)
class MicInfo:
    """Canonical Operating MIC metadata for a US trading venue."""

    mic: str
    currency: str
    openfigi_exch_codes: tuple[str, ...]
    openfigi_mic_codes: tuple[str, ...]
    primary_rank: int


_MIC_REGISTRY: dict[str, MicInfo] = {
    "XNYS": MicInfo(
        mic="XNYS",
        currency="USD",
        openfigi_exch_codes=("UN",),
        openfigi_mic_codes=("XNYS",),
        primary_rank=PRIMARY_MIC_RANK["XNYS"],
    ),
    "XNAS": MicInfo(
        mic="XNAS",
        currency="USD",
        openfigi_exch_codes=("UW", "UQ", "UR"),
        openfigi_mic_codes=("XNGS", "XNMS", "XNCM", "XNAS"),
        primary_rank=PRIMARY_MIC_RANK["XNAS"],
    ),
    "XASE": MicInfo(
        mic="XASE",
        currency="USD",
        openfigi_exch_codes=("UA",),
        openfigi_mic_codes=("XASE",),
        primary_rank=PRIMARY_MIC_RANK["XASE"],
    ),
    "ARCX": MicInfo(
        mic="ARCX",
        currency="USD",
        openfigi_exch_codes=("UP",),
        openfigi_mic_codes=("ARCX",),
        primary_rank=PRIMARY_MIC_RANK["ARCX"],
    ),
    "BATS": MicInfo(
        mic="BATS",
        currency="USD",
        openfigi_exch_codes=("UF",),
        openfigi_mic_codes=("BATS",),
        primary_rank=PRIMARY_MIC_RANK["BATS"],
    ),
    "IEXG": MicInfo(
        mic="IEXG",
        currency="USD",
        openfigi_exch_codes=("VF",),
        openfigi_mic_codes=("IEXG",),
        primary_rank=PRIMARY_MIC_RANK["IEXG"],
    ),
    "OTCM": MicInfo(
        mic="OTCM",
        currency="USD",
        openfigi_exch_codes=("PQ", "UV", "UD", "OO"),
        openfigi_mic_codes=("OTCM", "OOTC", "OTCQ", "OTCB", "PINX"),
        primary_rank=PRIMARY_MIC_RANK["OTCM"],
    ),
}

_SEC_LABEL_TO_MIC: dict[str, str] = {
    # Nasdaq
    "NASDAQ": "XNAS",
    "NASDAQGS": "XNAS",
    "NASDAQGM": "XNAS",
    "NASDAQCM": "XNAS",
    "NASDAQ CAPITAL MARKET": "XNAS",
    "NASDAQ GLOBAL MARKET": "XNAS",
    "NASDAQ GLOBAL SELECT": "XNAS",
    "XNAS": "XNAS",
    "XNGS": "XNAS",
    "XNMS": "XNAS",
    "XNCM": "XNAS",
    # NYSE
    "NYSE": "XNYS",
    "NEW YORK STOCK EXCHANGE": "XNYS",
    "XNYS": "XNYS",
    # NYSE American / AMEX
    "NYSE AMERICAN": "XASE",
    "NYSE MKT": "XASE",
    "NYSEAMER": "XASE",
    "AMEX": "XASE",
    "XASE": "XASE",
    # NYSE Arca
    "NYSE ARCA": "ARCX",
    "NYSEARCA": "ARCX",
    "ARCA": "ARCX",
    "ARCX": "ARCX",
    # CBOE / BATS
    "CBOE": "BATS",
    "BATS": "BATS",
    "CBOE BZX": "BATS",
    "CBOEBZX": "BATS",
    "BZX": "BATS",
    # IEX
    "IEX": "IEXG",
    "IEXG": "IEXG",
    # OTC
    "OTC": "OTCM",
    "OTCM": "OTCM",
    "OTCMKTS": "OTCM",
    "OTCQX": "OTCM",
    "OTCQB": "OTCM",
    "PINK": "OTCM",
    "OTCBB": "OTCM",
    "OOTC": "OTCM",
}

_OPENFIGI_EXCH_TO_MIC: dict[str, str] = {
    exch_code: mic
    for mic, info in _MIC_REGISTRY.items()
    for exch_code in info.openfigi_exch_codes
}


def resolve_mic_info(mic: str) -> MicInfo | None:
    """Return canonical MicInfo for a supported Operating MIC."""
    return _MIC_REGISTRY.get(mic.strip().upper())


def map_sec_exchange_to_mic(label: str | None) -> MicInfo | None:
    """Map an SEC EDGAR exchange label to canonical Operating MIC + currency metadata."""
    if not label:
        return None
    cleaned = " ".join(label.strip().upper().split())
    mic = _SEC_LABEL_TO_MIC.get(cleaned)
    if mic is None:
        return None
    return _MIC_REGISTRY[mic]


def map_openfigi_exch_code_to_mic(exch_code: str | None) -> MicInfo | None:
    """Map an OpenFIGI Bloomberg venue exchCode (excluding composite 'US') to Operating MIC."""
    if not exch_code:
        return None
    cleaned = exch_code.strip().upper()
    if cleaned == "US":
        return None
    mic = _OPENFIGI_EXCH_TO_MIC.get(cleaned)
    if mic is None:
        return None
    return _MIC_REGISTRY[mic]


def openfigi_exch_codes_for_mic(mic: str) -> tuple[str, ...]:
    """Return the venue-specific OpenFIGI Bloomberg exchCodes for an Operating MIC."""
    info = resolve_mic_info(mic)
    if info is None:
        return ()
    return info.openfigi_exch_codes
