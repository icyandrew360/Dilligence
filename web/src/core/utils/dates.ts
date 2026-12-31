/**
 * ISO YYYY-MM-DD date, UTC timestamp, and half-open [valid_from, valid_to)
 * temporal interval helpers aligned with the backend Security Master semantics.
 */

export const ISO_DATE_REGEX = /^\d{4}-\d{2}-\d{2}$/;
export const AWARE_ISO_TIMESTAMP_REGEX =
  /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d{1,9})?(?:Z|[+-]\d{2}:\d{2})$/;

/**
 * Validate that a string is a real Gregorian calendar date in `YYYY-MM-DD` format.
 */
export function isValidIsoDate(value: string): boolean {
  if (!ISO_DATE_REGEX.test(value)) {
    return false;
  }

  const [yearStr, monthStr, dayStr] = value.split('-');
  const year = Number(yearStr);
  const month = Number(monthStr);
  const day = Number(dayStr);

  const utcDate = new Date(Date.UTC(year, month - 1, day));
  return (
    utcDate.getUTCFullYear() === year &&
    utcDate.getUTCMonth() === month - 1 &&
    utcDate.getUTCDate() === day
  );
}

/**
 * Return today's UTC date formatted as `YYYY-MM-DD`.
 */
export function todayIsoDate(now: Date = new Date()): string {
  return now.toISOString().slice(0, 10);
}

/**
 * Lexicographically compare two ISO `YYYY-MM-DD` dates.
 */
export function compareIsoDates(a: string, b: string): -1 | 0 | 1 {
  if (a < b) return -1;
  if (a > b) return 1;
  return 0;
}

/**
 * Validate a half-open `[valid_from, valid_to)` interval (`valid_from < valid_to` when bounded).
 */
export function isHalfOpenIntervalValid(
  validFrom: string,
  validTo: string | null | undefined,
): boolean {
  if (!isValidIsoDate(validFrom)) {
    return false;
  }
  if (validTo === null || validTo === undefined || validTo === '') {
    return true;
  }
  if (!isValidIsoDate(validTo)) {
    return false;
  }
  return validFrom < validTo;
}

/**
 * Check whether an `asOf` ISO date falls inside half-open `[validFrom, validTo)`.
 */
export function isDateInHalfOpenInterval(
  asOf: string,
  validFrom: string,
  validTo: string | null | undefined,
): boolean {
  if (!isValidIsoDate(asOf) || !isValidIsoDate(validFrom)) {
    return false;
  }
  if (asOf < validFrom) {
    return false;
  }
  if (validTo !== null && validTo !== undefined && validTo !== '') {
    return asOf < validTo;
  }
  return true;
}

/**
 * Format a half-open temporal interval for display (e.g. `2020-01-01 → Present`).
 */
export function formatHalfOpenInterval(
  validFrom: string,
  validTo: string | null | undefined,
  options: { openEndLabel?: string } = {},
): string {
  const openEndLabel = options.openEndLabel ?? 'Present';
  const endLabel = validTo && validTo.length > 0 ? validTo : openEndLabel;
  return `${validFrom} → ${endLabel}`;
}

/**
 * Format a half-open temporal interval in mathematical notation `[from, to)`.
 */
export function formatHalfOpenNotation(
  validFrom: string,
  validTo: string | null | undefined,
): string {
  const endLabel = validTo && validTo.length > 0 ? validTo : '∞';
  return `[${validFrom}, ${endLabel})`;
}

/**
 * Check whether a string is a timezone-aware ISO-8601 timestamp (`Z` or `±HH:MM`).
 */
export function isAwareIsoTimestamp(value: string): boolean {
  if (!AWARE_ISO_TIMESTAMP_REGEX.test(value)) {
    return false;
  }
  const timestamp = Date.parse(value);
  return Number.isFinite(timestamp);
}

/**
 * Normalize a Date or ISO timestamp into an explicit UTC ISO-8601 string (`...Z`).
 */
export function toUtcIsoTimestamp(input: Date | string): string {
  const date = input instanceof Date ? input : new Date(input);
  if (Number.isNaN(date.getTime())) {
    throw new RangeError(`Invalid timestamp: ${String(input)}`);
  }
  return date.toISOString();
}

/**
 * Format an ISO-8601 timestamp into a concise UTC display string (`YYYY-MM-DD HH:MM:SS UTC`).
 */
export function formatUtcTimestamp(isoTimestamp: string): string {
  const date = new Date(isoTimestamp);
  if (Number.isNaN(date.getTime())) {
    return isoTimestamp;
  }
  return `${date.toISOString().slice(0, 19).replace('T', ' ')} UTC`;
}
