import { lazy, Suspense } from 'react';
import { BrowserRouter, Link, Navigate, Route, Routes, useLocation } from 'react-router';
import { PointInTimeProvider, usePointInTime, withPreservedAsOf } from '@/core/context/PointInTimeContext';
import { AppShell } from '@/core/layout/AppShell';
import type { FeaturePlaceholderPageProps } from '@/core/layout/FeaturePlaceholderPage';
import { CommandPalette } from '@/features/search';

const LazyFeaturePlaceholderPage = lazy(
  () => import('@/core/layout/FeaturePlaceholderPage'),
);

function RouteLoadingFallback() {
  return (
    <div className="mx-auto max-w-5xl py-6">
      <p className="font-mono text-xs uppercase tracking-[0.12em] text-ink-muted">
        Loading workspace module…
      </p>
      <div className="mt-4 h-28 animate-pulse border border-rule-hairline bg-ivory" />
    </div>
  );
}

function LazyPlaceholderRoute(props: FeaturePlaceholderPageProps) {
  return (
    <Suspense fallback={<RouteLoadingFallback />}>
      <LazyFeaturePlaceholderPage {...props} />
    </Suspense>
  );
}

function RootRedirect() {
  const location = useLocation();
  return <Navigate to={`/universe${location.search}`} replace />;
}

function NotFoundPage() {
  const { asOfDate } = usePointInTime();
  return (
    <article className="mx-auto max-w-3xl border border-rule-hairline bg-ivory p-8">
      <p className="font-mono text-[11px] uppercase tracking-[0.14em] text-vermilion">
        404 · Uncatalogued Route
      </p>
      <h1 className="mt-2 font-serif text-3xl text-ink-primary">Page Not Found</h1>
      <p className="mt-2 text-sm text-ink-secondary">
        The requested archive route does not exist in the Security Master index.
      </p>
      <Link
        to={withPreservedAsOf('/universe', asOfDate)}
        className="mt-5 inline-flex items-center rounded-[3px] border border-ink-primary bg-vellum px-3.5 py-1.5 text-xs font-medium text-ink-primary hover:bg-ivory"
      >
        Return to Universe
      </Link>
    </article>
  );
}

export interface AppRoutesProps {
  /** Override health polling interval (used in tests). */
  healthPollIntervalMs?: number | false;
  /** Optional initial curation mode (used in tests). */
  defaultCurationEnabled?: boolean;
}

export function AppRoutes({
  healthPollIntervalMs,
  defaultCurationEnabled = false,
}: AppRoutesProps = {}) {
  return (
    <PointInTimeProvider defaultCurationEnabled={defaultCurationEnabled}>
      <Routes>
        <Route
          element={
            <AppShell
              healthPollIntervalMs={healthPollIntervalMs}
              renderCommandPalette={({ open, onClose }) => (
                <CommandPalette open={open} onClose={onClose} />
              )}
            />
          }
        >
          <Route index element={<RootRedirect />} />

          {/* 01 Universe */}
          <Route
            path="universe"
            element={
              <LazyPlaceholderRoute
                chapter="01"
                title="Point-in-Time Equity Universe"
                subtitle="Survivorship-bias-free universe construction, historical range audit, and two-date turnover diff lab."
                storyCode="FE-11"
                plannedTabs={['snapshot', 'range', 'diff']}
              />
            }
          />

          {/* 02 Issuers, Instruments & Listings */}
          <Route
            path="issuers"
            element={
              <LazyPlaceholderRoute
                chapter="02"
                title="Issuer Directory"
                subtitle="Browse, search, and curate canonical corporate issuers with full SCD2 legal name, CIK, and domicile history."
                storyCode="FE-05 / FE-06"
                supportsCuration
              />
            }
          />
          <Route
            path="issuers/:issuerId"
            element={
              <LazyPlaceholderRoute
                chapter="02"
                title="Issuer Dossier"
                subtitle="Point-in-time issuer overview, SCD2 history timeline, issued instruments, regulatory filings, and corporate actions."
                storyCode="FE-05 / FE-06"
                plannedTabs={['history', 'instruments', 'filings', 'corporate-actions']}
                supportsCuration
              />
            }
          />
          <Route
            path="instruments/:instrumentId"
            element={
              <LazyPlaceholderRoute
                chapter="02"
                title="Instrument Workbench"
                subtitle="Instrument hierarchy, primary designation, exchange listings, security identifiers (ISIN/CUSIP/FIGI), and lineage."
                storyCode="FE-07"
                plannedTabs={['listings', 'identifiers', 'lineage', 'corporate-actions']}
                supportsCuration
              />
            }
          />
          <Route
            path="listings/:listingId"
            element={
              <LazyPlaceholderRoute
                chapter="02"
                title="Exchange Listing Detail"
                subtitle="Venue listing lifecycle, temporal ticker transitions, venue identifiers (SEDOL/RIC/BBG), and delisting controls."
                storyCode="FE-08"
                plannedTabs={['tickers', 'identifiers', 'corporate-actions']}
                supportsCuration
              />
            }
          />

          {/* 03 Resolution */}
          <Route
            path="resolve"
            element={
              <LazyPlaceholderRoute
                chapter="03"
                title="Point-in-Time Resolution Studio"
                subtitle="Resolve tickers, multi-scheme identifiers, and SEC CIKs deterministically at any historical date—single or batch."
                storyCode="FE-09 / FE-10"
                plannedTabs={['single', 'batch']}
              />
            }
          />

          {/* 04 Lineage */}
          <Route
            path="lineage"
            element={
              <LazyPlaceholderRoute
                chapter="04"
                title="Corporate-Action Lineage Explorer"
                subtitle="Inspect multi-hop corporate-action lineage DAGs, cumulative split/spinoff ratios, and effective holdings simulations."
                storyCode="FE-12 / FE-13"
                supportsCuration
              />
            }
          />
          <Route
            path="lineage/:instrumentId"
            element={
              <LazyPlaceholderRoute
                chapter="04"
                title="Instrument Lineage Graph"
                subtitle="Topological predecessor/successor lineage DAG, path breakdown, and effective holdings simulator."
                storyCode="FE-12 / FE-13"
                supportsCuration
              />
            }
          />

          {/* 05 Filings */}
          <Route
            path="filings"
            element={
              <LazyPlaceholderRoute
                chapter="05"
                title="Regulatory Filings Archive"
                subtitle="Browse SEC filings with strict knowledge-time (available_at) point-in-time cutoffs and curation workflows."
                storyCode="FE-14"
                supportsCuration
              />
            }
          />
          <Route
            path="filings/:filingId"
            element={
              <LazyPlaceholderRoute
                chapter="05"
                title="Filing Record"
                subtitle="Detailed regulatory filing metadata, knowledge availability timestamp, and linked issuer dossier."
                storyCode="FE-14"
                supportsCuration
              />
            }
          />

          {/* 06 Corporate Actions */}
          <Route
            path="corporate-actions"
            element={
              <LazyPlaceholderRoute
                chapter="06"
                title="Corporate Actions Ledger"
                subtitle="Audit immutable corporate-action events, triage quarantined records, apply 12-type actions, and replay batches."
                storyCode="FE-15 / FE-16"
                plannedTabs={['ledger', 'apply', 'replay']}
                supportsCuration
              />
            }
          />

          <Route path="*" element={<NotFoundPage />} />
        </Route>
      </Routes>
    </PointInTimeProvider>
  );
}

export function App() {
  return (
    <BrowserRouter>
      <AppRoutes />
    </BrowserRouter>
  );
}
