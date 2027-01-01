import type { components } from '@/core/api/generated/schema';
import { normalizeUpperCode, padCik } from '@/core/utils/formatters';

export type ResolutionIdentifierType = components['schemas']['ResolutionIdentifierType'];

export type DetectedQueryKind = 'empty' | 'cik' | 'identifier' | 'ticker' | 'issuer';

export interface DetectedQuery {
  /** Original trimmed query text. */
  raw: string;
  /** Primary normalized lookup token (e.g. 10-digit CIK, uppercased code, or issuer text). */
  value: string;
  /** Primary detected search kind. */
  kind: DetectedQueryKind;
  /** True when the user supplied an explicit prefix override (e.g. `isin:...`, `cik:...`). */
  isExplicit: boolean;
  /** Normalized explicit prefix label when `isExplicit` is true. */
  explicitPrefix: string | null;
  /** Primary identifier scheme(s) to query via `GET /api/v1/resolve/identifier`. */
  identifierSchemes: ReadonlyArray<ResolutionIdentifierType>;
  /** Secondary speculative identifier scheme(s) whose 404s are silently ignored. */
  secondaryIdentifierSchemes: ReadonlyArray<ResolutionIdentifierType>;
  /** Whether to query `GET /api/v1/resolve/ticker/matches`. */
  includeTickerLookup: boolean;
  /** Uppercased ticker token when `includeTickerLookup` is true. */
  tickerCandidate: string | null;
  /** Optional exchange MIC parsed from `ticker:AAPL@XNAS` or `ticker:AAPL:XNAS`. */
  tickerExchange: string | null;
  /** Whether to query `GET /api/v1/resolve/issuer/cik/{cik}`. */
  includeCikLookup: boolean;
  /** 10-digit zero-padded CIK when `includeCikLookup` is true. */
  cikCandidate: string | null;
  /** Whether to query `GET /api/v1/issuers/summaries?q=...`. */
  includeIssuerSummaries: boolean;
  /** Substring query passed to `GET /api/v1/issuers/summaries`. */
  issuerQuery: string | null;
}

const EXPLICIT_IDENTIFIER_PREFIXES: Record<string, ResolutionIdentifierType> = {
  isin: 'ISIN',
  cusip: 'CUSIP',
  sedol: 'SEDOL',
  figi: 'FIGI_COMPOSITE',
  figi_composite: 'FIGI_COMPOSITE',
  bbgid: 'FIGI_COMPOSITE',
  share_class_figi: 'SHARE_CLASS_FIGI',
  scfigi: 'SHARE_CLASS_FIGI',
  figi_exchange: 'FIGI_EXCHANGE',
  ric: 'RIC',
  bbg: 'BBG_TICKER',
  bbg_ticker: 'BBG_TICKER',
};

const EXPLICIT_PREFIX_REGEX = /^([a-zA-Z_]+)\s*:\s*(.*)$/;
const CIK_WITH_PREFIX_REGEX = /^cik\s*(\d{1,10})$/i;
const PURE_DIGITS_CIK_REGEX = /^\d{1,10}$/;
const FIGI_REGEX = /^BBG[A-Z0-9]{9}$/;
const ISIN_REGEX = /^[A-Z]{2}[A-Z0-9]{9}\d$/;
const ALNUM_12_WITH_LETTER_AND_DIGIT_REGEX = /^(?=.*[A-Z])(?=.*\d)[A-Z0-9]{12}$/;
const ALNUM_9_WITH_LETTER_AND_DIGIT_REGEX = /^(?=.*[A-Z])(?=.*\d)[A-Z0-9]{9}$/;
const ALNUM_7_WITH_LETTER_AND_DIGIT_REGEX = /^(?=.*[A-Z])(?=.*\d)[A-Z0-9]{7}$/;
const BBG_TICKER_REGEX = /^[A-Z0-9./-]+\s+[A-Z]{2}\s+(?:EQUITY|CORP|GOVT|INDEX|COMDTY)$/;
const SHORT_UPPER_TICKER_REGEX = /^[A-Z]{1,5}(?:[.-][A-Z0-9]{1,2})?$/;
const SHORT_ANYCASE_TICKER_REGEX = /^[A-Za-z]{1,5}(?:[.-][A-Za-z0-9]{1,2})?$/;

function createEmptyDetectedQuery(
  raw: string,
  overrides: Partial<Pick<DetectedQuery, 'isExplicit' | 'explicitPrefix'>> = {},
): DetectedQuery {
  return {
    raw,
    value: '',
    kind: 'empty',
    isExplicit: overrides.isExplicit ?? false,
    explicitPrefix: overrides.explicitPrefix ?? null,
    identifierSchemes: [],
    secondaryIdentifierSchemes: [],
    includeTickerLookup: false,
    tickerCandidate: null,
    tickerExchange: null,
    includeCikLookup: false,
    cikCandidate: null,
    includeIssuerSummaries: false,
    issuerQuery: null,
  };
}

function parseTickerWithOptionalExchange(rawValue: string): {
  ticker: string;
  exchange: string | null;
} {
  const trimmed = rawValue.trim();
  const separatorMatch = /^([^@:\s]+)\s*[@:]\s*([A-Za-z0-9]{2,10})$/.exec(trimmed);
  if (separatorMatch) {
    return {
      ticker: normalizeUpperCode(separatorMatch[1]),
      exchange: normalizeUpperCode(separatorMatch[2]),
    };
  }
  return {
    ticker: normalizeUpperCode(trimmed),
    exchange: null,
  };
}

/**
 * Classify a universal Command Palette input into primary + speculative lookup targets.
 *
 * Explicit prefix overrides (`cik:`, `ticker:`, `issuer:`, `isin:`, `cusip:`, `sedol:`,
 * `figi:`, `share_class_figi:`, `figi_exchange:`, `ric:`, `bbg:`) restrict execution to
 * that exact scheme. Unprefixed queries apply deterministic format heuristics.
 */
export function detectQueryKind(input: string): DetectedQuery {
  const raw = input.trim();
  if (raw.length === 0) {
    return createEmptyDetectedQuery('');
  }

  // 1. Explicit prefix override (`scheme:value`)
  const prefixMatch = EXPLICIT_PREFIX_REGEX.exec(raw);
  if (prefixMatch) {
    const prefixKey = (prefixMatch[1] ?? '').toLowerCase();
    const rest = (prefixMatch[2] ?? '').trim();

    if (prefixKey === 'cik') {
      if (rest.length === 0) {
        return createEmptyDetectedQuery(raw, { isExplicit: true, explicitPrefix: 'cik' });
      }
      const padded = padCik(rest);
      return {
        ...createEmptyDetectedQuery(raw, { isExplicit: true, explicitPrefix: 'cik' }),
        kind: 'cik',
        value: padded,
        includeCikLookup: padded.length > 0,
        cikCandidate: padded.length > 0 ? padded : null,
      };
    }

    if (prefixKey === 'ticker' || prefixKey === 'sym') {
      if (rest.length === 0) {
        return createEmptyDetectedQuery(raw, { isExplicit: true, explicitPrefix: 'ticker' });
      }
      const { ticker, exchange } = parseTickerWithOptionalExchange(rest);
      return {
        ...createEmptyDetectedQuery(raw, { isExplicit: true, explicitPrefix: 'ticker' }),
        kind: 'ticker',
        value: ticker,
        includeTickerLookup: ticker.length > 0,
        tickerCandidate: ticker.length > 0 ? ticker : null,
        tickerExchange: exchange,
      };
    }

    if (prefixKey === 'issuer' || prefixKey === 'name') {
      if (rest.length === 0) {
        return createEmptyDetectedQuery(raw, { isExplicit: true, explicitPrefix: 'issuer' });
      }
      return {
        ...createEmptyDetectedQuery(raw, { isExplicit: true, explicitPrefix: 'issuer' }),
        kind: 'issuer',
        value: rest,
        includeIssuerSummaries: true,
        issuerQuery: rest,
      };
    }

    const explicitScheme = EXPLICIT_IDENTIFIER_PREFIXES[prefixKey];
    if (explicitScheme) {
      if (rest.length === 0) {
        return createEmptyDetectedQuery(raw, {
          isExplicit: true,
          explicitPrefix: prefixKey,
        });
      }
      const upperValue = normalizeUpperCode(rest);
      return {
        ...createEmptyDetectedQuery(raw, {
          isExplicit: true,
          explicitPrefix: prefixKey,
        }),
        kind: 'identifier',
        value: upperValue,
        identifierSchemes: [explicitScheme],
      };
    }
  }

  // 2. CIK heuristics (`CIK0000320193`, `320193`, `0000320193`)
  const cikPrefixMatch = CIK_WITH_PREFIX_REGEX.exec(raw);
  if (cikPrefixMatch) {
    const digits = cikPrefixMatch[1] ?? '';
    const padded = padCik(digits);
    return {
      ...createEmptyDetectedQuery(raw),
      kind: 'cik',
      value: padded,
      includeCikLookup: true,
      cikCandidate: padded,
      includeIssuerSummaries: true,
      issuerQuery: digits,
    };
  }

  if (PURE_DIGITS_CIK_REGEX.test(raw)) {
    const padded = padCik(raw);
    const secondaryIdentifierSchemes: ResolutionIdentifierType[] = [];
    // Pure numeric 9-digit CUSIPs (e.g. 037833100) and 7-digit SEDOLs (e.g. 2046251)
    if (raw.length === 9) {
      secondaryIdentifierSchemes.push('CUSIP');
    } else if (raw.length === 7) {
      secondaryIdentifierSchemes.push('SEDOL');
    }

    return {
      ...createEmptyDetectedQuery(raw),
      kind: 'cik',
      value: padded,
      secondaryIdentifierSchemes,
      includeCikLookup: true,
      cikCandidate: padded,
      includeIssuerSummaries: true,
      issuerQuery: raw,
    };
  }

  const upper = normalizeUpperCode(raw);

  // 3. 12-char alphanumeric → FIGI / ISIN
  if (FIGI_REGEX.test(upper)) {
    return {
      ...createEmptyDetectedQuery(raw),
      kind: 'identifier',
      value: upper,
      identifierSchemes: ['FIGI_COMPOSITE'],
      secondaryIdentifierSchemes: ['SHARE_CLASS_FIGI', 'FIGI_EXCHANGE'],
    };
  }

  if (ISIN_REGEX.test(upper)) {
    return {
      ...createEmptyDetectedQuery(raw),
      kind: 'identifier',
      value: upper,
      identifierSchemes: ['ISIN'],
    };
  }

  if (ALNUM_12_WITH_LETTER_AND_DIGIT_REGEX.test(upper)) {
    return {
      ...createEmptyDetectedQuery(raw),
      kind: 'identifier',
      value: upper,
      identifierSchemes: ['ISIN', 'FIGI_COMPOSITE'],
    };
  }

  // 4. 9-char alphanumeric with digit → CUSIP (excludes pure-letter words like MICROSOFT)
  if (ALNUM_9_WITH_LETTER_AND_DIGIT_REGEX.test(upper)) {
    return {
      ...createEmptyDetectedQuery(raw),
      kind: 'identifier',
      value: upper,
      identifierSchemes: ['CUSIP'],
    };
  }

  // 5. 7-char alphanumeric with digit → SEDOL (excludes pure-letter words like NETFLIX)
  if (ALNUM_7_WITH_LETTER_AND_DIGIT_REGEX.test(upper)) {
    return {
      ...createEmptyDetectedQuery(raw),
      kind: 'identifier',
      value: upper,
      identifierSchemes: ['SEDOL'],
    };
  }

  // 6. Bloomberg ticker shape (`AAPL US Equity`)
  if (BBG_TICKER_REGEX.test(upper)) {
    return {
      ...createEmptyDetectedQuery(raw),
      kind: 'identifier',
      value: upper,
      identifierSchemes: ['BBG_TICKER'],
    };
  }

  // 7. Short uppercase token → Ticker (with secondary issuer summary match & optional RIC if dotted)
  if (SHORT_UPPER_TICKER_REGEX.test(raw)) {
    const secondaryIdentifierSchemes: ResolutionIdentifierType[] = raw.includes('.') ? ['RIC'] : [];
    return {
      ...createEmptyDetectedQuery(raw),
      kind: 'ticker',
      value: raw,
      secondaryIdentifierSchemes,
      includeTickerLookup: true,
      tickerCandidate: raw,
      includeIssuerSummaries: true,
      issuerQuery: raw,
    };
  }

  // 8. Free text → Issuer search (plus speculative ticker lookup when single short token like `aapl`)
  const canSpeculateTicker = SHORT_ANYCASE_TICKER_REGEX.test(raw);
  return {
    ...createEmptyDetectedQuery(raw),
    kind: 'issuer',
    value: raw,
    includeIssuerSummaries: true,
    issuerQuery: raw,
    includeTickerLookup: canSpeculateTicker,
    tickerCandidate: canSpeculateTicker ? upper : null,
  };
}
