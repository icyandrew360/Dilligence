import { useQuery, type UseQueryResult } from '@tanstack/react-query';
import { apiClient } from './client';
import type { components } from './generated/schema';
import { rootQueryKeys } from '@/core/context/QueryKeys';

export type HealthResponse = components['schemas']['HealthResponse'];
export type ServiceHealthStatus = components['schemas']['ServiceHealthStatus'];

export interface HealthSnapshot {
  report: HealthResponse;
  httpStatus: number;
  requestId: string | null;
  probedAt: string;
}

export interface HealthSummary {
  totalCount: number;
  okCount: number;
  failedCount: number;
  isHealthy: boolean;
  maxLatencyMs: number | null;
}

export const HEALTH_POLL_INTERVAL_MS = 30_000;

const SERVICE_DISPLAY_NAMES: Readonly<Record<string, string>> = {
  postgres: 'PostgreSQL (dilligence)',
  clickhouse: 'ClickHouse (dilligence_ts)',
};

export function formatServiceDisplayName(serviceKey: string): string {
  const mapped = SERVICE_DISPLAY_NAMES[serviceKey.toLowerCase()];
  if (mapped) {
    return mapped;
  }
  return serviceKey
    .split(/[_\-\s]+/)
    .filter(Boolean)
    .map((part) => part.charAt(0).toUpperCase() + part.slice(1))
    .join(' ');
}

export function formatLatencyMs(latencyMs: number | null | undefined): string {
  if (latencyMs === null || latencyMs === undefined || !Number.isFinite(latencyMs)) {
    return '—';
  }
  return `${latencyMs.toFixed(1)} ms`;
}

export function summarizeHealth(snapshot: HealthSnapshot | undefined): HealthSummary | null {
  if (!snapshot) {
    return null;
  }

  const services = Object.values(snapshot.report.services ?? {});
  const totalCount = services.length;
  const okCount = services.filter((svc) => svc.ok).length;
  const failedCount = totalCount - okCount;
  const isHealthy =
    snapshot.httpStatus === 200 && snapshot.report.status === 'ok' && failedCount === 0;

  let maxLatencyMs: number | null = null;
  for (const svc of services) {
    if (Number.isFinite(svc.latency_ms)) {
      maxLatencyMs = maxLatencyMs === null ? svc.latency_ms : Math.max(maxLatencyMs, svc.latency_ms);
    }
  }

  return {
    totalCount,
    okCount,
    failedCount,
    isHealthy,
    maxLatencyMs,
  };
}

function isHealthResponse(value: unknown): value is HealthResponse {
  if (typeof value !== 'object' || value === null || Array.isArray(value)) {
    return false;
  }
  const record = value as Record<string, unknown>;
  return (
    typeof record['status'] === 'string' &&
    typeof record['services'] === 'object' &&
    record['services'] !== null &&
    !Array.isArray(record['services'])
  );
}

/**
 * Fetch `GET /health` while explicitly accepting HTTP 503 responses, because
 * FastAPI returns a valid `HealthResponse` JSON body when a backing store is degraded.
 */
export async function fetchHealthStatus(signal?: AbortSignal): Promise<HealthSnapshot> {
  const { data, meta } = await apiClient.getWithMeta<unknown>('/health', {
    acceptStatuses: [503],
    signal,
  });

  if (!isHealthResponse(data)) {
    throw new Error(`Malformed health payload (HTTP ${meta.status})`);
  }

  return {
    report: data,
    httpStatus: meta.status,
    requestId: meta.requestId,
    probedAt: new Date().toISOString(),
  };
}

export interface UseHealthStatusQueryOptions {
  /** Override poll interval in milliseconds (defaults to 30s; `false` disables polling). */
  refetchIntervalMs?: number | false;
}

/**
 * Softly polls `GET /health` every 30s while the browser tab is visible.
 * Automatically pauses in background tabs (`refetchIntervalInBackground: false`).
 */
export function useHealthStatusQuery(
  options: UseHealthStatusQueryOptions = {},
): UseQueryResult<HealthSnapshot, Error> {
  const interval =
    options.refetchIntervalMs === undefined
      ? HEALTH_POLL_INTERVAL_MS
      : options.refetchIntervalMs;

  return useQuery<HealthSnapshot, Error>({
    queryKey: rootQueryKeys.health,
    queryFn: ({ signal }) => fetchHealthStatus(signal),
    refetchInterval: interval,
    refetchIntervalInBackground: false,
    staleTime: 10_000,
    retry: false,
  });
}
