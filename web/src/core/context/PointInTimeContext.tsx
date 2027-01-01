/* eslint-disable react-refresh/only-export-components */
import {
  createContext,
  useCallback,
  useContext,
  useMemo,
  useState,
  type ReactNode,
} from 'react';
import { useSearchParams } from 'react-router';
import { isValidIsoDate } from '@/core/utils/dates';

export const AS_OF_QUERY_PARAM = 'as_of';

export interface PointInTimeContextValue {
  /** Active Point-in-Time date (`YYYY-MM-DD`) synced to `?as_of=...`, or `null` in Live mode. */
  asOfDate: string | null;
  /** Update `?as_of=` in the URL while preserving unrelated query parameters. Pass `null` to return to Live mode. */
  setAsOfDate: (date: string | null) => void;
  /** True whenever an explicit Point-in-Time `as_of` date is active. */
  isHistorical: boolean;
  /** True when the analyst has enabled the `Curate` workspace mode. */
  curationEnabled: boolean;
  /** Switch between read-only `Research` (`false`) and `Curate` (`true`) modes. */
  setCurationEnabled: (enabled: boolean) => void;
}

const PointInTimeContext = createContext<PointInTimeContextValue | null>(null);

/**
 * Append or update `?as_of=YYYY-MM-DD` on a route target so sidebar and
 * cross-view navigation preserve the active Point-in-Time date.
 */
export function withPreservedAsOf(target: string, asOfDate: string | null): string {
  if (!asOfDate || !isValidIsoDate(asOfDate)) {
    return target;
  }

  const [pathnamePart, searchPart = ''] = target.split('?');
  const params = new URLSearchParams(searchPart);
  params.set(AS_OF_QUERY_PARAM, asOfDate);
  const encoded = params.toString();
  return encoded.length > 0 ? `${pathnamePart}?${encoded}` : pathnamePart ?? target;
}

export interface PointInTimeProviderProps {
  children: ReactNode;
  defaultCurationEnabled?: boolean;
}

export function PointInTimeProvider({
  children,
  defaultCurationEnabled = false,
}: PointInTimeProviderProps) {
  const [searchParams, setSearchParams] = useSearchParams();
  const [curationEnabled, setCurationEnabled] = useState<boolean>(defaultCurationEnabled);

  const rawAsOf = searchParams.get(AS_OF_QUERY_PARAM);
  const asOfDate = rawAsOf && isValidIsoDate(rawAsOf) ? rawAsOf : null;
  const isHistorical = asOfDate !== null;

  const setAsOfDate = useCallback(
    (nextDate: string | null) => {
      setSearchParams(
        (prev) => {
          const next = new URLSearchParams(prev);
          if (nextDate === null || nextDate.trim() === '') {
            next.delete(AS_OF_QUERY_PARAM);
            return next;
          }

          const trimmed = nextDate.trim();
          if (!isValidIsoDate(trimmed)) {
            return prev;
          }

          next.set(AS_OF_QUERY_PARAM, trimmed);
          return next;
        },
        { replace: false },
      );
    },
    [setSearchParams],
  );

  const value = useMemo<PointInTimeContextValue>(
    () => ({
      asOfDate,
      setAsOfDate,
      isHistorical,
      curationEnabled,
      setCurationEnabled,
    }),
    [asOfDate, setAsOfDate, isHistorical, curationEnabled],
  );

  return <PointInTimeContext.Provider value={value}>{children}</PointInTimeContext.Provider>;
}

export function usePointInTime(): PointInTimeContextValue {
  const ctx = useContext(PointInTimeContext);
  if (!ctx) {
    throw new Error('usePointInTime must be used within a <PointInTimeProvider>.');
  }
  return ctx;
}

export interface CurationGuardProps {
  children: ReactNode;
  /**
   * `'hide'` (default): omits children when in read-only Research mode.
   * `'disable'`: renders children inside a disabled fieldset with an explanatory title.
   */
  mode?: 'hide' | 'disable';
  /** Optional fallback rendered in `'hide'` mode when curation is disabled. */
  fallback?: ReactNode;
  /** Tooltip text shown in `'disable'` mode when curation is disabled. */
  disabledTooltip?: string;
}

/**
 * Wraps mutation actions so read-only Research sessions hide or disable
 * write controls cleanly until the analyst switches to Curate mode.
 */
export function CurationGuard({
  children,
  mode = 'hide',
  fallback = null,
  disabledTooltip = 'Switch to Curate mode to modify records',
}: CurationGuardProps) {
  const { curationEnabled } = usePointInTime();

  if (mode === 'disable') {
    return (
      <fieldset
        disabled={!curationEnabled}
        aria-disabled={!curationEnabled || undefined}
        title={curationEnabled ? undefined : disabledTooltip}
        className={`inline-flex min-w-0 border-0 p-0 m-0 ${
          curationEnabled ? '' : 'cursor-not-allowed opacity-50'
        }`}
      >
        {children}
      </fieldset>
    );
  }

  if (curationEnabled) {
    return <>{children}</>;
  }

  return <>{fallback}</>;
}
