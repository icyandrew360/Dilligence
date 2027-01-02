import { apiClient } from '@/core/api/client';
import type { components } from '@/core/api/generated/schema';
import { isApiProblemError } from '@/core/api/problem';
import { normalizeUpperCode } from '@/core/utils/formatters';

export type Issuer = components['schemas']['Issuer'];
export type IssuerStatus = components['schemas']['IssuerStatus'];
export type IssuerHistory = components['schemas']['IssuerHistory'];
export type IssuerSummaryResponse = components['schemas']['IssuerSummaryResponse'];
export type IssuerSummaryPageResponse = components['schemas']['IssuerSummaryPageResponse'];

export const ISSUER_STATUSES: ReadonlyArray<IssuerStatus> = [
  'active',
  'merged',
  'bankrupt',
  'inactive',
];

export const DEFAULT_ISSUERS_PAGE_SIZE = 25;

export interface IssuerSummariesFilters {
  status?: IssuerStatus | null;
  country?: string | null;
  q?: string | null;
  asOf?: string | null;
  limit?: number;
  offset?: number;
}

export function isIssuerStatus(value: string | null | undefined): value is IssuerStatus {
  if (!value) {
    return false;
  }
  return (ISSUER_STATUSES as ReadonlyArray<string>).includes(value);
}

/**
 * Fetch a paginated directory page of issuer summaries (`GET /api/v1/issuers/summaries`),
 * returning inline active/PIT legal_name, cik, country, history bounds, instrument_count, and total.
 */
export async function fetchIssuerSummaries(
  filters: IssuerSummariesFilters = {},
  options?: { signal?: AbortSignal },
): Promise<IssuerSummaryPageResponse> {
  const normalizedCountry = normalizeUpperCode(filters.country);
  const trimmedSearch = filters.q?.trim() ?? '';

  return apiClient.get<IssuerSummaryPageResponse>('/api/v1/issuers/summaries', {
    query: {
      status: filters.status ?? undefined,
      country: normalizedCountry.length > 0 ? normalizedCountry : undefined,
      q: trimmedSearch.length > 0 ? trimmedSearch : undefined,
      as_of: filters.asOf ?? undefined,
      limit: filters.limit ?? DEFAULT_ISSUERS_PAGE_SIZE,
      offset: filters.offset ?? 0,
    },
    signal: options?.signal,
  });
}

/**
 * Fetch canonical issuer metadata (`GET /api/v1/issuers/{issuer_id}`).
 */
export async function fetchIssuer(
  issuerId: string,
  options?: { signal?: AbortSignal },
): Promise<Issuer> {
  return apiClient.get<Issuer>(`/api/v1/issuers/${encodeURIComponent(issuerId)}`, {
    signal: options?.signal,
  });
}

/**
 * Fetch SCD2 legal name / CIK / country history intervals for an issuer
 * (`GET /api/v1/issuers/{issuer_id}/history`), optionally filtered to an `as_of` date.
 */
export async function fetchIssuerHistory(
  issuerId: string,
  params?: { asOf?: string | null },
  options?: { signal?: AbortSignal },
): Promise<IssuerHistory[]> {
  return apiClient.get<IssuerHistory[]>(
    `/api/v1/issuers/${encodeURIComponent(issuerId)}/history`,
    {
      query: {
        as_of: params?.asOf ?? undefined,
      },
      signal: options?.signal,
    },
  );
}

/**
 * Fetch the currently active (open-ended) issuer history interval
 * (`GET /api/v1/issuers/{issuer_id}/history/active`).
 * Returns `null` when the issuer has no active history record (HTTP 404).
 */
export async function fetchActiveIssuerHistory(
  issuerId: string,
  options?: { signal?: AbortSignal },
): Promise<IssuerHistory | null> {
  try {
    return await apiClient.get<IssuerHistory>(
      `/api/v1/issuers/${encodeURIComponent(issuerId)}/history/active`,
      {
        signal: options?.signal,
      },
    );
  } catch (error: unknown) {
    if (isApiProblemError(error) && error.isNotFound) {
      return null;
    }
    throw error;
  }
}
