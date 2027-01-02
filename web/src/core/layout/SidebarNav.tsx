import { Link, useLocation } from 'react-router';
import { X } from 'lucide-react';
import { twMerge } from 'tailwind-merge';
import { usePointInTime, withPreservedAsOf } from '@/core/context/PointInTimeContext';
import {
  PLATFORM_ROADMAP_ITEMS,
  SIDEBAR_CHAPTERS,
  type NavChapter,
} from './navConfig';

function isChapterActive(pathname: string, chapter: NavChapter): boolean {
  return chapter.matchPrefixes.some(
    (prefix) => pathname === prefix || pathname.startsWith(`${prefix}/`),
  );
}

export interface SidebarMastheadProps {
  onNavigate?: () => void;
  onCloseMobile?: () => void;
  className?: string;
}

export function SidebarMasthead({
  onNavigate,
  onCloseMobile,
  className = '',
}: SidebarMastheadProps) {
  const { asOfDate } = usePointInTime();

  return (
    <div
      data-testid="sidebar-masthead"
      className={twMerge(
        'flex min-h-[84px] items-center justify-between gap-3 border-b border-rule-strong/30 bg-vellum px-6 text-ink-primary',
        onCloseMobile ? 'pr-4' : '',
        className,
      )}
    >
      <Link
        to={withPreservedAsOf('/universe', asOfDate)}
        onClick={onNavigate}
        className="group inline-flex min-w-0 items-center py-2 focus:outline-none focus-visible:ring-1 focus-visible:ring-ink-primary"
      >
        <span className="block -translate-y-[1px] whitespace-nowrap font-serif text-[2.25rem] leading-[0.95] tracking-[-0.025em] text-ink-primary transition-opacity group-hover:opacity-80 lg:text-[2.6rem]">
          Dilligence.
        </span>
      </Link>

      {onCloseMobile ? (
        <button
          type="button"
          onClick={onCloseMobile}
          aria-label="Close navigation menu"
          className="shrink-0 p-1 text-ink-secondary hover:text-ink-primary lg:hidden"
        >
          <X className="h-4 w-4" />
        </button>
      ) : null}
    </div>
  );
}

export interface SidebarNavigationBodyProps {
  onNavigate?: () => void;
  className?: string;
}

export function SidebarNavigationBody({
  onNavigate,
  className = '',
}: SidebarNavigationBodyProps) {
  const location = useLocation();
  const { asOfDate } = usePointInTime();

  return (
    <nav
      aria-label="Security Master sections"
      className={twMerge('flex-1 overflow-y-auto', className)}
    >
      <ul className="m-0 list-none p-0">
        {SIDEBAR_CHAPTERS.map((chapter) => {
          const active = isChapterActive(location.pathname, chapter);
          const targetHref = withPreservedAsOf(chapter.to, asOfDate);

          return (
            <li key={chapter.to} className="border-b border-rule-hairline">
              <Link
                to={targetHref}
                onClick={onNavigate}
                aria-current={active ? 'page' : undefined}
                className={`relative flex items-baseline gap-3.5 px-6 py-4 transition-colors focus:outline-none focus-visible:bg-ivory ${
                  active
                    ? 'bg-ivory text-ink-primary'
                    : 'bg-vellum text-ink-primary/85 hover:bg-ivory/60 hover:text-ink-primary'
                }`}
              >
                {active ? (
                  <span
                    aria-hidden="true"
                    className="absolute inset-y-0 left-0 w-1 bg-vermilion"
                  />
                ) : null}
                <span className="font-mono text-[11px] tabular-nums-strict text-ink-muted">
                  {chapter.index}
                </span>
                <span className="font-serif text-[1.25rem] leading-tight tracking-[-0.01em]">
                  {chapter.label}
                </span>
              </Link>
            </li>
          );
        })}
      </ul>

      {/* Double Editorial Hairline Separator */}
      <div className="editorial-double-rule mx-0 my-5" aria-hidden="true" />

      {/* Platform Roadmap — Forthcoming Volumes */}
      <section aria-label="Platform Roadmap" className="px-6 pb-6">
        <p className="mb-3 font-serif text-[11px] italic uppercase tracking-[0.14em] text-ink-muted">
          Forthcoming Volumes
        </p>
        <ul className="m-0 list-none space-y-2.5 p-0">
          {PLATFORM_ROADMAP_ITEMS.map((item) => (
            <li key={item.label}>
              <span
                aria-disabled="true"
                title={item.description}
                className="flex cursor-not-allowed items-center justify-between text-[13px] text-ink-muted select-none"
              >
                <span>{item.label}</span>
                <span className="font-mono text-[9px] uppercase tracking-[0.1em] text-ink-muted/70">
                  Soon
                </span>
              </span>
            </li>
          ))}
        </ul>
      </section>
    </nav>
  );
}

export interface SidebarNavProps {
  onNavigate?: () => void;
  onCloseMobile?: () => void;
}

export function SidebarNav({ onNavigate, onCloseMobile }: SidebarNavProps) {
  return (
    <aside
      aria-label="Primary navigation"
      className="flex h-full w-64 shrink-0 flex-col border-r border-rule-strong/30 bg-vellum text-ink-primary"
    >
      <SidebarMasthead onNavigate={onNavigate} onCloseMobile={onCloseMobile} />
      <SidebarNavigationBody onNavigate={onNavigate} />
    </aside>
  );
}
