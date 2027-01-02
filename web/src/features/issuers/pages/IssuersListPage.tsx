import { useCallback, useEffect, useMemo, useRef, type ReactNode } from 'react';
import { Link, useSearchParams } from 'react-router';
import type { ColumnDef, PaginationState } from '@tanstack/react-table';
import { ArrowUpRight } from 'lucide-react';
import {
  DataTable,
  EntityLinkChip,
  StatusBadge,
  TemporalRangeBadge,
  type DataTableExportColumn,
} from '@/components/data-display';
import { ProblemAlert } from '@/components/feedback';
import { Badge } from '@/components/ui';
import { usePointInTime, withPreservedAsOf } from '@/core/context/PointInTimeContext';
import { formatCount, normalizeUpperCode, padCik } from '@/core/utils/formatters';
import {
  DEFAULT_ISSUERS_PAGE_SIZE,
  isIssuerStatus,
  type IssuerStatus,
  type IssuerSummaryResponse,
} from '../api';
import {
  IssuerFiltersBar,
  type IssuerFiltersValue,
} from '../components/IssuerFiltersBar';
import { useIssuerSummaries } from '../queries';

const PAGE_SIZE_OPTIONS: ReadonlyArray<number> = [10, 25, 50, 100];

const ISSUER_DIRECTORY_EXPORT_COLUMNS: ReadonlyArray<
  DataTableExportColumn<IssuerSummaryResponse>
> = [
  { header: 'Issuer ID', accessor: (row) => row.issuer_id },
  { header: 'Legal Name', accessor: (row) => row.legal_name ?? '' },
  { header: 'Status', accessor: (row) => row.status },
  { header: 'CIK', accessor: (row) => (row.cik ? padCik(row.cik) : '') },
  { header: 'Country', accessor: (row) => row.country ?? '' },
  { header: 'History Valid From', accessor: (row) => row.history_valid_from ?? '' },
  {
    header: 'History Valid To',
    accessor: (row) =>
      row.history_valid_from ? (row.history_valid_to ?? 'Present') : '',
  },
  { header: 'Instrument Count', accessor: (row) => row.instrument_count },
];

function parsePositiveInt(raw: string | null, fallback: number): number {
  if (!raw || !/^\d+$/.test(raw.trim())) {
    return fallback;
  }
  const parsed = Number.parseInt(raw.trim(), 10);
  return Number.isSafeInteger(parsed) && parsed >= 1 ? parsed : fallback;
}

function parsePageSize(raw: string | null): number {
  const parsed = parsePositiveInt(raw, DEFAULT_ISSUERS_PAGE_SIZE);
  if (parsed > 500) {
    return 500;
  }
  return parsed;
}

export interface IssuersListPageProps {
  /** Optional header action slot (used by FE-06 for CurationGuard "New Issuer" drawer trigger). */
  headerActionsSlot?: ReactNode;
  /** Override search debounce delay (useful in tests). */
  searchDebounceMs?: number;
}

/**
 * Canonical Issuer Directory (`/issuers`) consuming `GET /api/v1/issuers/summaries`
 * with URL-synced filters (`q`, `status`, `country`, `page`, `limit`), global
 * Point-in-Time `as_of` propagation, and exact server-side pagination.
 */
export function IssuersListPage({
  headerActionsSlot,
  searchDebounceMs,
}: IssuersListPageProps = {}) {
  const [searchParams, setSearchParams] = useSearchParams();
  const { asOfDate, isHistorical } = usePointInTime();

  const q = searchParams.get('q') ?? '';
  const rawStatus = searchParams.get('status');
  const status: IssuerStatus | null = isIssuerStatus(rawStatus) ? rawStatus : null;
  const country = normalizeUpperCode(searchParams.get('country'));
  const page = parsePositiveInt(searchParams.get('page'), 1);
  const limit = parsePageSize(searchParams.get('limit'));

  const pageIndex = page - 1;
  const offset = pageIndex * limit;

  // Reset pagination to page 1 if the global Point-in-Time date changes while on a later page.
  const prevAsOfRef = useRef<string | null>(asOfDate);
  useEffect(() => {
    if (prevAsOfRef.current !== asOfDate) {
      prevAsOfRef.current = asOfDate;
      if (searchParams.has('page')) {
        setSearchParams(
          (prev) => {
            const next = new URLSearchParams(prev);
            next.delete('page');
            return next;
          },
          { replace: true },
        );
      }
    }
  }, [asOfDate, searchParams, setSearchParams]);

  const filters = useMemo(
    () => ({
      status,
      country: country.length > 0 ? country : null,
      q: q.trim().length > 0 ? q.trim() : null,
      asOf: asOfDate,
      limit,
      offset,
    }),
    [status, country, q, asOfDate, limit, offset],
  );

  const { data, isLoading, isFetching, error, refetch } = useIssuerSummaries(filters);

  const items = data?.items ?? [];
  const totalCount = data?.total ?? 0;

  const filterBarValue = useMemo<IssuerFiltersValue>(
    () => ({ q, status, country }),
    [q, status, country],
  );

  const handleFiltersChange = useCallback(
    (next: IssuerFiltersValue) => {
      setSearchParams(
        (prev) => {
          const updated = new URLSearchParams(prev);

          const trimmedQ = next.q.trim();
          if (trimmedQ.length > 0) {
            updated.set('q', trimmedQ);
          } else {
            updated.delete('q');
          }

          if (next.status) {
            updated.set('status', next.status);
          } else {
            updated.delete('status');
          }

          const normalizedCountry = normalizeUpperCode(next.country);
          if (normalizedCountry.length > 0) {
            updated.set('country', normalizedCountry);
          } else {
            updated.delete('country');
          }

          // Always reset to page 1 when filters change.
          updated.delete('page');
          return updated;
        },
        { replace: true },
      );
    },
    [setSearchParams],
  );

  const handlePaginationChange = useCallback(
    (next: PaginationState) => {
      setSearchParams(
        (prev) => {
          const updated = new URLSearchParams(prev);
          const nextPage = Math.max(1, next.pageIndex + 1);
          if (nextPage === 1) {
            updated.delete('page');
          } else {
            updated.set('page', String(nextPage));
          }

          if (next.pageSize === DEFAULT_ISSUERS_PAGE_SIZE) {
            updated.delete('limit');
          } else {
            updated.set('limit', String(next.pageSize));
          }

          return updated;
        },
        { replace: false },
      );
    },
    [setSearchParams],
  );

  const columns = useMemo<ColumnDef<IssuerSummaryResponse>[]>(
    () => [
      {
        id: 'legal_name',
        accessorKey: 'legal_name',
        header: 'Legal Name · Canonical ID',
        cell: ({ row }) => {
          const item = row.original;
          const isBareIssuer = item.legal_name === null || item.legal_name === undefined;

          return (
            <div className="flex flex-wrap items-center gap-2">
              <EntityLinkChip
                entityType="issuer"
                id={item.issuer_id}
                label={isBareIssuer ? 'Unnamed Issuer' : item.legal_name}
                asOfDate={asOfDate}
              />
              {isBareIssuer ? (
                <Badge
                  tone="muted"
                  variant="outline"
                  className="italic normal-case tracking-normal"
                  data-testid={`no-active-history-${item.issuer_id}`}
                >
                  No active history
                </Badge>
              ) : null}
            </div>
          );
        },
      },
      {
        accessorKey: 'status',
        header: 'Status',
        cell: ({ row }) => <StatusBadge kind="issuerStatus" value={row.original.status} />,
      },
      {
        accessorKey: 'cik',
        header: 'SEC CIK',
        cell: ({ row }) => {
          const padded = padCik(row.original.cik);
          return padded ? (
            <span className="font-mono text-xs tabular-nums-strict text-ink-primary">
              {padded}
            </span>
          ) : (
            <span className="font-mono text-xs text-ink-muted">—</span>
          );
        },
      },
      {
        accessorKey: 'country',
        header: 'Country',
        cell: ({ row }) =>
          row.original.country ? (
            <span className="font-mono text-xs uppercase text-ink-primary">
              {row.original.country}
            </span>
          ) : (
            <span className="font-mono text-xs text-ink-muted">—</span>
          ),
      },
      {
        id: 'history_interval',
        accessorKey: 'history_valid_from',
        header: isHistorical ? 'PIT History Interval' : 'Active History Interval',
        cell: ({ row }) => {
          const { history_valid_from: validFrom, history_valid_to: validTo } = row.original;
          if (!validFrom) {
            return (
              <span className="font-sans text-xs italic text-ink-muted">
                No history interval
              </span>
            );
          }
          return (
            <TemporalRangeBadge
              validFrom={validFrom}
              validTo={validTo ?? null}
              asOfDate={asOfDate}
              variant="compact"
            />
          );
        },
      },
      {
        accessorKey: 'instrument_count',
        header: 'Instruments',
        cell: ({ row }) => (
          <div className="text-right font-mono text-xs tabular-nums-strict text-ink-primary">
            {formatCount(row.original.instrument_count)}
          </div>
        ),
      },
      {
        id: 'actions',
        header: '',
        enableSorting: false,
        cell: ({ row }) => (
          <div className="flex justify-end">
            <Link
              to={withPreservedAsOf(`/issuers/${encodeURIComponent(row.original.issuer_id)}`, asOfDate)}
              className="inline-flex items-center gap-1 rounded-[2px] border border-rule-hairline bg-vellum px-2 py-0.5 font-mono text-[11px] text-ink-primary transition-colors hover:border-ink-primary hover:bg-ivory"
            >
              Dossier
              <ArrowUpRight className="h-3 w-3" aria-hidden="true" />
            </Link>
          </div>
        ),
      },
    ],
    [asOfDate, isHistorical],
  );

  const rangeStart = totalCount === 0 ? 0 : offset + 1;
  const rangeEnd = Math.min(totalCount, offset + items.length);

  return (
    <article className="mx-auto max-w-6xl space-y-6">
      {/* Editorial Header */}
      <header className="border-b border-rule-strong pb-5">
        <div className="flex flex-wrap items-end justify-between gap-4">
          <div>
            <p className="font-mono text-[11px] uppercase tracking-[0.14em] text-ink-secondary">
              Chapter 02 · Security Master Registry
            </p>
            <h1 className="mt-1.5 font-serif text-[2.35rem] leading-[1.1] tracking-[-0.015em] text-ink-primary">
              Issuer Directory
            </h1>
            <p className="mt-2 max-w-2xl text-sm text-ink-secondary">
              Canonical corporate issuers with point-in-time legal name, SEC CIK, country of
              domicile, and issued instrument coverage.
            </p>
          </div>

          {headerActionsSlot ? (
            <div className="flex items-center gap-2">{headerActionsSlot}</div>
          ) : null}
        </div>
      </header>

      {/* Editorial KPI Context Strip */}
      <section
        aria-label="Issuer directory summary"
        className="grid grid-cols-1 divide-y divide-rule-hairline border-b border-rule-hairline sm:grid-cols-3 sm:divide-x sm:divide-y-0"
      >
        <div className="py-3.5 sm:pr-6">
          <p className="font-sans text-[10px] font-semibold uppercase tracking-[0.14em] text-ink-secondary">
            Matching Issuers
          </p>
          <div className="mt-1 flex items-baseline gap-2.5">
            <span
              data-testid="issuers-total-count"
              className="font-serif text-3xl leading-none tabular-nums-strict text-ink-primary"
            >
              {isLoading && !data ? '—' : formatCount(totalCount)}
            </span>
            <span className="font-mono text-[11px] tabular-nums-strict text-ink-muted">
              {totalCount > 0 && items.length > 0
                ? `Showing ${formatCount(rangeStart)}–${formatCount(rangeEnd)}`
                : isFetching
                  ? 'Updating…'
                  : '0 shown'}
            </span>
          </div>
        </div>

        <div className="py-3.5 sm:px-6">
          <p className="font-sans text-[10px] font-semibold uppercase tracking-[0.14em] text-ink-secondary">
            Temporal Horizon
          </p>
          <p
            data-testid="issuers-temporal-horizon"
            className={`mt-1.5 font-mono text-sm tabular-nums-strict ${
              isHistorical ? 'font-semibold text-vermilion' : 'text-ink-primary'
            }`}
          >
            {isHistorical && asOfDate ? `PIT ${asOfDate}` : 'Live · Present'}
          </p>
          <p className="mt-0.5 text-xs text-ink-muted">
            {isHistorical
              ? 'Displaying historical legal name & CIK active on as_of date'
              : 'Displaying currently open-ended issuer history intervals'}
          </p>
        </div>

        <div className="py-3.5 sm:pl-6">
          <p className="font-sans text-[10px] font-semibold uppercase tracking-[0.14em] text-ink-secondary">
            Page Window
          </p>
          <p className="mt-1.5 font-mono text-sm tabular-nums-strict text-ink-primary">
            Limit {limit} · Offset {formatCount(offset)}
          </p>
          <p className="mt-0.5 text-xs text-ink-muted">
            Snapshot-consistent server pagination
          </p>
        </div>
      </section>

      {/* Filters Bar */}
      <IssuerFiltersBar
        value={filterBarValue}
        onChange={handleFiltersChange}
        asOfDate={asOfDate}
        searchDebounceMs={searchDebounceMs}
      />

      {/* API Error Alert */}
      {error ? (
        <ProblemAlert
          error={error}
          title="Unable to load issuer directory"
          onRetry={() => void refetch()}
        />
      ) : null}

      {/* Server-Paginated Directory Grid */}
      <DataTable
        data={items}
        columns={columns}
        paginationMode="server"
        serverPagination={{
          totalCount,
          pageIndex,
          pageSize: limit,
          onPaginationChange: handlePaginationChange,
        }}
        pageSizeOptions={PAGE_SIZE_OPTIONS}
        isLoading={isLoading && !data}
        skeletonRows={8}
        enableExport
        exportFilename={asOfDate ? `dilligence-issuers-${asOfDate}` : 'dilligence-issuers'}
        exportColumns={ISSUER_DIRECTORY_EXPORT_COLUMNS}
        getRowId={(row) => row.issuer_id}
        emptyTitle="No matching issuers"
        emptyDescription={
          isHistorical && asOfDate
            ? `No issuers matched your filters with active history on ${asOfDate}.`
            : 'No issuers matched the current directory filters.'
        }
        caption="Canonical Security Master issuer directory"
      />
    </article>
  );
}

export default IssuersListPage;
