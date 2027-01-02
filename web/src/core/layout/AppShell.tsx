import { useEffect, useRef, useState, type ReactNode } from 'react';
import { Link, Outlet } from 'react-router';
import { X } from 'lucide-react';
import { useHealthStatusQuery } from '@/core/api/health';
import { usePointInTime, withPreservedAsOf } from '@/core/context/PointInTimeContext';
import {
  HealthStatusDrawer,
  type ServiceProbeSample,
} from './HealthStatusDrawer';
import { SIDEBAR_CHAPTERS } from './navConfig';
import {
  SidebarMasthead,
  SidebarNav,
  SidebarNavigationBody,
} from './SidebarNav';
import { TimeMachineBar } from './TimeMachineBar';

const MAX_PROBE_HISTORY = 24;

export interface AppShellProps {
  children?: ReactNode;
  /** Optional custom command palette renderer plugged in by FE-04. */
  renderCommandPalette?: (controls: { open: boolean; onClose: () => void }) => ReactNode;
  /** Override health polling interval (useful for tests). */
  healthPollIntervalMs?: number | false;
}

function QuickJumpPlaceholderModal({
  open,
  onClose,
}: {
  open: boolean;
  onClose: () => void;
}) {
  const { asOfDate } = usePointInTime();

  useEffect(() => {
    if (!open) {
      return;
    }
    function handleKeyDown(event: KeyboardEvent) {
      if (event.key === 'Escape') {
        onClose();
      }
    }
    window.addEventListener('keydown', handleKeyDown);
    return () => window.removeEventListener('keydown', handleKeyDown);
  }, [open, onClose]);

  if (!open) {
    return null;
  }

  return (
    <div className="fixed inset-0 z-50 flex items-start justify-center pt-20">
      <div
        aria-hidden="true"
        onClick={onClose}
        className="fixed inset-0 bg-ink-primary/20"
      />
      <div
        role="dialog"
        aria-modal="true"
        aria-label="Quick Jump Navigation"
        className="relative z-10 w-full max-w-lg border border-rule-strong bg-ivory text-ink-primary"
      >
        <div className="flex items-center justify-between border-b border-rule-hairline px-5 py-3.5">
          <div>
            <p className="font-sans text-[10px] font-medium uppercase tracking-[0.14em] text-ink-secondary">
              Quick Jump · ⌘K
            </p>
            <p className="mt-0.5 text-xs text-ink-muted">
              Full ticker, CIK &amp; identifier search arrives in FE-04. Jump to a section below:
            </p>
          </div>
          <button
            type="button"
            onClick={onClose}
            aria-label="Close Quick Jump"
            className="p-1 text-ink-secondary hover:text-ink-primary"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        <ul className="m-0 list-none divide-y divide-rule-hairline p-0">
          {SIDEBAR_CHAPTERS.map((chapter) => (
            <li key={chapter.to}>
              <Link
                to={withPreservedAsOf(chapter.to, asOfDate)}
                onClick={onClose}
                className="flex items-center justify-between px-5 py-3 text-sm transition-colors hover:bg-vellum"
              >
                <span className="flex items-baseline gap-3">
                  <span className="font-mono text-[11px] tabular-nums-strict text-ink-muted">
                    {chapter.index}
                  </span>
                  <span className="font-serif text-lg text-ink-primary">{chapter.label}</span>
                </span>
                <span className="font-mono text-[11px] text-ink-muted">{chapter.to}</span>
              </Link>
            </li>
          ))}
        </ul>
      </div>
    </div>
  );
}

export function AppShell({
  children,
  renderCommandPalette,
  healthPollIntervalMs,
}: AppShellProps) {
  const [isHealthDrawerOpen, setIsHealthDrawerOpen] = useState(false);
  const [isMobileMenuOpen, setIsMobileMenuOpen] = useState(false);
  const [isCommandPaletteOpen, setIsCommandPaletteOpen] = useState(false);
  const [probeHistory, setProbeHistory] = useState<
    Record<string, ReadonlyArray<ServiceProbeSample>>
  >({});

  const healthQuery = useHealthStatusQuery({ refetchIntervalMs: healthPollIntervalMs });
  const lastRecordedUpdatedAt = useRef<number>(0);

  // Record each completed real health probe into the rolling diagnostic trace
  useEffect(() => {
    const snapshot = healthQuery.data;
    if (!snapshot || healthQuery.dataUpdatedAt === 0) {
      return;
    }
    if (healthQuery.dataUpdatedAt === lastRecordedUpdatedAt.current) {
      return;
    }
    lastRecordedUpdatedAt.current = healthQuery.dataUpdatedAt;

    setProbeHistory((prev) => {
      const next: Record<string, ReadonlyArray<ServiceProbeSample>> = { ...prev };
      for (const [serviceKey, status] of Object.entries(snapshot.report.services)) {
        const existing = prev[serviceKey] ?? [];
        const updated = [
          ...existing,
          {
            ok: status.ok,
            latencyMs: status.latency_ms,
            probedAt: snapshot.probedAt,
          },
        ].slice(-MAX_PROBE_HISTORY);
        next[serviceKey] = updated;
      }
      return next;
    });
  }, [healthQuery.data, healthQuery.dataUpdatedAt]);

  // Global Cmd+K / Ctrl+K shortcut for Quick Jump
  useEffect(() => {
    function handleKeyDown(event: KeyboardEvent) {
      if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === 'k') {
        event.preventDefault();
        setIsCommandPaletteOpen((prev) => !prev);
      }
    }

    window.addEventListener('keydown', handleKeyDown);
    return () => window.removeEventListener('keydown', handleKeyDown);
  }, []);

  return (
    <div className="min-h-screen bg-vellum text-ink-primary">
      <a
        href="#main-workspace"
        className="sr-only focus:not-sr-only focus:fixed focus:left-4 focus:top-4 focus:z-50 focus:border focus:border-ink-primary focus:bg-ivory focus:px-3 focus:py-2 focus:text-xs focus:font-medium"
      >
        Skip to main content
      </a>

      {/* Mobile slide-over sidebar */}
      {isMobileMenuOpen ? (
        <div className="fixed inset-0 z-40 flex lg:hidden">
          <div
            aria-hidden="true"
            onClick={() => setIsMobileMenuOpen(false)}
            className="fixed inset-0 bg-ink-primary/20"
          />
          <div className="relative z-10 h-full">
            <SidebarNav
              onNavigate={() => setIsMobileMenuOpen(false)}
              onCloseMobile={() => setIsMobileMenuOpen(false)}
            />
          </div>
        </div>
      ) : null}

      {/*
        Shared 2x2 desktop grid couples the SidebarMasthead and TimeMachineBar
        into the exact same auto-sized header row so their bottom borders form
        one continuous horizontal hairline at every viewport width and mode.
      */}
      <div
        data-testid="app-shell-grid"
        className="grid min-h-screen grid-cols-1 grid-rows-[auto_1fr] lg:grid-cols-[16rem_minmax(0,1fr)]"
      >
        {/* Row 1, Col 1 (desktop): Editorial Masthead */}
        <SidebarMasthead className="hidden border-r border-rule-strong/30 lg:flex" />

        {/* Row 1, Col 2 (full width on <lg): Archival Top Bar */}
        <TimeMachineBar
          healthSnapshot={healthQuery.data}
          healthLoading={healthQuery.isLoading}
          healthError={healthQuery.error}
          isHealthDrawerOpen={isHealthDrawerOpen}
          onToggleHealthDrawer={() => setIsHealthDrawerOpen((prev) => !prev)}
          onOpenCommandPalette={() => setIsCommandPaletteOpen(true)}
          onOpenMobileMenu={() => setIsMobileMenuOpen(true)}
        />

        {/* Row 2, Col 1 (desktop): Sticky Editorial Sidebar Navigation */}
        <aside
          aria-label="Primary navigation"
          className="hidden border-r border-rule-strong/30 bg-vellum text-ink-primary lg:block"
        >
          <div className="sticky top-0 flex max-h-screen flex-col">
            <SidebarNavigationBody />
          </div>
        </aside>

        {/* Row 2, Col 2 (full width on <lg): Workspace Outlet */}
        <main
          id="main-workspace"
          className="min-w-0 bg-vellum px-6 py-8 sm:px-10"
        >
          {children ?? <Outlet />}
        </main>
      </div>

      {/* Slide-over Diagnostic Health Sheet */}
      <HealthStatusDrawer
        open={isHealthDrawerOpen}
        onClose={() => setIsHealthDrawerOpen(false)}
        snapshot={healthQuery.data}
        isLoading={healthQuery.isLoading}
        isFetching={healthQuery.isFetching}
        error={healthQuery.error}
        onRefresh={() => {
          void healthQuery.refetch();
        }}
        probeHistory={probeHistory}
      />

      {/* Quick Jump Command Palette slot (FE-04 drops in full search here) */}
      {renderCommandPalette ? (
        renderCommandPalette({
          open: isCommandPaletteOpen,
          onClose: () => setIsCommandPaletteOpen(false),
        })
      ) : (
        <QuickJumpPlaceholderModal
          open={isCommandPaletteOpen}
          onClose={() => setIsCommandPaletteOpen(false)}
        />
      )}
    </div>
  );
}
