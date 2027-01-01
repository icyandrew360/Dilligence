import {
  formatHalfOpenInterval,
  formatHalfOpenNotation,
  isDateInHalfOpenInterval,
} from '@/core/utils/dates';
import { cn } from '../ui/cn';

export interface TemporalRangeBadgeProps {
  /** Inclusive start date (`YYYY-MM-DD`). */
  validFrom: string;
  /** Exclusive end date (`YYYY-MM-DD`), or `null`/`undefined` for open-ended (`Present`). */
  validTo: string | null | undefined;
  /** Optional Point-in-Time date to evaluate active containment `[validFrom, validTo)`. */
  asOfDate?: string | null;
  /** Label shown when `validTo` is nullish (defaults to `'Present'`). */
  openEndLabel?: string;
  /** Visual emphasis mode. */
  variant?: 'default' | 'compact' | 'active';
  /** Render mathematical bracket notation `[from → to]` (default `true`). */
  bracketed?: boolean;
  className?: string;
}

/**
 * Displays a bi-temporal half-open `[valid_from, valid_to)` interval in strict
 * tabular monospace with an accessible tooltip explaining half-open exclusivity.
 */
export function TemporalRangeBadge({
  validFrom,
  validTo,
  asOfDate = null,
  openEndLabel = 'Present',
  variant = 'default',
  bracketed = true,
  className,
}: TemporalRangeBadgeProps) {
  const isOpenEnded = validTo === null || validTo === undefined || validTo === '';
  const isActiveAtAsOf = asOfDate
    ? isDateInHalfOpenInterval(asOfDate, validFrom, validTo)
    : false;

  const formatted = formatHalfOpenInterval(validFrom, validTo, { openEndLabel });
  const displayText = bracketed ? `[${formatted}]` : formatted;
  const notation = formatHalfOpenNotation(validFrom, validTo);

  const tooltip = isOpenEnded
    ? `Half-open interval ${notation}: inclusive of start date ${validFrom}, open-ended with no end date (${openEndLabel}).`
    : `Half-open interval ${notation}: inclusive of start date ${validFrom}, exclusive of end date ${validTo}.`;

  const highlighted = variant === 'active' || isActiveAtAsOf;

  return (
    <span
      title={tooltip}
      aria-label={`${formatted}. ${tooltip}`}
      data-open-ended={isOpenEnded ? 'true' : 'false'}
      data-active-at-as-of={asOfDate ? (isActiveAtAsOf ? 'true' : 'false') : undefined}
      className={cn(
        'inline-flex items-center gap-1 rounded-[2px] border font-mono tabular-nums-strict whitespace-nowrap',
        variant === 'compact' ? 'px-1.5 py-0.5 text-[11px]' : 'px-2 py-0.5 text-xs',
        highlighted
          ? 'border-ochre bg-pit-wash text-ink-primary'
          : isOpenEnded
            ? 'border-teal/40 bg-ivory text-ink-primary'
            : 'border-rule-hairline bg-vellum text-ink-secondary',
        className,
      )}
    >
      {isOpenEnded ? (
        <span
          aria-hidden="true"
          className={cn(
            'h-1.5 w-1.5 shrink-0 rounded-full',
            highlighted ? 'bg-vermilion' : 'bg-teal',
          )}
        />
      ) : null}
      <span>{displayText}</span>
    </span>
  );
}
