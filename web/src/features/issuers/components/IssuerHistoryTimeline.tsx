import { useMemo, useState, type ReactNode } from 'react';
import type { ColumnDef } from '@tanstack/react-table';
import {
  DataTable,
  TemporalIntervalBar,
  TemporalRangeBadge,
  type DataTableExportColumn,
  type TemporalIntervalItem,
} from '@/components/data-display';
import { EmptyState, ProblemAlert } from '@/components/feedback';
import { Badge } from '@/components/ui';
import { formatUtcTimestamp, isDateInHalfOpenInterval } from '@/core/utils/dates';
import { padCik, truncateUuid } from '@/core/utils/formatters';
import type { IssuerHistory } from '../api';

export interface IssuerHistoryTimelineProps {
  /** Full chronological history intervals (`GET /api/v1/issuers/{id}/history`). */
  history: ReadonlyArray<IssuerHistory>;
  /** Currently active (open-ended) history record, if any. */
  activeHistory?: IssuerHistory | null;
  /** Optional server-filtered PIT history rows (`GET /api/v1/issuers/{id}/history?as_of=...`). */
  pitHistory?: ReadonlyArray<IssuerHistory>;
  /** Active global Point-in-Time date (`YYYY-MM-DD`) or `null` in Live mode. */
  asOfDate?: string | null;
  /** Loading indicator for history queries. */
  isLoading?: boolean;
  /** Optional API error to surface via `ProblemAlert`. */
  error?: Error | null;
  /** Retry callback for `ProblemAlert`. */
  onRetry?: () => void;
  /** Optional curation action slot (used by FE-06 for Add/Transition/Close history). */
  actionsSlot?: ReactNode;
  /** Optional export filename suffix (e.g. issuer UUID prefix). */
  exportFilename?: string;
}

interface EnrichedHistoryRow extends IssuerHistory {
  isActive: boolean;
  isPitMatch: boolean;
}

const HISTORY_EXPORT_COLUMNS: ReadonlyArray<DataTableExportColumn<EnrichedHistoryRow>> = [
  { header: 'History ID', accessor: (row) => row.issuer_history_id },
  { header: 'Valid From', accessor: (row) => row.valid_from },
  { header: 'Valid To', accessor: (row) => row.valid_to ?? 'Present' },
  { header: 'Legal Name', accessor: (row) => row.legal_name },
  { header: 'CIK', accessor: (row) => (row.cik ? padCik(row.cik) : '') },
  { header: 'Country', accessor: (row) => row.country ?? '' },
  { header: 'Active', accessor: (row) => (row.isActive ? 'Yes' : 'No') },
  { header: 'Updated At', accessor: (row) => row.updated_at },
];

/**
 * Displays an issuer's complete SCD2 temporal history using both a horizontal
 * cartographic `TemporalIntervalBar` and a chronological `DataTable`, clearly
 * marking the active interval and highlighting any Point-in-Time `as_of` match.
 */
export function IssuerHistoryTimeline({
  history,
  activeHistory = null,
  pitHistory,
  asOfDate = null,
  isLoading = false,
  error = null,
  onRetry,
  actionsSlot,
  exportFilename = 'dilligence-issuer-history',
}: IssuerHistoryTimelineProps) {
  const [selectedHistoryId, setSelectedHistoryId] = useState<string | null>(null);

  const pitMatchIds = useMemo(() => {
    const ids = new Set<string>();
    if (!asOfDate) {
      return ids;
    }
    if (pitHistory && pitHistory.length > 0) {
      for (const row of pitHistory) {
        ids.add(row.issuer_history_id);
      }
      return ids;
    }
    for (const row of history) {
      if (isDateInHalfOpenInterval(asOfDate, row.valid_from, row.valid_to)) {
        ids.add(row.issuer_history_id);
      }
    }
    return ids;
  }, [asOfDate, history, pitHistory]);

  const chronologicalRows = useMemo<EnrichedHistoryRow[]>(() => {
    const sorted = [...history].sort((a, b) => {
      if (a.valid_from !== b.valid_from) {
        return a.valid_from < b.valid_from ? -1 : 1;
      }
      const aEnd = a.valid_to ?? '9999-12-31';
      const bEnd = b.valid_to ?? '9999-12-31';
      return aEnd < bEnd ? -1 : aEnd > bEnd ? 1 : 0;
    });

    return sorted.map((row) => {
      const isActive =
        activeHistory !== null
          ? row.issuer_history_id === activeHistory.issuer_history_id
          : row.valid_to === null || row.valid_to === undefined;
      const isPitMatch = pitMatchIds.has(row.issuer_history_id);
      return {
        ...row,
        isActive,
        isPitMatch,
      };
    });
  }, [history, activeHistory, pitMatchIds]);

  const timelineItems = useMemo<TemporalIntervalItem[]>(
    () =>
      chronologicalRows.map((row) => {
        const sublabelParts = [
          row.cik ? `CIK ${padCik(row.cik)}` : null,
          row.country ?? null,
        ].filter(Boolean);

        return {
          id: row.issuer_history_id,
          label: row.legal_name,
          sublabel: sublabelParts.length > 0 ? sublabelParts.join(' · ') : undefined,
          validFrom: row.valid_from,
          validTo: row.valid_to ?? null,
          tone: row.isPitMatch ? 'ochre' : row.isActive ? 'teal' : 'ink',
        };
      }),
    [chronologicalRows],
  );

  const columns = useMemo<ColumnDef<EnrichedHistoryRow>[]>(
    () => [
      {
        id: 'validity',
        accessorKey: 'valid_from',
        header: 'Validity [from, to)',
        cell: ({ row }) => {
          const item = row.original;
          return (
            <div className="flex flex-wrap items-center gap-1.5">
              <TemporalRangeBadge
                validFrom={item.valid_from}
                validTo={item.valid_to ?? null}
                asOfDate={asOfDate}
                variant={item.isPitMatch ? 'active' : 'compact'}
              />
              {item.isActive ? (
                <Badge
                  tone="teal"
                  variant="stamp"
                  data-testid={`history-active-badge-${item.issuer_history_id}`}
                >
                  Active
                </Badge>
              ) : null}
              {item.isPitMatch ? (
                <Badge
                  tone="vermilion"
                  variant="stamp"
                  data-testid={`history-pit-badge-${item.issuer_history_id}`}
                >
                  as_of Match
                </Badge>
              ) : null}
            </div>
          );
        },
      },
      {
        accessorKey: 'legal_name',
        header: 'Legal Name',
        cell: ({ row }) => (
          <span className="font-sans font-medium text-ink-primary">
            {row.original.legal_name}
          </span>
        ),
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
        header: 'Domicile',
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
        id: 'record_meta',
        accessorKey: 'updated_at',
        header: 'Record ID · Updated',
        cell: ({ row }) => (
          <div className="flex flex-col font-mono text-[11px] tabular-nums-strict">
            <span
              title={row.original.issuer_history_id}
              className="text-ink-primary"
            >
              {truncateUuid(row.original.issuer_history_id, 8)}
            </span>
            <span className="text-[10px] text-ink-muted">
              {formatUtcTimestamp(row.original.updated_at)}
            </span>
          </div>
        ),
      },
    ],
    [asOfDate],
  );

  if (error) {
    return (
      <ProblemAlert
        error={error}
        title="Unable to load issuer history"
        onRetry={onRetry}
      />
    );
  }

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <p className="font-sans text-[10px] font-semibold uppercase tracking-[0.14em] text-ink-secondary">
            SCD2 Legal Entity Timeline
          </p>
          <p className="mt-0.5 text-xs text-ink-secondary">
            Half-open validity intervals{' '}
            <code className="font-mono text-[11px] text-ink-primary">[valid_from, valid_to)</code>{' '}
            tracking legal name, SEC CIK, and country of domicile.
          </p>
        </div>

        {actionsSlot ? <div className="flex items-center gap-2">{actionsSlot}</div> : null}
      </div>

      {/* Visual Cartographic Interval Bar */}
      {!isLoading && chronologicalRows.length > 0 ? (
        <TemporalIntervalBar
          intervals={timelineItems}
          asOfDate={asOfDate}
          selectedId={selectedHistoryId}
          onSelectInterval={(interval) =>
            setSelectedHistoryId((prev) => (prev === interval.id ? null : interval.id))
          }
          label="Issuer history validity timeline"
        />
      ) : null}

      {/* Chronological History Table */}
      <DataTable
        data={chronologicalRows}
        columns={columns}
        isLoading={isLoading}
        skeletonRows={3}
        paginationMode={chronologicalRows.length > 25 ? 'client' : 'none'}
        enableExport={chronologicalRows.length > 0}
        exportFilename={exportFilename}
        exportColumns={HISTORY_EXPORT_COLUMNS}
        getRowId={(row) => row.issuer_history_id}
        onRowClick={(row) =>
          setSelectedHistoryId((prev) =>
            prev === row.issuer_history_id ? null : row.issuer_history_id,
          )
        }
        getRowClassName={(row) => {
          if (row.isPitMatch) {
            return 'bg-pit-wash/60 border-l-2 border-l-vermilion';
          }
          if (selectedHistoryId === row.issuer_history_id) {
            return 'bg-cobalt/8';
          }
          if (row.isActive) {
            return 'bg-ivory';
          }
          return undefined;
        }}
        emptyState={
          <EmptyState
            title="No temporal history recorded"
            description="This issuer is currently a bare record without any SCD2 legal name, CIK, or domicile intervals."
            className="border-0 bg-transparent py-10"
          />
        }
        caption="Chronological issuer history records"
      />
    </div>
  );
}
