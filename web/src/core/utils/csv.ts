/**
 * RFC 4180 CSV / TSV parsing and formula-safe CSV serialization & export utilities.
 */

const FORMULA_TRIGGER_REGEX = /^[=+\-@\t\r]/;
const NUMERIC_LITERAL_REGEX = /^[+-]?\d+(?:\.\d+)?$/;

export interface CsvSerializeOptions {
  delimiter?: string;
  /** Prefix spreadsheet formula-triggering strings with `'` (default: `true`). */
  preventFormulaInjection?: boolean;
}

export interface CsvParseOptions {
  delimiter?: string;
  hasHeader?: boolean;
  trim?: boolean;
}

export interface ParsedCsvResult {
  headers: string[];
  rows: string[][];
}

export function escapeCsvCell(
  value: unknown,
  options: CsvSerializeOptions = {},
): string {
  const { delimiter = ',', preventFormulaInjection = true } = options;

  if (value === null || value === undefined) {
    return '';
  }

  let text = typeof value === 'string' ? value : String(value);

  if (
    preventFormulaInjection &&
    typeof value !== 'number' &&
    FORMULA_TRIGGER_REGEX.test(text) &&
    !NUMERIC_LITERAL_REGEX.test(text.trim())
  ) {
    text = `'${text}`;
  }

  const needsQuoting =
    text.includes(delimiter) ||
    text.includes('"') ||
    text.includes('\n') ||
    text.includes('\r');

  if (!needsQuoting) {
    return text;
  }

  return `"${text.replace(/"/g, '""')}"`;
}

export function serializeCsv(
  headers: ReadonlyArray<string>,
  rows: ReadonlyArray<ReadonlyArray<unknown>>,
  options: CsvSerializeOptions = {},
): string {
  const delimiter = options.delimiter ?? ',';
  const lines: string[] = [];

  if (headers.length > 0) {
    lines.push(headers.map((header) => escapeCsvCell(header, options)).join(delimiter));
  }

  for (const row of rows) {
    lines.push(row.map((cell) => escapeCsvCell(cell, options)).join(delimiter));
  }

  return lines.join('\r\n');
}

export interface CsvColumnDef<T> {
  key: keyof T;
  header: string;
}

export function serializeObjectsToCsv<T extends Record<string, unknown>>(
  rows: ReadonlyArray<T>,
  columns: ReadonlyArray<CsvColumnDef<T>>,
  options: CsvSerializeOptions = {},
): string {
  const headers = columns.map((col) => col.header);
  const matrix = rows.map((row) => columns.map((col) => row[col.key]));
  return serializeCsv(headers, matrix, options);
}

/**
 * Parse RFC 4180 CSV or TSV text into headers and string rows.
 * Handles UTF-8 BOM, quoted values, escaped `""`, embedded delimiters/newlines,
 * and CRLF or LF line endings.
 */
export function parseCsv(
  rawInput: string,
  options: CsvParseOptions = {},
): ParsedCsvResult {
  const { delimiter = ',', hasHeader = true, trim = false } = options;

  const input = rawInput.startsWith('\uFEFF') ? rawInput.slice(1) : rawInput;
  if (input.trim().length === 0) {
    return { headers: [], rows: [] };
  }

  const parsedRows: string[][] = [];
  let currentRow: string[] = [];
  let currentCell = '';
  let inQuotes = false;

  for (let i = 0; i < input.length; i += 1) {
    const ch = input[i] ?? '';

    if (inQuotes) {
      if (ch === '"') {
        if (input[i + 1] === '"') {
          currentCell += '"';
          i += 1;
        } else {
          inQuotes = false;
        }
      } else {
        currentCell += ch;
      }
      continue;
    }

    if (ch === '"' && currentCell.length === 0) {
      inQuotes = true;
      continue;
    }

    if (ch === delimiter) {
      currentRow.push(trim ? currentCell.trim() : currentCell);
      currentCell = '';
      continue;
    }

    if (ch === '\r' || ch === '\n') {
      if (ch === '\r' && input[i + 1] === '\n') {
        i += 1;
      }
      currentRow.push(trim ? currentCell.trim() : currentCell);
      parsedRows.push(currentRow);
      currentRow = [];
      currentCell = '';
      continue;
    }

    currentCell += ch;
  }

  if (currentCell.length > 0 || currentRow.length > 0) {
    currentRow.push(trim ? currentCell.trim() : currentCell);
    parsedRows.push(currentRow);
  }

  const nonEmptyRows = parsedRows.filter(
    (row) => !(row.length === 1 && (row[0] ?? '').trim() === ''),
  );

  if (nonEmptyRows.length === 0) {
    return { headers: [], rows: [] };
  }

  if (!hasHeader) {
    return { headers: [], rows: nonEmptyRows };
  }

  const [headerRow, ...dataRows] = nonEmptyRows;
  return {
    headers: headerRow ?? [],
    rows: dataRows,
  };
}

/**
 * Trigger a browser file download for a generated CSV string.
 */
export function downloadCsv(filename: string, csvContent: string): void {
  const safeName = filename.endsWith('.csv') ? filename : `${filename}.csv`;
  const blob = new Blob([csvContent], { type: 'text/csv;charset=utf-8;' });
  const objectUrl = URL.createObjectURL(blob);

  const link = document.createElement('a');
  link.href = objectUrl;
  link.download = safeName;
  link.style.display = 'none';
  document.body.appendChild(link);
  link.click();
  document.body.removeChild(link);
  URL.revokeObjectURL(objectUrl);
}
