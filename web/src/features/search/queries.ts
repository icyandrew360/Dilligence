import { useEffect, useMemo, useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { rootQueryKeys } from '@/core/context/QueryKeys';
import { executeGlobalSearch, type GlobalSearchResults } from './api';
import { detectQueryKind, type DetectedQuery } from './detectQueryKind';

export const SEARCH_DEBOUNCE_MS = 250;

export const searchKeys = {
  all: rootQueryKeys.search,
  global: (query: string, asOfDate: string | null) =>
    [...rootQueryKeys.search, 'global', { query, asOfDate }] as const,
} as const;

/**
 * Debounce a string value by `delayMs` (immediately clearing to `''` when emptied
 * so clearing the Command Palette resets instantly without waiting 250ms).
 */
export function useDebouncedValue(value: string, delayMs = SEARCH_DEBOUNCE_MS): string {
  const [debounced, setDebounced] = useState(value);

  useEffect(() => {
    if (value.trim().length === 0) {
      setDebounced('');
      return;
    }

    const timer = window.setTimeout(() => {
      setDebounced(value);
    }, delayMs);

    return () => {
      window.clearTimeout(timer);
    };
  }, [value, delayMs]);

  return debounced;
}

export interface UseGlobalSearchOptions {
  rawQuery: string;
  asOfDate: string | null;
  enabled: boolean;
  debounceMs?: number;
}

export interface UseGlobalSearchResult {
  debouncedQuery: string;
  detected: DetectedQuery;
  isDebouncing: boolean;
  isLoading: boolean;
  isFetching: boolean;
  data: GlobalSearchResults | undefined;
  error: Error | null;
}

export function useGlobalSearch({
  rawQuery,
  asOfDate,
  enabled,
  debounceMs = SEARCH_DEBOUNCE_MS,
}: UseGlobalSearchOptions): UseGlobalSearchResult {
  const trimmedRaw = rawQuery.trim();
  const debouncedQuery = useDebouncedValue(trimmedRaw, debounceMs);
  const detected = useMemo(() => detectQueryKind(debouncedQuery), [debouncedQuery]);
  const isDebouncing = trimmedRaw.length > 0 && trimmedRaw !== debouncedQuery;

  const queryEnabled = enabled && detected.kind !== 'empty';

  const query = useQuery<GlobalSearchResults, Error>({
    queryKey: searchKeys.global(debouncedQuery, asOfDate),
    queryFn: ({ signal }) =>
      executeGlobalSearch(detected, {
        asOfDate,
        signal,
      }),
    enabled: queryEnabled,
    staleTime: 30_000,
    retry: false,
  });

  return {
    debouncedQuery,
    detected,
    isDebouncing,
    isLoading: queryEnabled && query.isLoading,
    isFetching: queryEnabled && query.isFetching,
    data: query.data,
    error: query.error ?? query.data?.error ?? null,
  };
}
