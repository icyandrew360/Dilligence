/* eslint-disable react-refresh/only-export-components */
import { useMemo, useRef, useState, type ReactNode, type RefObject } from 'react';
import {
  flexRender,
  getCoreRowModel,
  getFilteredRowModel,
  getPaginationRowModel,
  getSortedRowModel,
  useReactTable,
  type ColumnDef,
  type PaginationState,
  type Row,
  type SortingState,
} from '@tanstack/react-table';
import { useVirtualizer } from '@tanstack/react-virtual';
import {
  ArrowDown,
  ArrowUp,
  ArrowUpDown,
  ChevronLeft,
  ChevronRight,
  Download,
  Search,
} from 'lucide-react';
import { downloadCsv, serializeCsv } from '@/core/utils/csv';
import { formatCount } from '@/core/utils/formatters';
import { EmptyState } from '../feedback/EmptyState';
import { Button } from '../ui/Button';
import { cn } from '../ui/cn';
import { Input } from '../ui/Input';
import { Skeleton } from '../ui/Skeleton';

export interface DataTableExportColumn<TData> {
  header: string;
  accessor: (row: TData) => unknown;
}

export interface ServerPaginationConfig {
  totalCount: number;
  pageIndex: number;
  pageSize: number;
  onPaginationChange: (next: PaginationState) => void;
}

export interface DataTableProps<TData> {
  data: ReadonlyArray<TData>;
  // eslint-disable-next-line @typescript-eslint/no-explicit-any
  columns: ReadonlyArray<ColumnDef<TData, any>>;
  /** Pagination mode: `'client'` (default), `'server'`, or `'none'`. */
  paginationMode?: 'client' | 'server' | 'none';
  /** Required when `paginationMode="server"`. */
  serverPagination?: ServerPaginationConfig;
  /** Default client page size (default `25`). */
  initialPageSize?: number;
  /** Page size choices shown in the footer selector. */
  pageSizeOptions?: ReadonlyArray<number>;
  /** Enable client-side global search input in the toolbar. */
  searchable?: boolean;
  searchPlaceholder?: string;
  /** Custom filter or action controls placed in the left side of the toolbar. */
  toolbarSlot?: ReactNode;
  /** Loading state displaying structural skeleton rows. */
  isLoading?: boolean;
  skeletonRows?: number;
  /** Enable built-in Export CSV / JSON toolbar buttons. */
  enableExport?: boolean;
  /** Base filename (without extension) used when exporting CSV/JSON. */
  exportFilename?: string;
  /** Explicit export column specification; if omitted, derived from visible table columns. */
  exportColumns?: ReadonlyArray<DataTableExportColumn<TData>>;
  /** Optional hook overriding CSV export handling. */
  onExportCsv?: (csvContent: string, filename: string) => void;
  /** Optional hook overriding JSON export handling. */
  onExportJson?: (jsonContent: string, filename: string) => void;
  /** Optional row click handler. */
  onRowClick?: (row: TData) => void;
  /** Optional per-row className callback (e.g. highlight active PIT or error rows). */
  getRowClassName?: (row: TData, rowIndex: number) => string | undefined;
  /** Optional stable row ID getter. */
  getRowId?: (row: TData, index: number) => string;
  /** Enable TanStack Virtual row virtualization for 1,000+ row tables. */
  virtualized?: boolean;
  estimateRowHeight?: number;
  maxHeight?: number | string;
  /** Empty state customization. */
  emptyTitle?: string;
  emptyDescription?: string;
  emptyAction?: ReactNode;
  emptyState?: ReactNode;
  /** Optional table caption for accessibility. */
  caption?: string;
  className?: string;
}

export function downloadJson(filename: string, jsonContent: string): void {
  const safeName = filename.endsWith('.json') ? filename : `${filename}.json`;
  const blob = new Blob([jsonContent], { type: 'application/json;charset=utf-8;' });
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

/**
 * Derive formula-safe CSV content from table rows and either explicit export columns
 * or TanStack Table column definitions.
 */
export function buildDataTableCsv<TData>(
  rows: ReadonlyArray<TData>,
  // eslint-disable-next-line @typescript-eslint/no-explicit-any
  columns: ReadonlyArray<ColumnDef<TData, any>>,
  exportColumns?: ReadonlyArray<DataTableExportColumn<TData>>,
): string {
  if (exportColumns && exportColumns.length > 0) {
    const headers = exportColumns.map((col) => col.header);
    const matrix = rows.map((row) => exportColumns.map((col) => col.accessor(row)));
    return serializeCsv(headers, matrix);
  }

  const derivedCols: Array<DataTableExportColumn<TData>> = [];
  for (const col of columns) {
    const header =
      typeof col.header === 'string'
        ? col.header
        : typeof col.id === 'string'
          ? col.id
          : 'accessorKey' in col && typeof col.accessorKey === 'string'
            ? col.accessorKey
            : null;

    if (!header) {
      continue;
    }

    if ('accessorFn' in col && typeof col.accessorFn === 'function') {
      const fn = col.accessorFn;
      derivedCols.push({ header, accessor: (row) => fn(row, 0) });
    } else if ('accessorKey' in col && typeof col.accessorKey === 'string') {
      const key = col.accessorKey;
      derivedCols.push({
        header,
        accessor: (row) => (row as Record<string, unknown>)[key],
      });
    }
  }

  const headers = derivedCols.map((col) => col.header);
  const matrix = rows.map((row) => derivedCols.map((col) => col.accessor(row)));
  return serializeCsv(headers, matrix);
}

function VirtualizedTableBodyRows<TData>({
  rows,
  columnCount,
  scrollContainerRef,
  estimateRowHeight,
  onRowClick,
  getRowClassName,
}: {
  rows: ReadonlyArray<Row<TData>>;
  columnCount: number;
  scrollContainerRef: RefObject<HTMLDivElement | null>;
  estimateRowHeight: number;
  onRowClick?: (row: TData) => void;
  getRowClassName?: (row: TData, rowIndex: number) => string | undefined;
}) {
  const rowVirtualizer = useVirtualizer({
    count: rows.length,
    getScrollElement: () => scrollContainerRef.current,
    estimateSize: () => estimateRowHeight,
    overscan: 8,
  });

  const virtualItems = rowVirtualizer.getVirtualItems();
  const paddingTop = virtualItems.length > 0 ? (virtualItems[0]?.start ?? 0) : 0;
  const paddingBottom =
    virtualItems.length > 0
      ? rowVirtualizer.getTotalSize() - (virtualItems[virtualItems.length - 1]?.end ?? 0)
      : 0;

  return (
    <>
      {paddingTop > 0 ? (
        <tr>
          <td colSpan={columnCount} style={{ height: `${paddingTop}px` }} />
        </tr>
      ) : null}
      {virtualItems.map((virtualRow) => {
        const row = rows[virtualRow.index];
        if (!row) {
          return null;
        }
        const customClass = getRowClassName?.(row.original, virtualRow.index);
        return (
          <tr
            key={row.id}
            onClick={onRowClick ? () => onRowClick(row.original) : undefined}
            className={cn(
              'transition-colors hover:bg-vellum/60',
              onRowClick && 'cursor-pointer',
              customClass,
            )}
          >
            {row.getVisibleCells().map((cell) => (
              <td
                key={cell.id}
                className="px-3.5 py-2.5 align-middle text-sm text-ink-primary"
              >
                {flexRender(cell.column.columnDef.cell, cell.getContext())}
              </td>
            ))}
          </tr>
        );
      })}
      {paddingBottom > 0 ? (
        <tr>
          <td colSpan={columnCount} style={{ height: `${paddingBottom}px` }} />
        </tr>
      ) : null}
    </>
  );
}

/**
 * Standardized Helvetica Archive data grid built on TanStack Table v8 with
 * sorting, global search, client/server pagination, optional virtualization,
 * loading skeletons, and built-in CSV/JSON export.
 */
export function DataTable<TData>({
  data,
  columns,
  paginationMode = 'client',
  serverPagination,
  initialPageSize = 25,
  pageSizeOptions = [10, 25, 50, 100],
  searchable = false,
  searchPlaceholder = 'Filter rows…',
  toolbarSlot,
  isLoading = false,
  skeletonRows = 6,
  enableExport = false,
  exportFilename = 'dilligence-export',
  exportColumns,
  onExportCsv,
  onExportJson,
  onRowClick,
  getRowClassName,
  getRowId,
  virtualized = false,
  estimateRowHeight = 40,
  maxHeight = 520,
  emptyTitle = 'No records found',
  emptyDescription = 'Adjust your filters or Point-in-Time date to view matching entries.',
  emptyAction,
  emptyState,
  caption,
  className,
}: DataTableProps<TData>) {
  const [sorting, setSorting] = useState<SortingState>([]);
  const [globalFilter, setGlobalFilter] = useState('');
  const [clientPagination, setClientPagination] = useState<PaginationState>({
    pageIndex: 0,
    pageSize: initialPageSize,
  });

  const isServerPagination = paginationMode === 'server' && serverPagination !== undefined;
  const activePagination: PaginationState = isServerPagination
    ? {
        pageIndex: serverPagination.pageIndex,
        pageSize: serverPagination.pageSize,
      }
    : clientPagination;

  const memoizedData = useMemo(() => [...data], [data]);
  const memoizedColumns = useMemo(() => [...columns], [columns]);

  const pageCount = isServerPagination
    ? Math.max(1, Math.ceil(serverPagination.totalCount / Math.max(1, serverPagination.pageSize)))
    : undefined;

  const table = useReactTable({
    data: memoizedData,
    columns: memoizedColumns,
    getRowId,
    state: {
      sorting,
      globalFilter,
      ...(paginationMode !== 'none' ? { pagination: activePagination } : {}),
    },
    onSortingChange: setSorting,
    onGlobalFilterChange: setGlobalFilter,
    onPaginationChange: (updater) => {
      const next = typeof updater === 'function' ? updater(activePagination) : updater;
      if (isServerPagination) {
        serverPagination.onPaginationChange(next);
      } else {
        setClientPagination(next);
      }
    },
    manualPagination: isServerPagination,
    pageCount,
    getCoreRowModel: getCoreRowModel(),
    getSortedRowModel: getSortedRowModel(),
    getFilteredRowModel: getFilteredRowModel(),
    ...(paginationMode === 'client' ? { getPaginationRowModel: getPaginationRowModel() } : {}),
  });

  const tableRows = table.getRowModel().rows;
  const filteredRowsForExport = useMemo(
    () =>
      paginationMode === 'client'
        ? table.getFilteredRowModel().rows.map((row) => row.original)
        : memoizedData,
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [paginationMode, memoizedData, globalFilter, sorting, table],
  );

  const scrollContainerRef = useRef<HTMLDivElement | null>(null);

  const handleExportCsv = () => {
    const csv = buildDataTableCsv(filteredRowsForExport, memoizedColumns, exportColumns);
    if (onExportCsv) {
      onExportCsv(csv, `${exportFilename}.csv`);
    } else {
      downloadCsv(exportFilename, csv);
    }
  };

  const handleExportJson = () => {
    const json = JSON.stringify(filteredRowsForExport, null, 2);
    if (onExportJson) {
      onExportJson(json, `${exportFilename}.json`);
    } else {
      downloadJson(exportFilename, json);
    }
  };

  const totalRowCount = isServerPagination
    ? serverPagination.totalCount
    : table.getFilteredRowModel().rows.length;

  const totalPages = Math.max(1, table.getPageCount());
  const currentPageDisplay = Math.min(totalPages, activePagination.pageIndex + 1);
  const showToolbar = searchable || Boolean(toolbarSlot) || enableExport;

  return (
    <div
      className={cn(
        'overflow-hidden rounded-[2px] border border-rule-hairline bg-ivory',
        className,
      )}
    >
      {showToolbar ? (
        <div className="flex flex-wrap items-center justify-between gap-3 border-b border-rule-hairline bg-vellum/60 px-3.5 py-2.5">
          <div className="flex min-w-0 flex-1 flex-wrap items-center gap-2">
            {searchable ? (
              <div className="relative w-full max-w-xs">
                <Search
                  className="pointer-events-none absolute left-2.5 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-ink-muted"
                  aria-hidden="true"
                />
                <Input
                  value={globalFilter}
                  onChange={(event) => {
                    setGlobalFilter(event.target.value);
                    if (paginationMode === 'client') {
                      setClientPagination((prev) => ({ ...prev, pageIndex: 0 }));
                    }
                  }}
                  placeholder={searchPlaceholder}
                  aria-label={searchPlaceholder}
                  className="pl-8"
                />
              </div>
            ) : null}
            {toolbarSlot}
          </div>

          {enableExport ? (
            <div className="flex items-center gap-1.5">
              <Button
                variant="secondary"
                size="sm"
                onClick={handleExportCsv}
                disabled={isLoading || filteredRowsForExport.length === 0}
              >
                <Download className="h-3.5 w-3.5" aria-hidden="true" />
                Export CSV
              </Button>
              <Button
                variant="ghost"
                size="sm"
                onClick={handleExportJson}
                disabled={isLoading || filteredRowsForExport.length === 0}
              >
                JSON
              </Button>
            </div>
          ) : null}
        </div>
      ) : null}

      {/* Scrollable table surface */}
      <div
        ref={scrollContainerRef}
        className="w-full overflow-x-auto"
        style={virtualized ? { maxHeight, overflowY: 'auto' } : undefined}
      >
        <table className="w-full border-collapse text-left">
          {caption ? <caption className="sr-only">{caption}</caption> : null}
          <thead className="sticky top-0 z-10 border-b border-rule-strong bg-vellum">
            {table.getHeaderGroups().map((headerGroup) => (
              <tr key={headerGroup.id}>
                {headerGroup.headers.map((header) => {
                  const canSort = header.column.getCanSort();
                  const sorted = header.column.getIsSorted();
                  const ariaSort =
                    sorted === 'asc'
                      ? 'ascending'
                      : sorted === 'desc'
                        ? 'descending'
                        : canSort
                          ? 'none'
                          : undefined;

                  return (
                    <th
                      key={header.id}
                      scope="col"
                      aria-sort={ariaSort}
                      className="px-3.5 py-2.5 font-sans text-[10px] font-semibold uppercase tracking-[0.12em] text-ink-secondary select-none"
                    >
                      {header.isPlaceholder ? null : canSort ? (
                        <button
                          type="button"
                          onClick={header.column.getToggleSortingHandler()}
                          className="inline-flex items-center gap-1 uppercase tracking-[0.12em] text-ink-secondary transition-colors hover:text-ink-primary focus-visible:outline-2 focus-visible:outline-ink-primary"
                        >
                          {flexRender(header.column.columnDef.header, header.getContext())}
                          {sorted === 'asc' ? (
                            <ArrowUp className="h-3 w-3 text-ink-primary" aria-hidden="true" />
                          ) : sorted === 'desc' ? (
                            <ArrowDown className="h-3 w-3 text-ink-primary" aria-hidden="true" />
                          ) : (
                            <ArrowUpDown className="h-3 w-3 text-ink-muted" aria-hidden="true" />
                          )}
                        </button>
                      ) : (
                        flexRender(header.column.columnDef.header, header.getContext())
                      )}
                    </th>
                  );
                })}
              </tr>
            ))}
          </thead>

          <tbody className="divide-y divide-rule-hairline bg-ivory">
            {isLoading ? (
              Array.from({ length: skeletonRows }).map((_, rowIdx) => (
                <tr key={`skeleton-${rowIdx}`} data-testid="datatable-skeleton-row">
                  {memoizedColumns.map((_, colIdx) => (
                    <td key={`skeleton-${rowIdx}-${colIdx}`} className="px-3.5 py-3">
                      <Skeleton className="h-4 w-full max-w-[180px]" />
                    </td>
                  ))}
                </tr>
              ))
            ) : tableRows.length === 0 ? (
              <tr>
                <td colSpan={Math.max(1, memoizedColumns.length)} className="p-0">
                  {emptyState ?? (
                    <EmptyState
                      title={emptyTitle}
                      description={emptyDescription}
                      action={emptyAction}
                      className="border-0 bg-transparent py-10"
                    />
                  )}
                </td>
              </tr>
            ) : virtualized ? (
              <VirtualizedTableBodyRows
                rows={tableRows}
                columnCount={memoizedColumns.length}
                scrollContainerRef={scrollContainerRef}
                estimateRowHeight={estimateRowHeight}
                onRowClick={onRowClick}
                getRowClassName={getRowClassName}
              />
            ) : (
              tableRows.map((row, rowIndex) => {
                const customClass = getRowClassName?.(row.original, rowIndex);
                return (
                  <tr
                    key={row.id}
                    onClick={onRowClick ? () => onRowClick(row.original) : undefined}
                    className={cn(
                      'transition-colors hover:bg-vellum/60',
                      onRowClick && 'cursor-pointer',
                      customClass,
                    )}
                  >
                    {row.getVisibleCells().map((cell) => (
                      <td
                        key={cell.id}
                        className="px-3.5 py-2.5 align-middle text-sm text-ink-primary"
                      >
                        {flexRender(cell.column.columnDef.cell, cell.getContext())}
                      </td>
                    ))}
                  </tr>
                );
              })
            )}
          </tbody>
        </table>
      </div>

      {/* Pagination Footer */}
      {paginationMode !== 'none' ? (
        <div className="flex flex-wrap items-center justify-between gap-3 border-t border-rule-hairline bg-vellum/45 px-3.5 py-2 text-xs text-ink-secondary">
          <div className="flex items-center gap-3 font-mono text-[11px] tabular-nums-strict">
            <span>
              {formatCount(totalRowCount)} {totalRowCount === 1 ? 'record' : 'records'}
            </span>
            <span className="text-ink-muted">·</span>
            <span>
              Page {currentPageDisplay} of {totalPages}
            </span>
          </div>

          <div className="flex items-center gap-2">
            <label className="inline-flex items-center gap-1.5 font-mono text-[11px] text-ink-secondary">
              <span>Rows</span>
              <select
                aria-label="Rows per page"
                value={activePagination.pageSize}
                onChange={(event) => {
                  const nextSize = Number(event.target.value);
                  if (isServerPagination) {
                    serverPagination.onPaginationChange({ pageIndex: 0, pageSize: nextSize });
                  } else {
                    setClientPagination({ pageIndex: 0, pageSize: nextSize });
                  }
                }}
                className="h-7 rounded-[3px] border border-rule-hairline bg-ivory px-1.5 font-mono text-[11px] tabular-nums-strict text-ink-primary focus:border-ink-primary focus:outline-none"
              >
                {pageSizeOptions.map((size) => (
                  <option key={size} value={size}>
                    {size}
                  </option>
                ))}
              </select>
            </label>

            <div className="flex items-center gap-1">
              <Button
                variant="secondary"
                size="sm"
                onClick={() => table.previousPage()}
                disabled={!table.getCanPreviousPage() || isLoading}
                aria-label="Previous page"
              >
                <ChevronLeft className="h-3.5 w-3.5" aria-hidden="true" />
                Prev
              </Button>
              <Button
                variant="secondary"
                size="sm"
                onClick={() => table.nextPage()}
                disabled={!table.getCanNextPage() || isLoading}
                aria-label="Next page"
              >
                Next
                <ChevronRight className="h-3.5 w-3.5" aria-hidden="true" />
              </Button>
            </div>
          </div>
        </div>
      ) : null}
    </div>
  );
}
