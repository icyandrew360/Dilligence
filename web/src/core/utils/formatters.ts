/**
 * Shared formatting and normalization helpers mirroring backend Pydantic rules
 * (CIK 10-digit zero-padding, UpperCodeStr normalization, Decimal ratio display).
 */

const DECIMAL_STRING_REGEX = /^([+-]?)(\d+)(?:\.(\d+))?$/;

/**
 * Normalize and zero-pad an SEC CIK to 10 digits (e.g. `320193` -> `0000320193`).
 * Accepts optional leading `CIK` prefix and surrounding whitespace.
 * Returns `''` for empty/nullish input; returns trimmed input if non-numeric.
 */
export function padCik(cik: string | number | null | undefined): string {
  if (cik === null || cik === undefined) {
    return '';
  }

  const cleaned = String(cik).trim().replace(/^cik/i, '').trim();
  if (cleaned.length === 0) {
    return '';
  }

  if (!/^\d+$/.test(cleaned)) {
    return cleaned;
  }

  return cleaned.length >= 10 ? cleaned : cleaned.padStart(10, '0');
}

/**
 * Trim and uppercase short code identifiers (MICs, currencies, tickers, country codes),
 * matching the backend `UpperCodeStr` Pydantic validator.
 */
export function normalizeUpperCode(value: string | null | undefined): string {
  if (value === null || value === undefined) {
    return '';
  }
  return value.trim().toUpperCase();
}

export interface FormatDecimalRatioOptions {
  maxFractionDigits?: number;
  trimTrailingZeros?: boolean;
  emptyPlaceholder?: string;
}

/**
 * Format high-precision decimal ratios (e.g. corporate-action split/spinoff ratios)
 * without introducing IEEE-754 floating-point drift on string decimals.
 */
export function formatDecimalRatio(
  value: string | number | null | undefined,
  options: FormatDecimalRatioOptions = {},
): string {
  const {
    maxFractionDigits = 6,
    trimTrailingZeros = true,
    emptyPlaceholder = '—',
  } = options;

  if (value === null || value === undefined) {
    return emptyPlaceholder;
  }

  const raw = typeof value === 'number' ? String(value) : value.trim();
  if (raw.length === 0) {
    return emptyPlaceholder;
  }

  const match = DECIMAL_STRING_REGEX.exec(raw);
  if (!match) {
    const parsed = Number(raw);
    if (!Number.isFinite(parsed)) {
      return raw;
    }
    const fixed = parsed.toFixed(maxFractionDigits);
    return trimTrailingZeros ? fixed.replace(/\.?0+$/, '') : fixed;
  }

  const sign = match[1] === '-' ? '-' : '';
  const integerPart = match[2] ?? '0';
  let fractionalPart = match[3] ?? '';

  if (fractionalPart.length > maxFractionDigits) {
    const rounded = Number(`${sign}${integerPart}.${fractionalPart}`).toFixed(maxFractionDigits);
    return trimTrailingZeros ? rounded.replace(/\.?0+$/, '') : rounded;
  }

  if (trimTrailingZeros) {
    fractionalPart = fractionalPart.replace(/0+$/, '');
  }

  const normalizedInt = integerPart.replace(/^0+(?=\d)/, '');
  if (fractionalPart.length === 0) {
    return `${sign}${normalizedInt}`;
  }
  return `${sign}${normalizedInt}.${fractionalPart}`;
}

/**
 * Truncate a UUID to a compact prefix (default 8 characters) for chips and tables.
 */
export function truncateUuid(uuid: string, length = 8): string {
  const trimmed = uuid.trim();
  if (trimmed.length <= length) {
    return trimmed;
  }
  return trimmed.slice(0, length);
}

/**
 * Format a numeric fraction (e.g. `0.854`) as a percentage string (`85.4%`).
 */
export function formatPercent(ratio: number, fractionDigits = 1): string {
  if (!Number.isFinite(ratio)) {
    return '—';
  }
  return `${(ratio * 100).toFixed(fractionDigits)}%`;
}

/**
 * Format an integer count with thousands separators.
 */
export function formatCount(value: number): string {
  if (!Number.isFinite(value)) {
    return '—';
  }
  return new Intl.NumberFormat('en-US').format(value);
}
