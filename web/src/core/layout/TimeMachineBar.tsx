import { ArrowUpRight, Calendar, Menu, Search } from 'lucide-react';
import {
  formatLatencyMs,
  summarizeHealth,
  type HealthSnapshot,
} from '@/core/api/health';
import { usePointInTime } from '@/core/context/PointInTimeContext';
import { todayIsoDate } from '@/core/utils/dates';

const TIMELINE_START_YEAR = 2000;
const TIMELINE_END_YEAR = 2027;
const TIMELINE_TICKS = [2000, 2004, 2008, 2012, 2016, 2020, 2024, 2027] as const;

/**
 * Deterministic decorative archival density bars evoking the historical listing depth frieze
 * in the Helvetica Archive reference (`helvetica_archive_fe02_reference.jpg`).
 */
const ARCHIVAL_FRIEZE_HEIGHTS: ReadonlyArray<number> = [
  12, 14, 15, 16, 18, 22, 19, 25, 28, 32, 24, 29, 35, 38, 34, 41, 46, 39, 44, 52, 49, 55, 61, 58,
  64, 67, 63, 70, 74, 68, 76, 82, 78, 85, 88, 80, 91, 95, 89, 96, 92, 87, 94, 98, 90, 84, 79, 86,
];

function computeTimelinePercent(isoDate: string): number {
  const year = Number(isoDate.slice(0, 4));
  const month = Number(isoDate.slice(5, 7)) || 1;
  const fractionalYear = year + (month - 1) / 12;
  const clamped = Math.min(TIMELINE_END_YEAR, Math.max(TIMELINE_START_YEAR, fractionalYear));
  return ((clamped - TIMELINE_START_YEAR) / (TIMELINE_END_YEAR - TIMELINE_START_YEAR)) * 100;
}

export interface TimeMachineBarProps {
  healthSnapshot: HealthSnapshot | undefined;
  healthLoading: boolean;
  healthError: Error | null;
  isHealthDrawerOpen: boolean;
  onToggleHealthDrawer: () => void;
  onOpenCommandPalette: () => void;
  onOpenMobileMenu: () => void;
}

export function TimeMachineBar({
  healthSnapshot,
  healthLoading,
  healthError,
  isHealthDrawerOpen,
  onToggleHealthDrawer,
  onOpenCommandPalette,
  onOpenMobileMenu,
}: TimeMachineBarProps) {
  const { asOfDate, setAsOfDate, isHistorical, curationEnabled, setCurationEnabled } =
    usePointInTime();

  const summary = summarizeHealth(healthSnapshot);
  const today = todayIsoDate();
  const markerPercent = asOfDate ? computeTimelinePercent(asOfDate) : null;

  let healthDotClass = 'bg-ochre';
  let healthLabel = 'Checking…';
  let healthTextClass = 'text-ink-secondary';

  if (healthError) {
    healthDotClass = 'bg-vermilion';
    healthLabel = 'Health unavailable';
    healthTextClass = 'text-vermilion';
  } else if (summary) {
    if (summary.isHealthy) {
      healthDotClass = 'bg-teal';
      healthLabel =
        summary.maxLatencyMs !== null
          ? `${summary.okCount}/${summary.totalCount} OK · ${formatLatencyMs(summary.maxLatencyMs)}`
          : `${summary.okCount}/${summary.totalCount} OK`;
      healthTextClass = 'text-ink-secondary';
    } else {
      healthDotClass = 'bg-vermilion';
      healthLabel = `${summary.okCount}/${summary.totalCount} Degraded`;
      healthTextClass = 'text-vermilion';
    }
  } else if (!healthLoading) {
    healthDotClass = 'bg-ink-muted';
    healthLabel = 'Status unknown';
  }

  return (
    <header
      data-pit-mode={isHistorical ? 'historical' : 'live'}
      className={`relative flex min-w-0 flex-col justify-center border-b border-rule-strong/30 transition-colors duration-200 ${
        isHistorical ? 'bg-pit-wash' : 'bg-vellum'
      }`}
    >
      {/* Subtle Cartographic Cobalt hairline along top edge when Curate mode is enabled */}
      {curationEnabled ? (
        <div
          aria-hidden="true"
          className="absolute inset-x-0 top-0 h-[2px] bg-cobalt"
        />
      ) : null}

      <div className="flex min-h-[84px] flex-wrap items-center justify-between gap-x-6 gap-y-3 px-4 py-2.5 sm:px-6">
        {/* Left: Mobile drawer button + Chronological Archival Frieze */}
        <div className="flex min-w-0 flex-1 items-center gap-4">
          <button
            type="button"
            onClick={onOpenMobileMenu}
            aria-label="Open navigation menu"
            className="flex h-8 w-8 shrink-0 items-center justify-center border border-rule-strong/40 bg-ivory text-ink-primary lg:hidden"
          >
            <Menu className="h-4 w-4" />
          </button>

          <div className="flex min-w-0 flex-1 flex-col gap-1.5">
            {/* Archival Timeline Scale */}
            <div className="hidden max-w-xl flex-col sm:flex" aria-hidden="true">
              <div className="relative flex h-6 items-end gap-[3px] border-b border-ink-primary/40 pb-px">
                {ARCHIVAL_FRIEZE_HEIGHTS.map((height, idx) => (
                  <span
                    key={idx}
                    style={{ height: `${Math.round(height * 0.22)}px` }}
                    className={`w-[2px] flex-1 transition-colors ${
                      isHistorical ? 'bg-ink-primary/35' : 'bg-ink-primary/20'
                    }`}
                  />
                ))}

                {markerPercent !== null ? (
                  <span
                    style={{ left: `${markerPercent}%` }}
                    className="absolute -bottom-[1px] top-0 w-[3px] -translate-x-1/2 bg-vermilion"
                  />
                ) : null}
              </div>

              <div className="mt-0.5 flex justify-between font-mono text-[9px] tabular-nums-strict text-ink-secondary">
                {TIMELINE_TICKS.map((year) => (
                  <span key={year}>{year}</span>
                ))}
              </div>
            </div>

            {/* PIT Mode Bookmark + Direct Date Input */}
            <div className="flex flex-wrap items-center gap-2.5">
              {isHistorical && asOfDate ? (
                <>
                  <span
                    data-testid="pit-mode-badge"
                    className="inline-flex items-center gap-1.5 rounded-[2px] bg-vermilion px-2.5 py-1 font-mono text-[11px] font-medium tracking-[0.06em] tabular-nums-strict text-ivory"
                  >
                    PIT ARCHIVE: {asOfDate}
                  </span>
                  <button
                    type="button"
                    onClick={() => setAsOfDate(null)}
                    className="inline-flex items-center gap-1 rounded-[3px] border border-ink-primary bg-ivory px-2.5 py-1 text-xs font-medium text-ink-primary transition-colors hover:bg-vellum focus:outline-none focus-visible:ring-1 focus-visible:ring-ink-primary"
                  >
                    <span>Return to Live</span>
                    <ArrowUpRight className="h-3.5 w-3.5" aria-hidden="true" />
                  </button>
                </>
              ) : (
                <span
                  data-testid="pit-mode-badge"
                  className="inline-flex items-center gap-1.5 font-mono text-[11px] font-medium uppercase tracking-[0.08em] text-ink-secondary"
                >
                  <span className="h-1.5 w-1.5 rounded-full bg-teal" aria-hidden="true" />
                  Live · Present
                </span>
              )}

              <label className="inline-flex items-center gap-1.5 rounded-[3px] border border-rule-strong/30 bg-ivory px-2 py-0.5 text-xs text-ink-secondary focus-within:border-ink-primary">
                <Calendar className="h-3.5 w-3.5 text-ink-muted" aria-hidden="true" />
                <span className="sr-only">As-of date</span>
                <input
                  type="date"
                  aria-label="As-of date"
                  value={asOfDate ?? ''}
                  max={today}
                  onChange={(event) => {
                    const next = event.target.value.trim();
                    setAsOfDate(next.length > 0 ? next : null);
                  }}
                  className="bg-transparent font-mono text-[11px] tabular-nums-strict text-ink-primary focus:outline-none"
                />
              </label>
            </div>
          </div>
        </div>

        {/* Right: Quick Jump, Research/Curate Mode Switch, and Unassuming Health Trigger */}
        <div className="flex flex-col items-end gap-1.5">
          <div className="flex items-center gap-2.5">
            {/* Cmd+K Quick Jump Trigger */}
            <button
              type="button"
              onClick={onOpenCommandPalette}
              aria-label="Open Quick Jump command palette"
              className="inline-flex items-center gap-2 rounded-[3px] border border-rule-strong/60 bg-ivory px-3 py-1.5 text-xs font-medium text-ink-primary transition-colors hover:bg-vellum focus:outline-none focus-visible:ring-1 focus-visible:ring-ink-primary"
            >
              <Search className="h-3.5 w-3.5 text-ink-secondary" aria-hidden="true" />
              <span className="hidden sm:inline">⌘K Quick Jump</span>
              <span className="sm:hidden">⌘K</span>
            </button>

            {/* Research / Curate Segmented Mode Switch */}
            <div
              role="group"
              aria-label="Workspace mode"
              className={`inline-flex rounded-[3px] border p-0.5 transition-colors ${
                curationEnabled
                  ? 'border-cobalt bg-vellum'
                  : 'border-rule-strong/60 bg-vellum'
              }`}
            >
              <button
                type="button"
                aria-pressed={!curationEnabled}
                onClick={() => setCurationEnabled(false)}
                className={`rounded-[2px] px-2.5 py-1 text-xs font-medium transition-colors focus:outline-none focus-visible:ring-1 focus-visible:ring-ink-primary ${
                  !curationEnabled
                    ? 'bg-ivory text-ink-primary'
                    : 'text-ink-secondary hover:text-ink-primary'
                }`}
              >
                Research
              </button>
              <button
                type="button"
                aria-pressed={curationEnabled}
                onClick={() => setCurationEnabled(true)}
                className={`rounded-[2px] px-2.5 py-1 text-xs font-medium transition-colors focus:outline-none focus-visible:ring-1 focus-visible:ring-cobalt ${
                  curationEnabled
                    ? 'bg-ivory text-cobalt'
                    : 'text-ink-secondary hover:text-ink-primary'
                }`}
              >
                Curate
              </button>
            </div>
          </div>

          {/* Small, unassuming health state trigger — intentionally without an explicit pill */}
          <button
            type="button"
            onClick={onToggleHealthDrawer}
            aria-label="System health diagnostics"
            aria-expanded={isHealthDrawerOpen}
            aria-controls="system-health-drawer"
            data-testid="health-status-trigger"
            className={`inline-flex items-center gap-1.5 border-0 bg-transparent p-0 font-mono text-[11px] tabular-nums-strict transition-colors hover:text-ink-primary hover:underline hover:underline-offset-2 focus:outline-none focus-visible:underline ${healthTextClass}`}
          >
            <span
              aria-hidden="true"
              className={`h-1.5 w-1.5 shrink-0 rounded-full ${healthDotClass}`}
            />
            <span>{healthLabel}</span>
          </button>
        </div>
      </div>
    </header>
  );
}
