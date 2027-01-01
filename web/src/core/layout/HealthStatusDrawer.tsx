import { useEffect } from 'react';
import { RefreshCw, X } from 'lucide-react';
import {
  formatLatencyMs,
  formatServiceDisplayName,
  summarizeHealth,
  type HealthSnapshot,
  type ServiceHealthStatus,
} from '@/core/api/health';
import { formatUtcTimestamp } from '@/core/utils/dates';

export interface ServiceProbeSample {
  ok: boolean;
  latencyMs: number;
  probedAt: string;
}

export type ServiceProbeHistoryMap = Readonly<Record<string, ReadonlyArray<ServiceProbeSample>>>;

export interface HealthStatusDrawerProps {
  open: boolean;
  onClose: () => void;
  snapshot: HealthSnapshot | undefined;
  isLoading: boolean;
  isFetching: boolean;
  error: Error | null;
  onRefresh: () => void;
  probeHistory: ServiceProbeHistoryMap;
}

const MATRIX_SLOTS = 24;

function ServiceLatencyPlot({
  samples,
  isOk,
}: {
  samples: ReadonlyArray<ServiceProbeSample>;
  isOk: boolean;
}) {
  const width = 320;
  const height = 44;
  const padX = 6;
  const padTop = 6;
  const baselineY = height - 8;

  const validLatencies = samples
    .map((sample) => sample.latencyMs)
    .filter((value) => Number.isFinite(value) && value >= 0);

  const maxLatency = Math.max(10, ...validLatencies) * 1.15;

  let pathD = '';
  let areaD = '';
  const points: Array<{ x: number; y: number; ok: boolean }> = [];

  if (samples.length === 1) {
    const sample = samples[0]!;
    const y =
      baselineY -
      (Math.min(maxLatency, Math.max(0, sample.latencyMs)) / maxLatency) * (baselineY - padTop);
    points.push({ x: width / 2, y, ok: sample.ok });
  } else if (samples.length > 1) {
    const stepX = (width - padX * 2) / (samples.length - 1);
    samples.forEach((sample, idx) => {
      const x = padX + idx * stepX;
      const y =
        baselineY -
        (Math.min(maxLatency, Math.max(0, sample.latencyMs)) / maxLatency) *
          (baselineY - padTop);
      points.push({ x, y, ok: sample.ok });
    });

    pathD = points
      .map((pt, idx) => `${idx === 0 ? 'M' : 'L'} ${pt.x.toFixed(1)} ${pt.y.toFixed(1)}`)
      .join(' ');
    const first = points[0]!;
    const last = points[points.length - 1]!;
    areaD = `${pathD} L ${last.x.toFixed(1)} ${baselineY} L ${first.x.toFixed(1)} ${baselineY} Z`;
  }

  const strokeColor = isOk ? '#1D4ED8' : '#D9381E';
  const fillColor = isOk ? 'rgba(29, 78, 216, 0.12)' : 'rgba(217, 56, 30, 0.12)';

  return (
    <div className="mt-3">
      <svg
        viewBox={`0 0 ${width} ${height}`}
        className="h-11 w-full overflow-visible"
        role="img"
        aria-label="Recorded probe latency trace"
      >
        {/* Hairline baseline with architectural tick graduations */}
        <line
          x1={0}
          y1={baselineY}
          x2={width}
          y2={baselineY}
          stroke="#D8D2C5"
          strokeWidth={1}
        />
        {Array.from({ length: 17 }).map((_, idx) => {
          const x = (idx / 16) * width;
          const tickHeight = idx % 4 === 0 ? 5 : 3;
          return (
            <line
              key={idx}
              x1={x}
              y1={baselineY}
              x2={x}
              y2={baselineY + tickHeight}
              stroke="#8C857B"
              strokeWidth={0.75}
            />
          );
        })}

        {areaD ? <path d={areaD} fill={fillColor} /> : null}
        {pathD ? (
          <path d={pathD} fill="none" stroke={strokeColor} strokeWidth={1.25} />
        ) : null}

        {points.map((pt, idx) => (
          <circle
            key={idx}
            cx={pt.x}
            cy={pt.y}
            r={points.length === 1 ? 3 : 2}
            fill={pt.ok ? '#1D4ED8' : '#D9381E'}
          />
        ))}
      </svg>

      {/* Recorded Probe Uptime Matrix (shows actual session probes; empty slots are unprobed) */}
      <div
        className="mt-2 flex flex-wrap gap-1.5"
        aria-label={`Probe history: ${samples.length} sample${samples.length === 1 ? '' : 's'} recorded`}
      >
        {Array.from({ length: MATRIX_SLOTS }).map((_, slotIdx) => {
          const sample = samples[slotIdx];
          if (!sample) {
            return (
              <span
                key={slotIdx}
                className="h-2 w-2 rounded-full border border-rule-hairline bg-transparent"
                title="Unprobed slot"
              />
            );
          }
          return (
            <span
              key={slotIdx}
              className={`h-2 w-2 rounded-full ${sample.ok ? 'bg-teal' : 'bg-vermilion'}`}
              title={`${sample.ok ? 'OK' : 'Degraded'} · ${formatLatencyMs(sample.latencyMs)} (${formatUtcTimestamp(sample.probedAt)})`}
            />
          );
        })}
      </div>
    </div>
  );
}

function ServiceHealthCard({
  serviceKey,
  service,
  samples,
}: {
  serviceKey: string;
  service: ServiceHealthStatus;
  samples: ReadonlyArray<ServiceProbeSample>;
}) {
  const displayName = formatServiceDisplayName(serviceKey);

  return (
    <section
      data-testid={`health-service-${serviceKey}`}
      className="border-b border-rule-hairline py-5 last:border-b-0"
    >
      <div className="flex items-center justify-between gap-3">
        <h3 className="font-sans text-sm font-semibold text-ink-primary">{displayName}</h3>
        <span
          className={`inline-flex rounded-[2px] px-2 py-0.5 font-mono text-[10px] font-semibold uppercase tracking-[0.12em] text-ivory ${
            service.ok ? 'bg-teal' : 'bg-vermilion'
          }`}
        >
          {service.ok ? 'OPERATIONAL' : 'DEGRADED'}
        </span>
      </div>

      <div className="mt-2 flex items-baseline gap-2">
        <span className="font-serif text-[2.25rem] leading-none tabular-nums-strict text-ink-primary">
          {formatLatencyMs(service.latency_ms)}
        </span>
        <span className="font-mono text-[11px] uppercase tracking-[0.08em] text-ink-muted">
          {service.ok ? 'ok' : 'failed'}
        </span>
      </div>

      <ServiceLatencyPlot samples={samples} isOk={service.ok} />

      {service.error ? (
        <div
          role="alert"
          className="mt-3 border border-rule-hairline border-l-2 border-l-vermilion bg-vellum px-3 py-2 font-mono text-xs leading-relaxed text-ink-primary break-words"
        >
          <span className="mb-0.5 block text-[10px] font-semibold uppercase tracking-[0.1em] text-vermilion">
            Error Detail
          </span>
          {service.error}
        </div>
      ) : null}
    </section>
  );
}

export function HealthStatusDrawer({
  open,
  onClose,
  snapshot,
  isLoading,
  isFetching,
  error,
  onRefresh,
  probeHistory,
}: HealthStatusDrawerProps) {
  useEffect(() => {
    if (!open) {
      return;
    }

    function handleKeyDown(event: KeyboardEvent) {
      if (event.key === 'Escape') {
        onClose();
      }
    }

    window.addEventListener('keydown', handleKeyDown);
    return () => window.removeEventListener('keydown', handleKeyDown);
  }, [open, onClose]);

  if (!open) {
    return null;
  }

  const summary = summarizeHealth(snapshot);
  const serviceEntries = snapshot ? Object.entries(snapshot.report.services) : [];
  const httpStatusLabel = snapshot
    ? snapshot.httpStatus === 200
      ? '200 OK'
      : `${snapshot.httpStatus} SERVICE UNAVAILABLE`
    : error
      ? 'UNREACHABLE'
      : 'PROBING';

  return (
    <div className="fixed inset-0 z-50 flex justify-end">
      {/* Subtle archival veil backdrop */}
      <div
        aria-hidden="true"
        onClick={onClose}
        className="fixed inset-0 bg-ink-primary/15"
      />

      {/* Slide-over Ivory Diagnostic Health Sheet */}
      <div
        id="system-health-drawer"
        role="dialog"
        aria-modal="true"
        aria-labelledby="system-health-drawer-title"
        className="relative z-10 flex h-full w-full max-w-[400px] flex-col border-l border-rule-strong bg-ivory text-ink-primary"
      >
        {/* Header */}
        <div className="border-b border-rule-hairline px-6 py-5">
          <div className="flex items-start justify-between gap-4">
            <div>
              <p className="font-sans text-[10px] font-medium uppercase tracking-[0.14em] text-ink-secondary">
                Diagnostic Health Sheet
              </p>
              <h2
                id="system-health-drawer-title"
                className="mt-1 font-serif text-[2rem] leading-tight tracking-[-0.01em] text-ink-primary"
              >
                System Health
              </h2>
              <p
                className={`mt-1 font-mono text-xs tabular-nums-strict ${
                  snapshot && !summary?.isHealthy
                    ? 'text-vermilion'
                    : error
                      ? 'text-vermilion'
                      : 'text-ink-secondary'
                }`}
              >
                GET /health · {httpStatusLabel}
              </p>
              {snapshot?.requestId ? (
                <p className="mt-0.5 font-mono text-[10px] text-ink-muted">
                  X-Request-ID: {snapshot.requestId}
                </p>
              ) : null}
            </div>

            <div className="flex items-center gap-1.5">
              <button
                type="button"
                onClick={onRefresh}
                disabled={isFetching}
                aria-label="Re-probe system health"
                className="inline-flex h-8 w-8 items-center justify-center rounded-[3px] border border-rule-hairline bg-vellum text-ink-secondary transition-colors hover:border-ink-primary hover:text-ink-primary disabled:opacity-50"
              >
                <RefreshCw className={`h-3.5 w-3.5 ${isFetching ? 'animate-spin' : ''}`} />
              </button>
              <button
                type="button"
                onClick={onClose}
                aria-label="Close system health drawer"
                className="inline-flex h-8 w-8 items-center justify-center rounded-[3px] border border-rule-hairline bg-vellum text-ink-secondary transition-colors hover:border-ink-primary hover:text-ink-primary"
              >
                <X className="h-4 w-4" />
              </button>
            </div>
          </div>
        </div>

        {/* Body */}
        <div className="flex-1 overflow-y-auto px-6 py-2">
          {error ? (
            <div
              role="alert"
              className="my-4 border border-rule-hairline border-l-2 border-l-vermilion bg-vellum p-4"
            >
              <p className="font-mono text-[11px] font-semibold uppercase tracking-[0.1em] text-vermilion">
                Endpoint Unreachable
              </p>
              <p className="mt-1.5 text-sm text-ink-primary">{error.message}</p>
              <button
                type="button"
                onClick={onRefresh}
                className="mt-3 rounded-[3px] border border-ink-primary bg-ivory px-3 py-1.5 text-xs font-medium text-ink-primary hover:bg-vellum"
              >
                Retry probe
              </button>
            </div>
          ) : isLoading && !snapshot ? (
            <div className="space-y-4 py-6">
              <p className="font-mono text-xs text-ink-secondary">Probing backing stores…</p>
              <div className="h-24 animate-pulse border border-rule-hairline bg-vellum" />
              <div className="h-24 animate-pulse border border-rule-hairline bg-vellum" />
            </div>
          ) : serviceEntries.length === 0 ? (
            <div className="py-8 text-sm text-ink-secondary">
              No backing services reported by <code className="font-mono">GET /health</code>.
            </div>
          ) : (
            serviceEntries.map(([serviceKey, serviceStatus]) => (
              <ServiceHealthCard
                key={serviceKey}
                serviceKey={serviceKey}
                service={serviceStatus}
                samples={probeHistory[serviceKey] ?? []}
              />
            ))
          )}
        </div>

        {/* Footer */}
        <div className="border-t border-rule-hairline px-6 py-4">
          <div className="flex items-center justify-between gap-2 rounded-[3px] border border-rule-hairline bg-vellum px-3 py-2 font-mono text-[11px] tabular-nums-strict text-ink-secondary">
            <span className={summary && summary.failedCount > 0 ? 'text-vermilion' : ''}>
              {summary
                ? `${summary.failedCount} active ${summary.failedCount === 1 ? 'error' : 'errors'}`
                : error
                  ? 'Connection error'
                  : 'Awaiting probe'}
            </span>
            <span>
              {snapshot ? `Last probe ${formatUtcTimestamp(snapshot.probedAt)}` : '—'}
            </span>
          </div>
        </div>
      </div>
    </div>
  );
}
