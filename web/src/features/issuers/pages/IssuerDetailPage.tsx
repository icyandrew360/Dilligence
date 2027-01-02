import { useCallback, useEffect, useMemo, useRef, useState, type ReactNode } from 'react';
import { Link, useParams, useSearchParams } from 'react-router';
import { ArrowLeft, Check, Copy } from 'lucide-react';
import { StatusBadge, TemporalRangeBadge } from '@/components/data-display';
import { ProblemAlert } from '@/components/feedback';
import {
  Badge,
  Skeleton,
  Tabs,
  TabsContent,
  TabsList,
  TabsTrigger,
} from '@/components/ui';
import { usePointInTime, withPreservedAsOf } from '@/core/context/PointInTimeContext';
import { formatUtcTimestamp, isDateInHalfOpenInterval } from '@/core/utils/dates';
import { formatCount, padCik, truncateUuid } from '@/core/utils/formatters';
import type { Issuer, IssuerHistory } from '../api';
import { IssuerHistoryTimeline } from '../components/IssuerHistoryTimeline';
import {
  useActiveIssuerHistory,
  useIssuer,
  useIssuerHistory,
} from '../queries';

export type IssuerDetailTab = 'history' | 'instruments' | 'filings' | 'corporate-actions';

const VALID_TABS: ReadonlyArray<IssuerDetailTab> = [
  'history',
  'instruments',
  'filings',
  'corporate-actions',
];

function parseIssuerDetailTab(raw: string | null): IssuerDetailTab {
  if (raw && (VALID_TABS as ReadonlyArray<string>).includes(raw)) {
    return raw as IssuerDetailTab;
  }
  return 'history';
}

export interface IssuerDetailSlotContext {
  issuer: Issuer;
  activeHistory: IssuerHistory | null;
  history: ReadonlyArray<IssuerHistory>;
  asOfDate: string | null;
}

export interface IssuerDetailPageProps {
  /** Optional header action slot (used by FE-06 for Edit Status / Curation workflows). */
  renderHeaderActions?: (ctx: IssuerDetailSlotContext) => ReactNode;
  /** Optional history tab action slot (used by FE-06 for Add/Transition/Close history). */
  renderHistoryActions?: (ctx: IssuerDetailSlotContext) => ReactNode;
  /** Declarative tab outlet for FE-07 (`IssuerInstrumentsTab`). */
  renderInstrumentsTab?: (ctx: IssuerDetailSlotContext) => ReactNode;
  /** Declarative tab outlet for FE-14 (`IssuerFilingsPanel`). */
  renderFilingsTab?: (ctx: IssuerDetailSlotContext) => ReactNode;
  /** Declarative tab outlet for FE-15 (`EntityCorporateActionHistory`). */
  renderCorporateActionsTab?: (ctx: IssuerDetailSlotContext) => ReactNode;
}

function PlannedTabOutlet({
  eyebrow,
  title,
  description,
  storyCode,
}: {
  eyebrow: string;
  title: string;
  description: string;
  storyCode: string;
}) {
  return (
    <section className="rounded-[2px] border border-rule-hairline bg-ivory p-6">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <p className="font-mono text-[10px] font-semibold uppercase tracking-[0.14em] text-ink-secondary">
          {eyebrow}
        </p>
        <Badge tone="muted" variant="outline">
          {storyCode}
        </Badge>
      </div>
      <h2 className="mt-2 font-serif text-2xl text-ink-primary">{title}</h2>
      <p className="mt-1.5 max-w-2xl text-sm leading-relaxed text-ink-secondary">
        {description}
      </p>
    </section>
  );
}

/**
 * Canonical Issuer Dossier (`/issuers/:issuerId`) displaying issuer metadata,
 * active/PIT legal identity, full SCD2 history timeline (`IssuerHistoryTimeline`),
 * and declarative tab outlets for Instruments (`FE-07`), Filings (`FE-14`),
 * and Corporate Actions (`FE-15`).
 */
export function IssuerDetailPage({
  renderHeaderActions,
  renderHistoryActions,
  renderInstrumentsTab,
  renderFilingsTab,
  renderCorporateActionsTab,
}: IssuerDetailPageProps = {}) {
  const { issuerId } = useParams<{ issuerId: string }>();
  const [searchParams, setSearchParams] = useSearchParams();
  const { asOfDate, isHistorical } = usePointInTime();

  const activeTab = parseIssuerDetailTab(searchParams.get('tab'));

  const [copiedId, setCopiedId] = useState(false);
  const copyTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);

  useEffect(() => {
    return () => {
      if (copyTimerRef.current !== null) {
        clearTimeout(copyTimerRef.current);
      }
    };
  }, []);

  const handleCopyIssuerId = useCallback(async () => {
    if (!issuerId) {
      return;
    }
    try {
      if (typeof navigator !== 'undefined' && navigator.clipboard?.writeText) {
        await navigator.clipboard.writeText(issuerId);
      }
      setCopiedId(true);
      if (copyTimerRef.current !== null) {
        clearTimeout(copyTimerRef.current);
      }
      copyTimerRef.current = setTimeout(() => setCopiedId(false), 1500);
    } catch {
      // Ignore clipboard failures in restricted environments.
    }
  }, [issuerId]);

  const handleTabChange = useCallback(
    (nextTab: string) => {
      const parsed = parseIssuerDetailTab(nextTab);
      setSearchParams(
        (prev) => {
          const updated = new URLSearchParams(prev);
          if (parsed === 'history') {
            updated.delete('tab');
          } else {
            updated.set('tab', parsed);
          }
          return updated;
        },
        { replace: false },
      );
    },
    [setSearchParams],
  );

  const issuerQuery = useIssuer(issuerId);
  const hasIssuer = Boolean(issuerQuery.data);
  const fullHistoryQuery = useIssuerHistory(issuerId, null, {
    enabled: hasIssuer,
  });
  const activeHistoryQuery = useActiveIssuerHistory(issuerId, {
    enabled: hasIssuer,
  });
  const pitHistoryQuery = useIssuerHistory(issuerId, asOfDate, {
    enabled: hasIssuer && isHistorical,
  });

  const issuer = issuerQuery.data;
  const fullHistory = useMemo(
    () => fullHistoryQuery.data ?? [],
    [fullHistoryQuery.data],
  );
  const activeHistory = activeHistoryQuery.data ?? null;
  const pitHistory = pitHistoryQuery.data;

  // Determine the history record to display in the overview header:
  // - In PIT mode: prefer server-returned `/history?as_of=...`, falling back to local interval match while fetching.
  // - In Live mode: use `/history/active` (null for bare or closed-history issuers).
  const displayHistory = useMemo<IssuerHistory | null>(() => {
    if (isHistorical && asOfDate) {
      if (pitHistory !== undefined) {
        return pitHistory[0] ?? null;
      }
      return (
        fullHistory.find((row) =>
          isDateInHalfOpenInterval(asOfDate, row.valid_from, row.valid_to),
        ) ?? null
      );
    }
    return activeHistory;
  }, [isHistorical, asOfDate, pitHistory, fullHistory, activeHistory]);

  const slotContext = useMemo<IssuerDetailSlotContext | null>(() => {
    if (!issuer) {
      return null;
    }
    return {
      issuer,
      activeHistory,
      history: fullHistory,
      asOfDate,
    };
  }, [issuer, activeHistory, fullHistory, asOfDate]);

  const directoryHref = withPreservedAsOf('/issuers', asOfDate);

  // Primary loading skeleton
  if (issuerQuery.isLoading) {
    return (
      <article className="mx-auto max-w-6xl space-y-6">
        <Link
          to={directoryHref}
          className="inline-flex items-center gap-1.5 font-mono text-xs text-ink-secondary hover:text-ink-primary"
        >
          <ArrowLeft className="h-3.5 w-3.5" aria-hidden="true" />
          Issuer Directory
        </Link>
        <div className="space-y-3 border-b border-rule-strong pb-5">
          <Skeleton className="h-3.5 w-40" />
          <Skeleton className="h-10 w-80" />
          <Skeleton className="h-4 w-64" />
        </div>
        <div className="grid grid-cols-1 gap-4 sm:grid-cols-4">
          <Skeleton className="h-16 w-full" />
          <Skeleton className="h-16 w-full" />
          <Skeleton className="h-16 w-full" />
          <Skeleton className="h-16 w-full" />
        </div>
      </article>
    );
  }

  // Primary issuer fetch error (e.g., 404 Not Found or 422 Invalid UUID)
  if (issuerQuery.error || !issuer) {
    return (
      <article className="mx-auto max-w-4xl space-y-5">
        <Link
          to={directoryHref}
          className="inline-flex items-center gap-1.5 font-mono text-xs text-ink-secondary hover:text-ink-primary"
        >
          <ArrowLeft className="h-3.5 w-3.5" aria-hidden="true" />
          Back to Issuer Directory
        </Link>
        <ProblemAlert
          error={issuerQuery.error ?? new Error('Issuer record could not be loaded.')}
          title="Unable to load issuer dossier"
          onRetry={() => void issuerQuery.refetch()}
        />
      </article>
    );
  }

  const isBareOrUnmatchedAtPit = displayHistory === null;
  const headingLegalName =
    displayHistory?.legal_name ??
    (isHistorical && activeHistory ? activeHistory.legal_name : 'Unnamed Issuer');

  const historyError =
    fullHistoryQuery.error ??
    (isHistorical ? pitHistoryQuery.error : activeHistoryQuery.error) ??
    null;

  return (
    <article className="mx-auto max-w-6xl space-y-6">
      {/* Breadcrumb Navigation */}
      <nav aria-label="Breadcrumb" className="flex items-center gap-2 font-mono text-xs">
        <Link
          to={directoryHref}
          className="inline-flex items-center gap-1.5 text-ink-secondary transition-colors hover:text-ink-primary"
        >
          <ArrowLeft className="h-3.5 w-3.5" aria-hidden="true" />
          Issuer Directory
        </Link>
        <span className="text-ink-muted">/</span>
        <span className="tabular-nums-strict text-ink-primary" title={issuer.issuer_id}>
          {truncateUuid(issuer.issuer_id, 8)}
        </span>
      </nav>

      {/* Editorial Dossier Header */}
      <header className="border-b border-rule-strong pb-5">
        <div className="flex flex-wrap items-start justify-between gap-4">
          <div className="min-w-0 flex-1">
            <div className="flex flex-wrap items-center gap-2">
              <p className="font-mono text-[11px] uppercase tracking-[0.14em] text-ink-secondary">
                Chapter 02 · Issuer Dossier
              </p>
              <StatusBadge kind="issuerStatus" value={issuer.status} />
              {isHistorical && asOfDate ? (
                <Badge tone="vermilion" variant="stamp" data-testid="issuer-detail-pit-stamp">
                  PIT {asOfDate}
                </Badge>
              ) : null}
            </div>

            <div className="mt-2 flex flex-wrap items-baseline gap-3">
              <h1 className="font-serif text-[2.35rem] leading-[1.08] tracking-[-0.015em] text-ink-primary">
                {headingLegalName}
              </h1>
              {isBareOrUnmatchedAtPit ? (
                <Badge
                  tone={isHistorical ? 'ochre' : 'muted'}
                  variant="outline"
                  className="italic normal-case tracking-normal"
                  data-testid="issuer-detail-no-history-badge"
                >
                  {isHistorical && asOfDate
                    ? `No history active on ${asOfDate}`
                    : 'No active history'}
                </Badge>
              ) : null}
            </div>

            {/* Canonical UUID & Copy button */}
            <div className="mt-2.5 flex flex-wrap items-center gap-2 font-mono text-xs text-ink-secondary">
              <span className="text-ink-muted">ISSUER ID</span>
              <span
                data-testid="issuer-detail-uuid"
                className="rounded-[2px] border border-rule-hairline bg-ivory px-2 py-0.5 tabular-nums-strict text-ink-primary"
              >
                {issuer.issuer_id}
              </span>
              <button
                type="button"
                onClick={() => void handleCopyIssuerId()}
                aria-label={
                  copiedId
                    ? `Copied issuer UUID ${issuer.issuer_id}`
                    : `Copy issuer UUID ${issuer.issuer_id}`
                }
                title={copiedId ? 'Copied' : `Copy ${issuer.issuer_id}`}
                className="inline-flex h-6 items-center gap-1 rounded-[2px] border border-rule-hairline bg-vellum px-2 text-[11px] text-ink-secondary transition-colors hover:border-ink-primary hover:text-ink-primary"
              >
                {copiedId ? (
                  <>
                    <Check className="h-3 w-3 text-teal" aria-hidden="true" />
                    Copied
                  </>
                ) : (
                  <>
                    <Copy className="h-3 w-3" aria-hidden="true" />
                    Copy
                  </>
                )}
              </button>
            </div>
          </div>

          {slotContext && renderHeaderActions ? (
            <div className="flex items-center gap-2">{renderHeaderActions(slotContext)}</div>
          ) : null}
        </div>
      </header>

      {/* Canonical Metadata Summary Strip */}
      <section
        aria-label="Issuer snapshot metadata"
        className="grid grid-cols-1 divide-y divide-rule-hairline border-b border-rule-hairline sm:grid-cols-2 lg:grid-cols-4 sm:divide-x sm:divide-y-0"
      >
        <div className="py-3.5 sm:pr-5">
          <p className="font-sans text-[10px] font-semibold uppercase tracking-[0.14em] text-ink-secondary">
            SEC CIK
          </p>
          <p
            data-testid="issuer-detail-cik"
            className="mt-1.5 font-mono text-base tabular-nums-strict text-ink-primary"
          >
            {displayHistory?.cik ? padCik(displayHistory.cik) : '—'}
          </p>
        </div>

        <div className="py-3.5 sm:px-5">
          <p className="font-sans text-[10px] font-semibold uppercase tracking-[0.14em] text-ink-secondary">
            Domicile (Country)
          </p>
          <p
            data-testid="issuer-detail-country"
            className="mt-1.5 font-mono text-base uppercase text-ink-primary"
          >
            {displayHistory?.country ?? '—'}
          </p>
        </div>

        <div className="py-3.5 sm:px-5">
          <p className="font-sans text-[10px] font-semibold uppercase tracking-[0.14em] text-ink-secondary">
            {isHistorical ? 'PIT Effective Interval' : 'Active Interval'}
          </p>
          <div className="mt-1.5">
            {displayHistory ? (
              <TemporalRangeBadge
                validFrom={displayHistory.valid_from}
                validTo={displayHistory.valid_to ?? null}
                asOfDate={asOfDate}
                variant={isHistorical ? 'active' : 'compact'}
              />
            ) : (
              <span className="font-sans text-xs italic text-ink-muted">
                {isHistorical && asOfDate
                  ? `None active on ${asOfDate}`
                  : 'No active history'}
              </span>
            )}
          </div>
        </div>

        <div className="py-3.5 sm:pl-5">
          <p className="font-sans text-[10px] font-semibold uppercase tracking-[0.14em] text-ink-secondary">
            Record Audit
          </p>
          <p className="mt-1.5 font-mono text-xs tabular-nums-strict text-ink-primary">
            {formatCount(fullHistory.length)}{' '}
            {fullHistory.length === 1 ? 'history version' : 'history versions'}
          </p>
          <p className="mt-0.5 font-mono text-[10px] tabular-nums-strict text-ink-muted">
            Updated {formatUtcTimestamp(issuer.updated_at)}
          </p>
        </div>
      </section>

      {/* Declarative Tabbed Workbench */}
      <Tabs value={activeTab} onValueChange={handleTabChange}>
        <TabsList aria-label="Issuer dossier sections">
          <TabsTrigger value="history">
            Temporal History
            <span className="rounded-[2px] border border-rule-hairline bg-vellum px-1.5 py-0.5 font-mono text-[10px] tabular-nums-strict text-ink-secondary">
              {fullHistoryQuery.isLoading ? '…' : fullHistory.length}
            </span>
          </TabsTrigger>
          <TabsTrigger value="instruments">Instruments</TabsTrigger>
          <TabsTrigger value="filings">Filings</TabsTrigger>
          <TabsTrigger value="corporate-actions">Corporate Actions</TabsTrigger>
        </TabsList>

        <TabsContent value="history">
          <IssuerHistoryTimeline
            history={fullHistory}
            activeHistory={activeHistory}
            pitHistory={isHistorical ? pitHistory : undefined}
            asOfDate={asOfDate}
            isLoading={
              fullHistoryQuery.isLoading ||
              (isHistorical && pitHistoryQuery.isLoading)
            }
            error={historyError}
            onRetry={() => {
              void fullHistoryQuery.refetch();
              void activeHistoryQuery.refetch();
              if (isHistorical) {
                void pitHistoryQuery.refetch();
              }
            }}
            actionsSlot={
              slotContext && renderHistoryActions
                ? renderHistoryActions(slotContext)
                : undefined
            }
            exportFilename={`dilligence-issuer-history-${truncateUuid(issuer.issuer_id, 8)}`}
          />
        </TabsContent>

        <TabsContent value="instruments">
          {slotContext && renderInstrumentsTab ? (
            renderInstrumentsTab(slotContext)
          ) : (
            <PlannedTabOutlet
              eyebrow="Instrument Workbench Outlet"
              title="Issued Financial Instruments"
              description="Displays all equity and debt instruments issued by this entity, primary-instrument designation, and instrument-level security identifiers (ISIN, CUSIP, FIGI Composite). Plugs into this outlet in FE-07."
              storyCode="FE-07"
            />
          )}
        </TabsContent>

        <TabsContent value="filings">
          {slotContext && renderFilingsTab ? (
            renderFilingsTab(slotContext)
          ) : (
            <PlannedTabOutlet
              eyebrow="Regulatory Filings Outlet"
              title="SEC Filings Archive"
              description="Browses regulatory filings for this issuer with strict knowledge-time (available_at) point-in-time cutoffs and curation workflows. Plugs into this outlet in FE-14."
              storyCode="FE-14"
            />
          )}
        </TabsContent>

        <TabsContent value="corporate-actions">
          {slotContext && renderCorporateActionsTab ? (
            renderCorporateActionsTab(slotContext)
          ) : (
            <PlannedTabOutlet
              eyebrow="Corporate Actions Outlet"
              title="Corporate Actions Ledger"
              description="Audits immutable corporate-action events impacting this issuer, including renames, mergers, spinoffs, and status updates. Plugs into this outlet in FE-15."
              storyCode="FE-15"
            />
          )}
        </TabsContent>
      </Tabs>
    </article>
  );
}

export default IssuerDetailPage;
