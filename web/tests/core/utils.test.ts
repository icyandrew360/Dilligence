import { describe, expect, it } from 'vitest';
import {
  compareIsoDates,
  formatHalfOpenInterval,
  formatHalfOpenNotation,
  formatUtcTimestamp,
  isAwareIsoTimestamp,
  isDateInHalfOpenInterval,
  isHalfOpenIntervalValid,
  isValidIsoDate,
  toUtcIsoTimestamp,
  todayIsoDate,
} from '@/core/utils/dates';
import {
  formatCount,
  formatDecimalRatio,
  formatPercent,
  normalizeUpperCode,
  padCik,
  truncateUuid,
} from '@/core/utils/formatters';
import {
  escapeCsvCell,
  parseCsv,
  serializeCsv,
  serializeObjectsToCsv,
} from '@/core/utils/csv';

describe('core/utils/dates', () => {
  it('validates real Gregorian ISO YYYY-MM-DD dates', () => {
    expect(isValidIsoDate('2024-02-29')).toBe(true);
    expect(isValidIsoDate('2023-02-29')).toBe(false);
    expect(isValidIsoDate('2024-13-01')).toBe(false);
    expect(isValidIsoDate('2024-1-5')).toBe(false);
    expect(isValidIsoDate('not-a-date')).toBe(false);
  });

  it('formats UTC todayIsoDate and compares dates lexicographically', () => {
    const fixed = new Date('2025-06-15T23:59:59Z');
    expect(todayIsoDate(fixed)).toBe('2025-06-15');
    expect(compareIsoDates('2020-01-01', '2020-01-02')).toBe(-1);
    expect(compareIsoDates('2020-01-02', '2020-01-02')).toBe(0);
    expect(compareIsoDates('2020-01-03', '2020-01-02')).toBe(1);
  });

  it('enforces half-open [valid_from, valid_to) interval semantics', () => {
    expect(isHalfOpenIntervalValid('2020-01-01', null)).toBe(true);
    expect(isHalfOpenIntervalValid('2020-01-01', '2020-01-02')).toBe(true);
    expect(isHalfOpenIntervalValid('2020-01-01', '2020-01-01')).toBe(false);
    expect(isHalfOpenIntervalValid('2020-01-02', '2020-01-01')).toBe(false);

    // Inclusive start, exclusive end
    expect(isDateInHalfOpenInterval('2020-01-01', '2020-01-01', '2020-06-01')).toBe(true);
    expect(isDateInHalfOpenInterval('2020-05-31', '2020-01-01', '2020-06-01')).toBe(true);
    expect(isDateInHalfOpenInterval('2020-06-01', '2020-01-01', '2020-06-01')).toBe(false);
    expect(isDateInHalfOpenInterval('2019-12-31', '2020-01-01', null)).toBe(false);
    expect(isDateInHalfOpenInterval('2099-01-01', '2020-01-01', null)).toBe(true);
  });

  it('formats half-open intervals and UTC timestamps', () => {
    expect(formatHalfOpenInterval('2020-01-01', null)).toBe('2020-01-01 → Present');
    expect(formatHalfOpenInterval('2020-01-01', '2023-06-30')).toBe('2020-01-01 → 2023-06-30');
    expect(formatHalfOpenNotation('2020-01-01', null)).toBe('[2020-01-01, ∞)');
    expect(formatHalfOpenNotation('2020-01-01', '2023-06-30')).toBe('[2020-01-01, 2023-06-30)');

    expect(isAwareIsoTimestamp('2024-05-01T16:05:00Z')).toBe(true);
    expect(isAwareIsoTimestamp('2024-05-01T16:05:00-04:00')).toBe(true);
    expect(isAwareIsoTimestamp('2024-05-01T16:05:00')).toBe(false);

    expect(toUtcIsoTimestamp('2024-05-01T12:05:00-04:00')).toBe('2024-05-01T16:05:00.000Z');
    expect(formatUtcTimestamp('2024-05-01T16:05:00Z')).toBe('2024-05-01 16:05:00 UTC');
  });
});

describe('core/utils/formatters', () => {
  it('pads SEC CIKs to 10 digits and normalizes uppercase codes', () => {
    expect(padCik(320193)).toBe('0000320193');
    expect(padCik('CIK00320193')).toBe('0000320193');
    expect(padCik('  0000320193  ')).toBe('0000320193');
    expect(padCik(null)).toBe('');

    expect(normalizeUpperCode(' xnas ')).toBe('XNAS');
    expect(normalizeUpperCode(undefined)).toBe('');
  });

  it('formats decimal ratios, UUIDs, percentages, and counts cleanly', () => {
    expect(formatDecimalRatio('1.500000')).toBe('1.5');
    expect(formatDecimalRatio('4.000000')).toBe('4');
    expect(formatDecimalRatio('0.123456')).toBe('0.123456');
    expect(formatDecimalRatio('0.123456789', { maxFractionDigits: 4 })).toBe('0.1235');
    expect(formatDecimalRatio(null)).toBe('—');

    expect(truncateUuid('550e8400-e29b-41d4-a716-446655440000')).toBe('550e8400');
    expect(formatPercent(0.8543)).toBe('85.4%');
    expect(formatCount(12345)).toBe('12,345');
  });
});

describe('core/utils/csv', () => {
  it('escapes delimiters, quotes, newlines, and spreadsheet formulas while preserving negative numbers', () => {
    expect(escapeCsvCell('Apple, Inc.')).toBe('"Apple, Inc."');
    expect(escapeCsvCell('He said "hi"')).toBe('"He said ""hi"""');
    expect(escapeCsvCell('=CMD()')).toBe("'=CMD()");
    expect(escapeCsvCell('+SUM(A1:A2)')).toBe("'+SUM(A1:A2)");
    expect(escapeCsvCell(-12.5)).toBe('-12.5');
    expect(escapeCsvCell('-12.5')).toBe('-12.5');
    expect(escapeCsvCell(null)).toBe('');
  });

  it('round-trips serialized CSV and parses quoted fields, BOM, CRLF, and TSV', () => {
    const csv = serializeObjectsToCsv(
      [
        { ticker: 'AAPL', name: 'Apple, Inc.', exchange: 'XNAS' },
        { ticker: 'BRK.B', name: 'Berkshire "Hathaway"\nClass B', exchange: 'XNYS' },
      ],
      [
        { key: 'ticker', header: 'Ticker' },
        { key: 'name', header: 'Legal Name' },
        { key: 'exchange', header: 'MIC' },
      ],
    );

    const parsed = parseCsv(`\uFEFF${csv}`);
    expect(parsed.headers).toEqual(['Ticker', 'Legal Name', 'MIC']);
    expect(parsed.rows).toEqual([
      ['AAPL', 'Apple, Inc.', 'XNAS'],
      ['BRK.B', 'Berkshire "Hathaway"\nClass B', 'XNYS'],
    ]);

    const tsv = parseCsv('AAPL\tXNAS\t2024-01-02\nMSFT\tXNAS\t2024-01-02\n', {
      delimiter: '\t',
      hasHeader: false,
    });
    expect(tsv.headers).toEqual([]);
    expect(tsv.rows).toEqual([
      ['AAPL', 'XNAS', '2024-01-02'],
      ['MSFT', 'XNAS', '2024-01-02'],
    ]);

    expect(serializeCsv(['a', 'b'], [[1, 2]])).toBe('a,b\r\n1,2');
  });
});
