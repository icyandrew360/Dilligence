import { useMemo } from 'react';
import {
  formatHalfOpenInterval,
  formatHalfOpenNotation,
  isDateInHalfOpenInterval,
  todayIsoDate,
} from '@/core/utils/dates';
import { cn } from '../ui/cn';

export type TemporalIntervalTone = 'ink' | 'teal' | 'cobalt' | 'ochre' | 'vermilion';

export interface TemporalIntervalItem {
  id: string;
  label: string;
  sublabel?: string;
  validFrom: string;
  validTo: string | null;
  tone?: TemporalIntervalTone;
}

export interface TemporalIntervalBarProps {
  intervals: ReadonlyArray<TemporalIntervalItem>;
  /** Active Point-in-Time cursor date (`YYYY-MM-DD`) drawn as a vermilion vertical rule. */
  asOfDate?: string | null;
  /** Reference end date used when open-ended (`validTo === null`) intervals exist. Defaults to today. */
  referenceEndDate?: string;
  /** Currently selected interval id. */
  selectedId?: string | null;
  /** Optional click handler when an analyst selects an interval segment. */
  onSelectInterval?: (interval: TemporalIntervalItem) => void;
  /** Accessible caption describing the timeline. */
  label?: string;
  className?: string;
}

interface PositionedSegment {
  item: TemporalIntervalItem;
  lane: number;
  leftPct: number;
  widthPct: number;
  isOpenEnded: boolean;
  isActiveAtAsOf: boolean;
}

interface GapSegment {
  id: string;
  from: string;
  to: string;
  leftPct: number;
  widthPct: number;
}

const MS_PER_DAY = 86_400_000;

function parseIsoDateMs(isoDate: string): number {
  const [yearStr, monthStr, dayStr] = isoDate.split('-');
  return Date.UTC(Number(yearStr), Number(monthStr) - 1, Number(dayStr));
}

function formatMsToIsoDate(ms: number): string {
  return new Date(ms).toISOString().slice(0, 10);
}

const SEGMENT_TONE_CLASSES: Record<TemporalIntervalTone, string> = {
  ink: 'border-ink-primary/80 bg-ivory text-ink-primary hover:bg-pit-wash/60',
  teal: 'border-teal bg-teal/12 text-ink-primary hover:bg-teal/20',
  cobalt: 'border-cobalt bg-cobalt/12 text-ink-primary hover:bg-cobalt/20',
  ochre: 'border-ochre bg-pit-wash text-ink-primary hover:bg-ochre/20',
  vermilion: 'border-vermilion bg-vermilion/12 text-ink-primary hover:bg-vermilion/20',
};

/**
 * Horizontal cartographic SCD2 timeline track visualizing contiguous, gapped, or
 * overlapping half-open `[valid_from, valid_to)` intervals with a vermilion `as_of` cursor.
 */
export function TemporalIntervalBar({
  intervals,
  asOfDate = null,
  referenceEndDate,
  selectedId = null,
  onSelectInterval,
  label = 'Temporal validity timeline',
  className,
}: TemporalIntervalBarProps) {
  const effectiveReferenceEnd = referenceEndDate ?? todayIsoDate();

  const layout = useMemo(() => {
    if (intervals.length === 0) {
      return null;
    }

    const sorted = [...intervals].sort((a, b) => {
      if (a.validFrom !== b.validFrom) {
        return a.validFrom < b.validFrom ? -1 : 1;
      }
      const aEnd = a.validTo ?? '9999-12-31';
      const bEnd = b.validTo ?? '9999-12-31';
      return aEnd < bEnd ? -1 : aEnd > bEnd ? 1 : 0;
    });

    const startPoints: number[] = sorted.map((item) => parseIsoDateMs(item.validFrom));
    const endPoints: number[] = sorted.map((item) =>
      item.validTo ? parseIsoDateMs(item.validTo) : parseIsoDateMs(effectiveReferenceEnd),
    );

    if (asOfDate) {
      const asOfMs = parseIsoDateMs(asOfDate);
      startPoints.push(asOfMs);
      endPoints.push(asOfMs);
    }

    const rawMin = Math.min(...startPoints);
    let rawMax = Math.max(...endPoints);
    if (rawMax <= rawMin) {
      rawMax = rawMin + 30 * MS_PER_DAY;
    }

    const span = rawMax - rawMin;
    const toPct = (ms: number): number =>
      Math.max(0, Math.min(100, ((ms - rawMin) / span) * 100));

    // Lane packing for overlapping intervals; contiguous non-overlapping records stay on lane 0.
    const laneEndMs: number[] = [];
    const segments: PositionedSegment[] = sorted.map((item) => {
      const startMs = parseIsoDateMs(item.validFrom);
      const isOpenEnded = item.validTo === null;
      const endMs = item.validTo ? parseIsoDateMs(item.validTo) : rawMax;

      let assignedLane = laneEndMs.findIndex((laneEnd) => laneEnd <= startMs);
      if (assignedLane === -1) {
        assignedLane = laneEndMs.length;
        laneEndMs.push(endMs);
      } else {
        laneEndMs[assignedLane] = endMs;
      }

      const leftPct = toPct(startMs);
      const rightPct = toPct(Math.max(startMs + MS_PER_DAY, endMs));
      const widthPct = Math.max(2.5, rightPct - leftPct);

      return {
        item,
        lane: assignedLane,
        leftPct,
        widthPct: Math.min(widthPct, 100 - leftPct),
        isOpenEnded,
        isActiveAtAsOf: asOfDate
          ? isDateInHalfOpenInterval(asOfDate, item.validFrom, item.validTo)
          : false,
      };
    });

    // Detect gaps across the union of covered intervals.
    const gaps: GapSegment[] = [];
    let highWaterDate: string | null = null;
    for (const item of sorted) {
      if (highWaterDate !== null && item.validFrom > highWaterDate) {
        const gapStartMs = parseIsoDateMs(highWaterDate);
        const gapEndMs = parseIsoDateMs(item.validFrom);
        const leftPct = toPct(gapStartMs);
        const widthPct = Math.max(0.75, toPct(gapEndMs) - leftPct);
        gaps.push({
          id: `gap-${highWaterDate}-${item.validFrom}`,
          from: highWaterDate,
          to: item.validFrom,
          leftPct,
          widthPct,
        });
      }

      if (item.validTo === null) {
        highWaterDate = null;
        break;
      }
      if (highWaterDate === null || item.validTo > highWaterDate) {
        highWaterDate = item.validTo;
      }
    }

    const tickCount = 5;
    const ticks = Array.from({ length: tickCount }, (_, index) => {
      const ratio = index / (tickCount - 1);
      const ms = rawMin + span * ratio;
      return {
        pct: ratio * 100,
        label: formatMsToIsoDate(ms),
      };
    });

    const asOfPct = asOfDate ? toPct(parseIsoDateMs(asOfDate)) : null;

    return {
      segments,
      gaps,
      ticks,
      laneCount: Math.max(1, laneEndMs.length),
      asOfPct,
    };
  }, [intervals, asOfDate, effectiveReferenceEnd]);

  if (!layout) {
    return (
      <div
        role="region"
        aria-label={label}
        className={cn(
          'rounded-[2px] border border-rule-hairline bg-ivory px-4 py-3 font-mono text-xs text-ink-muted',
          className,
        )}
      >
        No temporal intervals recorded.
      </div>
    );
  }

  const laneHeightPx = 36;
  const trackHeightPx = layout.laneCount * laneHeightPx + (layout.laneCount - 1) * 6;

  return (
    <div
      role="region"
      aria-label={label}
      className={cn(
        'rounded-[2px] border border-rule-hairline bg-ivory px-4 py-3.5',
        className,
      )}
    >
      <div className="mb-2.5 flex flex-wrap items-center justify-between gap-2">
        <span className="font-sans text-[10px] font-semibold uppercase tracking-[0.12em] text-ink-secondary">
          {label}
        </span>
        <div className="flex flex-wrap items-center gap-3 font-mono text-[10px] text-ink-muted">
          <span>
            {layout.segments.length} {layout.segments.length === 1 ? 'version' : 'versions'}
          </span>
          {layout.gaps.length > 0 ? (
            <span className="text-ochre" data-testid="temporal-gap-count">
              {layout.gaps.length} {layout.gaps.length === 1 ? 'gap' : 'gaps'}
            </span>
          ) : (
            <span className="text-teal">contiguous</span>
          )}
          {asOfDate ? (
            <span className="font-semibold text-vermilion">as_of: {asOfDate}</span>
          ) : null}
        </div>
      </div>

      {/* Main horizontal track */}
      <div className="relative" style={{ height: `${trackHeightPx}px` }}>
        {/* Background hairline grid */}
        <div
          aria-hidden="true"
          className="pointer-events-none absolute inset-0 border-b border-rule-hairline bg-vellum/45"
        />

        {/* Gap indicators */}
        {layout.gaps.map((gap) => (
          <div
            key={gap.id}
            data-testid="temporal-interval-gap"
            title={`Gap: ${formatHalfOpenInterval(gap.from, gap.to)}`}
            style={{ left: `${gap.leftPct}%`, width: `${gap.widthPct}%` }}
            className="absolute inset-y-1 border border-dashed border-ochre/70 bg-pit-wash/40"
          />
        ))}

        {/* Interval segments */}
        {layout.segments.map((segment) => {
          const { item, lane, leftPct, widthPct, isOpenEnded, isActiveAtAsOf } = segment;
          const isSelected = selectedId === item.id;
          const tone: TemporalIntervalTone =
            item.tone ?? (isActiveAtAsOf ? 'ochre' : isOpenEnded ? 'teal' : 'ink');
          const rangeText = formatHalfOpenInterval(item.validFrom, item.validTo);
          const notation = formatHalfOpenNotation(item.validFrom, item.validTo);
          const tooltip = `${item.label}${item.sublabel ? ` (${item.sublabel})` : ''} · ${notation}`;
          const topPx = lane * (laneHeightPx + 6);

          const segmentClasses = cn(
            'absolute flex h-[34px] items-center justify-between gap-1.5 overflow-hidden rounded-[2px] border px-2 text-left transition-colors',
            SEGMENT_TONE_CLASSES[tone],
            isActiveAtAsOf && 'ring-1 ring-vermilion border-vermilion',
            isSelected && 'ring-2 ring-cobalt border-cobalt',
            onSelectInterval && 'cursor-pointer focus-visible:outline-2 focus-visible:outline-ink-primary',
          );

          const content = (
            <>
              <span className="min-w-0 truncate font-sans text-xs font-medium text-ink-primary">
                {item.label}
              </span>
              <span className="hidden shrink-0 font-mono text-[10px] tabular-nums-strict text-ink-secondary sm:inline">
                {item.validFrom}
                {isOpenEnded ? ' →' : ''}
              </span>
            </>
          );

          if (onSelectInterval) {
            return (
              <button
                key={item.id}
                type="button"
                data-testid={`temporal-segment-${item.id}`}
                data-active-at-as-of={isActiveAtAsOf ? 'true' : 'false'}
                title={tooltip}
                aria-label={`${item.label}, ${rangeText}`}
                aria-pressed={isSelected}
                onClick={() => onSelectInterval(item)}
                style={{
                  left: `${leftPct}%`,
                  width: `${widthPct}%`,
                  top: `${topPx}px`,
                }}
                className={segmentClasses}
              >
                {content}
              </button>
            );
          }

          return (
            <div
              key={item.id}
              data-testid={`temporal-segment-${item.id}`}
              data-active-at-as-of={isActiveAtAsOf ? 'true' : 'false'}
              title={tooltip}
              aria-label={`${item.label}, ${rangeText}`}
              style={{
                left: `${leftPct}%`,
                width: `${widthPct}%`,
                top: `${topPx}px`,
              }}
              className={segmentClasses}
            >
              {content}
            </div>
          );
        })}

        {/* Vermilion Point-in-Time cursor line */}
        {layout.asOfPct !== null && asOfDate ? (
          <div
            data-testid="temporal-as-of-cursor"
            aria-label={`Point-in-Time cursor at ${asOfDate}`}
            style={{ left: `${layout.asOfPct}%` }}
            className="pointer-events-none absolute -top-1 bottom-0 z-10 w-[2px] -translate-x-1/2 bg-vermilion"
          >
            <span className="absolute -top-2 left-1/2 h-2 w-2 -translate-x-1/2 rounded-[1px] bg-vermilion" />
          </div>
        ) : null}
      </div>

      {/* Graduated architectural axis */}
      <div className="relative mt-1.5 h-5 border-t border-rule-hairline">
        {layout.ticks.map((tick, idx) => (
          <div
            key={`${tick.label}-${idx}`}
            style={{ left: `${tick.pct}%` }}
            className={cn(
              'absolute top-0 flex flex-col',
              idx === 0
                ? 'items-start'
                : idx === layout.ticks.length - 1
                  ? 'items-end -translate-x-full'
                  : 'items-center -translate-x-1/2',
            )}
          >
            <span aria-hidden="true" className="h-1.5 w-px bg-ink-muted" />
            <span className="mt-0.5 font-mono text-[10px] tabular-nums-strict text-ink-muted">
              {tick.label}
            </span>
          </div>
        ))}
      </div>
    </div>
  );
}
