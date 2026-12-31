import { QueryClient } from '@tanstack/react-query';
import { isApiProblemError } from './problem';

export const MAX_TRANSIENT_QUERY_RETRIES = 2;
export const TRANSIENT_RETRY_STATUSES = new Set([503, 504]);

/**
 * Shared TanStack Query retry policy:
 * - Never auto-retry 4xx client/validation/conflict errors.
 * - Retry only transient 503 (Service Unavailable) and 504 (Gateway Timeout) errors.
 */
export function shouldRetryQuery(failureCount: number, error: unknown): boolean {
  if (failureCount >= MAX_TRANSIENT_QUERY_RETRIES) {
    return false;
  }

  if (isApiProblemError(error)) {
    return TRANSIENT_RETRY_STATUSES.has(error.status);
  }

  return false;
}

export function createQueryClient(): QueryClient {
  return new QueryClient({
    defaultOptions: {
      queries: {
        staleTime: 30_000,
        gcTime: 5 * 60_000,
        refetchOnWindowFocus: false,
        retry: shouldRetryQuery,
        retryDelay: (attemptIndex) => Math.min(1_000 * 2 ** attemptIndex, 10_000),
      },
      mutations: {
        retry: false,
      },
    },
  });
}

export const queryClient = createQueryClient();
