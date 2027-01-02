import { keepPreviousData, useQuery } from '@tanstack/react-query';
import { rootQueryKeys } from '@/core/context/QueryKeys';
import {
  fetchActiveIssuerHistory,
  fetchIssuer,
  fetchIssuerHistory,
  fetchIssuerSummaries,
  type Issuer,
  type IssuerHistory,
  type IssuerSummariesFilters,
  type IssuerSummaryPageResponse,
} from './api';

export const issuerKeys = {
  all: rootQueryKeys.issuers,
  summariesRoot: () => [...rootQueryKeys.issuers, 'summaries'] as const,
  summaries: (filters: IssuerSummariesFilters = {}) =>
    [...rootQueryKeys.issuers, 'summaries', filters] as const,
  detail: (issuerId: string) => [...rootQueryKeys.issuers, 'detail', issuerId] as const,
  history: (issuerId: string, asOf?: string | null) =>
    asOf === undefined
      ? ([...rootQueryKeys.issuers, 'history', issuerId] as const)
      : ([...rootQueryKeys.issuers, 'history', issuerId, { asOf }] as const),
  activeHistory: (issuerId: string) =>
    [...rootQueryKeys.issuers, 'active-history', issuerId] as const,
} as const;

export function useIssuerSummaries(
  filters: IssuerSummariesFilters,
  options?: { enabled?: boolean },
) {
  return useQuery<IssuerSummaryPageResponse, Error>({
    queryKey: issuerKeys.summaries(filters),
    queryFn: ({ signal }) => fetchIssuerSummaries(filters, { signal }),
    placeholderData: keepPreviousData,
    enabled: options?.enabled ?? true,
  });
}

export function useIssuer(issuerId: string | undefined, options?: { enabled?: boolean }) {
  const id = issuerId ?? '';
  return useQuery<Issuer, Error>({
    queryKey: issuerKeys.detail(id),
    queryFn: ({ signal }) => fetchIssuer(id, { signal }),
    enabled: Boolean(issuerId) && (options?.enabled ?? true),
  });
}

export function useIssuerHistory(
  issuerId: string | undefined,
  asOf: string | null = null,
  options?: { enabled?: boolean },
) {
  const id = issuerId ?? '';
  return useQuery<IssuerHistory[], Error>({
    queryKey: issuerKeys.history(id, asOf),
    queryFn: ({ signal }) => fetchIssuerHistory(id, { asOf }, { signal }),
    enabled: Boolean(issuerId) && (options?.enabled ?? true),
  });
}

export function useActiveIssuerHistory(
  issuerId: string | undefined,
  options?: { enabled?: boolean },
) {
  const id = issuerId ?? '';
  return useQuery<IssuerHistory | null, Error>({
    queryKey: issuerKeys.activeHistory(id),
    queryFn: ({ signal }) => fetchActiveIssuerHistory(id, { signal }),
    enabled: Boolean(issuerId) && (options?.enabled ?? true),
  });
}
