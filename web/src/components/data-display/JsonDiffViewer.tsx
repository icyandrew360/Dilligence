/* eslint-disable react-refresh/only-export-components */
import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { Check, Copy } from 'lucide-react';
import { Button } from '../ui/Button';
import { cn } from '../ui/cn';

export type DiffStatus = 'added' | 'removed' | 'changed' | 'unchanged';

export interface JsonDiffEntry {
  path: string;
  status: DiffStatus;
  before: unknown;
  after: unknown;
}

export interface JsonDiffViewerProps {
  /** Prior snapshot (optional when rendering a single JSON payload via `after`). */
  before?: unknown;
  /** Current / target snapshot. */
  after?: unknown;
  /** Optional header title (e.g. `"Corporate Action Payload Diff"`). */
  title?: string;
  /** Start filtered to changed entries only (default `false`). */
  defaultChangesOnly?: boolean;
  className?: string;
}

function isPlainObject(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value);
}

function formatJsonValue(value: unknown): string {
  if (value === undefined) {
    return '—';
  }
  if (typeof value === 'string') {
    return JSON.stringify(value);
  }
  return JSON.stringify(value);
}

function deepEqual(a: unknown, b: unknown): boolean {
  if (Object.is(a, b)) {
    return true;
  }
  if (Array.isArray(a) && Array.isArray(b)) {
    return a.length === b.length && a.every((item, idx) => deepEqual(item, b[idx]));
  }
  if (isPlainObject(a) && isPlainObject(b)) {
    const aKeys = Object.keys(a);
    const bKeys = Object.keys(b);
    return (
      aKeys.length === bKeys.length &&
      aKeys.every((key) => Object.prototype.hasOwnProperty.call(b, key) && deepEqual(a[key], b[key]))
    );
  }
  return false;
}

export function computeJsonDiff(before: unknown, after: unknown, prefix = ''): JsonDiffEntry[] {
  if (isPlainObject(before) && isPlainObject(after)) {
    const keys = Array.from(new Set([...Object.keys(before), ...Object.keys(after)])).sort();
    const entries: JsonDiffEntry[] = [];

    for (const key of keys) {
      const path = prefix ? `${prefix}.${key}` : key;
      const inBefore = Object.prototype.hasOwnProperty.call(before, key);
      const inAfter = Object.prototype.hasOwnProperty.call(after, key);

      if (!inBefore && inAfter) {
        entries.push({ path, status: 'added', before: undefined, after: after[key] });
      } else if (inBefore && !inAfter) {
        entries.push({ path, status: 'removed', before: before[key], after: undefined });
      } else if (isPlainObject(before[key]) && isPlainObject(after[key])) {
        entries.push(...computeJsonDiff(before[key], after[key], path));
      } else if (deepEqual(before[key], after[key])) {
        entries.push({ path, status: 'unchanged', before: before[key], after: after[key] });
      } else {
        entries.push({ path, status: 'changed', before: before[key], after: after[key] });
      }
    }

    return entries;
  }

  const path = prefix || '$';
  if (before === undefined && after !== undefined) {
    return [{ path, status: 'added', before: undefined, after }];
  }
  if (before !== undefined && after === undefined) {
    return [{ path, status: 'removed', before, after: undefined }];
  }
  return [
    {
      path,
      status: deepEqual(before, after) ? 'unchanged' : 'changed',
      before,
      after,
    },
  ];
}

const ROW_STATUS_CLASSES: Record<DiffStatus, string> = {
  added: 'border-l-[3px] border-l-teal bg-teal/8',
  removed: 'border-l-[3px] border-l-vermilion bg-vermilion/8',
  changed: 'border-l-[3px] border-l-ochre bg-pit-wash/55',
  unchanged: 'border-l-[3px] border-l-transparent bg-ivory',
};

const SYMBOL_MAP: Record<DiffStatus, { symbol: string; className: string }> = {
  added: { symbol: '+', className: 'text-teal' },
  removed: { symbol: '−', className: 'text-vermilion' },
  changed: { symbol: '~', className: 'text-ochre' },
  unchanged: { symbol: ' ', className: 'text-ink-muted' },
};

/**
 * Structured key-level JSON diff viewer (or single formatted JSON viewer)
 * styled for archival audit trails and corporate-action payload inspection.
 */
export function JsonDiffViewer({
  before,
  after,
  title = 'JSON Payload Diff',
  defaultChangesOnly = false,
  className,
}: JsonDiffViewerProps) {
  const isSinglePayload = before === undefined;
  const [changesOnly, setChangesOnly] = useState(defaultChangesOnly);
  const [copied, setCopied] = useState(false);
  const timerRef = useRef<ReturnType<typeof setTimeout> | null>(null);

  useEffect(() => {
    return () => {
      if (timerRef.current !== null) {
        clearTimeout(timerRef.current);
      }
    };
  }, []);

  const entries = useMemo(() => {
    if (isSinglePayload) {
      return [];
    }
    return computeJsonDiff(before, after);
  }, [before, after, isSinglePayload]);

  const changedCount = useMemo(
    () => entries.filter((entry) => entry.status !== 'unchanged').length,
    [entries],
  );

  const visibleEntries = useMemo(
    () => (changesOnly ? entries.filter((entry) => entry.status !== 'unchanged') : entries),
    [entries, changesOnly],
  );

  const handleCopy = useCallback(async () => {
    const payload = isSinglePayload ? after : { before, after };
    try {
      if (typeof navigator !== 'undefined' && navigator.clipboard?.writeText) {
        await navigator.clipboard.writeText(JSON.stringify(payload, null, 2));
      }
      setCopied(true);
      if (timerRef.current !== null) {
        clearTimeout(timerRef.current);
      }
      timerRef.current = setTimeout(() => setCopied(false), 1500);
    } catch {
      // Ignore clipboard failures in restricted environments.
    }
  }, [after, before, isSinglePayload]);

  return (
    <section
      aria-label={title}
      className={cn(
        'overflow-hidden rounded-[2px] border border-rule-hairline bg-ivory',
        className,
      )}
    >
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-rule-hairline bg-vellum/60 px-3.5 py-2">
        <div className="flex items-center gap-2.5">
          <span className="font-sans text-[10px] font-semibold uppercase tracking-[0.12em] text-ink-secondary">
            {title}
          </span>
          {!isSinglePayload ? (
            <span className="font-mono text-[10px] tabular-nums-strict text-ink-muted">
              {changedCount} {changedCount === 1 ? 'change' : 'changes'}
            </span>
          ) : null}
        </div>

        <div className="flex items-center gap-1.5">
          {!isSinglePayload ? (
            <Button
              variant="ghost"
              size="sm"
              onClick={() => setChangesOnly((prev) => !prev)}
              aria-pressed={changesOnly}
            >
              {changesOnly ? 'Show All Fields' : 'Changes Only'}
            </Button>
          ) : null}
          <Button variant="secondary" size="sm" onClick={() => void handleCopy()}>
            {copied ? (
              <>
                <Check className="h-3 w-3 text-teal" aria-hidden="true" />
                Copied
              </>
            ) : (
              <>
                <Copy className="h-3 w-3" aria-hidden="true" />
                Copy JSON
              </>
            )}
          </Button>
        </div>
      </div>

      {isSinglePayload ? (
        <pre className="max-h-96 overflow-auto p-3.5 font-mono text-xs leading-relaxed tabular-nums-strict text-ink-primary">
          {JSON.stringify(after ?? null, null, 2)}
        </pre>
      ) : visibleEntries.length === 0 ? (
        <div className="px-4 py-6 font-mono text-xs text-ink-muted">
          No differences between before and after payloads.
        </div>
      ) : (
        <div className="divide-y divide-rule-hairline font-mono text-xs tabular-nums-strict">
          {visibleEntries.map((entry) => {
            const marker = SYMBOL_MAP[entry.status];
            return (
              <div
                key={entry.path}
                data-diff-status={entry.status}
                className={cn(
                  'grid grid-cols-1 gap-1 px-3 py-2 sm:grid-cols-[minmax(140px,1fr)_2fr]',
                  ROW_STATUS_CLASSES[entry.status],
                )}
              >
                <div className="flex items-baseline gap-2 break-all text-ink-primary">
                  <span className={cn('w-3 shrink-0 font-semibold', marker.className)}>
                    {marker.symbol}
                  </span>
                  <span className="font-medium">{entry.path}</span>
                </div>

                <div className="flex flex-wrap items-baseline gap-2 break-all">
                  {entry.status === 'changed' ? (
                    <>
                      <span className="text-vermilion line-through">
                        {formatJsonValue(entry.before)}
                      </span>
                      <span aria-hidden="true" className="text-ink-muted">
                        →
                      </span>
                      <span className="font-medium text-teal">
                        {formatJsonValue(entry.after)}
                      </span>
                    </>
                  ) : entry.status === 'removed' ? (
                    <span className="text-vermilion line-through">
                      {formatJsonValue(entry.before)}
                    </span>
                  ) : entry.status === 'added' ? (
                    <span className="font-medium text-teal">{formatJsonValue(entry.after)}</span>
                  ) : (
                    <span className="text-ink-secondary">{formatJsonValue(entry.after)}</span>
                  )}
                </div>
              </div>
            );
          })}
        </div>
      )}
    </section>
  );
}
