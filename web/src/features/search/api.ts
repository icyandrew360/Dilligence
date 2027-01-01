import { apiClient } from '@/core/api/client';
import type { components } from '@/core/api/generated/schema';
import { isApiProblemError } from '@/core/api/problem';
import { todayIsoDate } from '@/core/utils/dates';
import type { DetectedQuery, ResolutionIdentifierType } from './detectQueryKind';

export type ResolvedSecurity = components['schemas']['ResolvedSecurity'];
export type ResolvedIssuer = components['schemas']['ResolvedIssuer'];
export type IssuerSummaryResponse = components['schemas']['IssuerSummaryResponse'];
export type IssuerSummaryPageResponse = components['schemas']['IssuerSummaryPageResponse'];
export type IssuerStatus = components['schemas']['IssuerStatus'];

export const DEFAULT_ISSUER_SEARCH_LIMIT = 8;

export interface SearchIssuerResult {
  issuer_id: string;
  legal_name: string | null;
  cik: string | null;
  country: string | null;
  status: IssuerStatus | null;
  instrument_count: number | null;
  matchedVia: 'cik' | 'summary';
}

export interface GlobalSearchResults {
  query: DetectedQuery;
  effectiveAsOf: string;
  issuers: ReadonlyArray<SearchIssuerResult>;
  tickers: ReadonlyArray<ResolvedSecurity>;
  identifiers: ReadonlyArray<ResolvedSecurity>;
  /** Non-null only when a primary lookup failed with a non-404/non-abort error and no results were found. */
  error: Error | null;
}

export async function fetchTickerMatches(params: {
  ticker: string;
  exchange?: string | null;
  asOf: string;
  signal?: AbortSignal;
}): Promise<ResolvedSecurity[]> {
  return apiClient.get<ResolvedSecurity[]>('/api/v1/resolve/ticker/matches', {
    query: {
      ticker: params.ticker,
      exchange: params.exchange ?? undefined,
      as_of: params.asOf,
    },
    signal: params.signal,
  });
}

export async function fetchResolvedIdentifier(params: {
  identifierType: ResolutionIdentifierType;
  identifierValue: string;
  asOf: string;
  signal?: AbortSignal;
}): Promise<ResolvedSecurity> {
  return apiClient.get<ResolvedSecurity>('/api/v1/resolve/identifier', {
    query: {
      identifier_type: params.identifierType,
      identifier_value: params.identifierValue,
      as_of: params.asOf,
    },
    signal: params.signal,
  });
}

export async function fetchIssuerByCik(params: {
  cik: string;
  asOf: string;
  includeInstruments?: boolean;
  signal?: AbortSignal;
}): Promise<ResolvedIssuer> {
  return apiClient.get<ResolvedIssuer>(
    `/api/v1/resolve/issuer/cik/${encodeURIComponent(params.cik)}`,
    {
      query: {
        as_of: params.asOf,
        include_instruments: params.includeInstruments ?? false,
      },
      signal: params.signal,
    },
  );
}

export async function fetchIssuerSummaries(params: {
  q: string;
  asOf?: string | null;
  limit?: number;
  signal?: AbortSignal;
}): Promise<IssuerSummaryPageResponse> {
  return apiClient.get<IssuerSummaryPageResponse>('/api/v1/issuers/summaries', {
    query: {
      q: params.q,
      as_of: params.asOf ?? undefined,
      limit: params.limit ?? DEFAULT_ISSUER_SEARCH_LIMIT,
      offset: 0,
    },
    signal: params.signal,
  });
}

function isAbortError(error: unknown): boolean {
  return (
    (error instanceof DOMException && error.name === 'AbortError') ||
    (error instanceof Error && error.name === 'AbortError')
  );
}

function isIgnorableLookupError(error: unknown, isSpeculative: boolean): boolean {
  if (isAbortError(error)) {
    return true;
  }
  if (isApiProblemError(error)) {
    // 404 is an expected "no match" outcome for PIT resolution endpoints.
    if (error.isNotFound) {
      return true;
    }
    // Speculative secondary lookups should also silently ignore 409/422 mismatches.
    if (isSpeculative && (error.status === 409 || error.status === 422)) {
      return true;
    }
  }
  return false;
}

/**
 * Execute all applicable lookup requests for a classified Command Palette query
 * in parallel, forwarding `AbortSignal` and gracefully suppressing 404/speculative misses.
 */
export async function executeGlobalSearch(
  detected: DetectedQuery,
  options: {
    asOfDate: string | null;
    signal?: AbortSignal;
  },
): Promise<GlobalSearchResults> {
  const effectiveAsOf = options.asOfDate ?? todayIsoDate();

  if (detected.kind === 'empty') {
    return {
      query: detected,
      effectiveAsOf,
      issuers: [],
      tickers: [],
      identifiers: [],
      error: null,
    };
  }

  let firstFatalError: Error | null = null;
  const recordFatalError = (error: unknown, isSpeculative: boolean) => {
    if (isAbortError(error)) {
      throw error;
    }
    if (isIgnorableLookupError(error, isSpeculative)) {
      return;
    }
    if (!isSpeculative && firstFatalError === null) {
      firstFatalError = error instanceof Error ? error : new Error(String(error));
    }
  };

  const cikPromise =
    detected.includeCikLookup && detected.cikCandidate
      ? fetchIssuerByCik({
          cik: detected.cikCandidate,
          asOf: effectiveAsOf,
          signal: options.signal,
        }).catch((err: unknown) => {
          recordFatalError(err, detected.kind !== 'cik');
          return null;
        })
      : Promise.resolve<ResolvedIssuer | null>(null);

  const issuerSummariesPromise =
    detected.includeIssuerSummaries && detected.issuerQuery
      ? fetchIssuerSummaries({
          q: detected.issuerQuery,
          asOf: options.asOfDate,
          limit: DEFAULT_ISSUER_SEARCH_LIMIT,
          signal: options.signal,
        }).catch((err: unknown) => {
          recordFatalError(err, detected.kind !== 'issuer');
          return null;
        })
      : Promise.resolve<IssuerSummaryPageResponse | null>(null);

  const tickerPromise =
    detected.includeTickerLookup && detected.tickerCandidate
      ? fetchTickerMatches({
          ticker: detected.tickerCandidate,
          exchange: detected.tickerExchange,
          asOf: effectiveAsOf,
          signal: options.signal,
        }).catch((err: unknown) => {
          recordFatalError(err, detected.kind !== 'ticker');
          return [] as ResolvedSecurity[];
        })
      : Promise.resolve<ResolvedSecurity[]>([]);

  const primaryIdentifierPromises = detected.identifierSchemes.map((scheme) =>
    fetchResolvedIdentifier({
      identifierType: scheme,
      identifierValue: detected.value,
      asOf: effectiveAsOf,
      signal: options.signal,
    }).catch((err: unknown) => {
      // Multi-scheme primary probes (e.g. ISIN + FIGI fallback) tolerate 404/409 gracefully.
      recordFatalError(err, detected.identifierSchemes.length > 1 && !detected.isExplicit);
      return null;
    }),
  );

  const secondaryIdentifierPromises = detected.secondaryIdentifierSchemes.map((scheme) =>
    fetchResolvedIdentifier({
      identifierType: scheme,
      identifierValue: detected.raw.toUpperCase(),
      asOf: effectiveAsOf,
      signal: options.signal,
    }).catch((err: unknown) => {
      recordFatalError(err, true);
      return null;
    }),
  );

  const [cikIssuer, summariesPage, tickerMatches, primaryIdentifiers, secondaryIdentifiers] =
    await Promise.all([
      cikPromise,
      issuerSummariesPromise,
      tickerPromise,
      Promise.all(primaryIdentifierPromises),
      Promise.all(secondaryIdentifierPromises),
    ]);

  // Merge & deduplicate issuers (preferring direct CIK match ordering, enriching with summary status/counts)
  const issuerMap = new Map<string, SearchIssuerResult>();

  if (cikIssuer) {
    issuerMap.set(cikIssuer.issuer_id, {
      issuer_id: cikIssuer.issuer_id,
      legal_name: cikIssuer.legal_name,
      cik: cikIssuer.cik,
      country: cikIssuer.country ?? null,
      status: null,
      instrument_count:
        cikIssuer.instruments.length > 0 ? cikIssuer.instruments.length : null,
      matchedVia: 'cik',
    });
  }

  for (const summary of summariesPage?.items ?? []) {
    const existing = issuerMap.get(summary.issuer_id);
    if (existing) {
      issuerMap.set(summary.issuer_id, {
        ...existing,
        legal_name: existing.legal_name ?? summary.legal_name ?? null,
        cik: existing.cik ?? summary.cik ?? null,
        country: existing.country ?? summary.country ?? null,
        status: summary.status,
        instrument_count: summary.instrument_count,
      });
    } else {
      issuerMap.set(summary.issuer_id, {
        issuer_id: summary.issuer_id,
        legal_name: summary.legal_name ?? null,
        cik: summary.cik ?? null,
        country: summary.country ?? null,
        status: summary.status,
        instrument_count: summary.instrument_count,
        matchedVia: 'summary',
      });
    }
  }

  // Deduplicate ticker matches by listing_id (or instrument_id fallback)
  const tickerSeen = new Set<string>();
  const dedupedTickers: ResolvedSecurity[] = [];
  for (const match of tickerMatches) {
    const key = `${match.listing_id ?? match.instrument_id}:${match.exchange ?? ''}:${match.ticker ?? ''}`;
    if (!tickerSeen.has(key)) {
      tickerSeen.add(key);
      dedupedTickers.push(match);
    }
  }

  // Deduplicate identifier matches
  const identifierSeen = new Set<string>();
  const dedupedIdentifiers: ResolvedSecurity[] = [];
  for (const match of [...primaryIdentifiers, ...secondaryIdentifiers]) {
    if (!match) {
      continue;
    }
    const key = `${match.matched_scheme}:${match.matched_value}:${match.listing_id ?? match.instrument_id}`;
    if (!identifierSeen.has(key)) {
      identifierSeen.add(key);
      dedupedIdentifiers.push(match);
    }
  }

  const issuers = Array.from(issuerMap.values());
  const hasAnyResults =
    issuers.length > 0 || dedupedTickers.length > 0 || dedupedIdentifiers.length > 0;

  return {
    query: detected,
    effectiveAsOf,
    issuers,
    tickers: dedupedTickers,
    identifiers: dedupedIdentifiers,
    error: hasAnyResults ? null : firstFatalError,
  };
}
