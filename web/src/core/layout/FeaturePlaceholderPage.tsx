import { useParams } from 'react-router';
import { CurationGuard, usePointInTime } from '@/core/context/PointInTimeContext';

export interface FeaturePlaceholderPageProps {
  chapter: string;
  title: string;
  subtitle: string;
  storyCode: string;
  plannedTabs?: ReadonlyArray<string>;
  supportsCuration?: boolean;
}

export function FeaturePlaceholderPage({
  chapter,
  title,
  subtitle,
  storyCode,
  plannedTabs,
  supportsCuration = false,
}: FeaturePlaceholderPageProps) {
  const { asOfDate, isHistorical, curationEnabled } = usePointInTime();
  const params = useParams();
  const paramEntries = Object.entries(params).filter(
    (entry): entry is [string, string] => typeof entry[1] === 'string' && entry[1].length > 0,
  );

  return (
    <article className="mx-auto max-w-5xl">
      {/* Editorial Header */}
      <div className="border-b border-rule-strong pb-5">
        <div className="flex flex-wrap items-baseline justify-between gap-4">
          <div>
            <p className="font-mono text-[11px] uppercase tracking-[0.14em] text-ink-secondary">
              Chapter {chapter} · {storyCode}
            </p>
            <h1 className="mt-1.5 font-serif text-[2.35rem] leading-[1.1] tracking-[-0.015em] text-ink-primary">
              {title}
            </h1>
            <p className="mt-2 max-w-2xl text-sm text-ink-secondary">{subtitle}</p>
          </div>

          <div className="flex items-center gap-2">
            {supportsCuration ? (
              <CurationGuard
                mode="disable"
                disabledTooltip="Switch to Curate mode in the top bar to enable write workflows"
              >
                <button
                  type="button"
                  className="rounded-[3px] border border-cobalt bg-ivory px-3 py-1.5 text-xs font-medium text-cobalt transition-colors hover:bg-vellum"
                >
                  Curation Action ({storyCode})
                </button>
              </CurationGuard>
            ) : null}
          </div>
        </div>
      </div>

      {/* Active Session Context Strip */}
      <section
        aria-label="Active workspace context"
        className="grid grid-cols-1 divide-y divide-rule-hairline border-b border-rule-hairline sm:grid-cols-3 sm:divide-x sm:divide-y-0"
      >
        <div className="py-4 sm:pr-6">
          <p className="font-sans text-[10px] font-medium uppercase tracking-[0.14em] text-ink-secondary">
            Temporal Horizon
          </p>
          <p className="mt-1 font-mono text-sm tabular-nums-strict text-ink-primary">
            {isHistorical && asOfDate ? `PIT ${asOfDate}` : 'Live · Present'}
          </p>
        </div>

        <div className="py-4 sm:px-6">
          <p className="font-sans text-[10px] font-medium uppercase tracking-[0.14em] text-ink-secondary">
            Workspace Mode
          </p>
          <p
            className={`mt-1 font-mono text-sm ${
              curationEnabled ? 'text-cobalt' : 'text-ink-primary'
            }`}
          >
            {curationEnabled ? 'Curate (Read + Write)' : 'Research (Read-Only)'}
          </p>
        </div>

        <div className="py-4 sm:pl-6">
          <p className="font-sans text-[10px] font-medium uppercase tracking-[0.14em] text-ink-secondary">
            Route Scope
          </p>
          <p className="mt-1 font-mono text-xs tabular-nums-strict text-ink-secondary">
            {paramEntries.length > 0
              ? paramEntries.map(([key, val]) => `${key}=${val}`).join(' · ')
              : 'Collection Index'}
          </p>
        </div>
      </section>

      {/* Planned Feature Folio */}
      <section className="mt-8 border border-rule-hairline bg-ivory p-6">
        <p className="font-sans text-[10px] font-medium uppercase tracking-[0.14em] text-ink-secondary">
          Scheduled Workspace Module
        </p>
        <p className="mt-2 text-sm leading-relaxed text-ink-secondary">
          This canonical route is mounted in the persistent Helvetica Archive shell and synced to
          global Point-in-Time (<code className="font-mono text-ink-primary">?as_of</code>) and
          workspace mode state. Full domain functionality will be implemented in{' '}
          <span className="font-mono font-medium text-ink-primary">{storyCode}</span>.
        </p>

        {plannedTabs && plannedTabs.length > 0 ? (
          <div className="mt-5 border-t border-rule-hairline pt-4">
            <p className="font-sans text-[10px] font-medium uppercase tracking-[0.14em] text-ink-muted">
              Canonical Tabs
            </p>
            <div className="mt-2 flex flex-wrap gap-2">
              {plannedTabs.map((tab) => (
                <span
                  key={tab}
                  className="rounded-[2px] border border-rule-hairline bg-vellum px-2.5 py-1 font-mono text-[11px] text-ink-secondary"
                >
                  {tab}
                </span>
              ))}
            </div>
          </div>
        ) : null}
      </section>
    </article>
  );
}

export default FeaturePlaceholderPage;
