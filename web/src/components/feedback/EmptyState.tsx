import type { ReactNode } from 'react';
import { cn } from '../ui/cn';

export interface EmptyStateProps {
  title: string;
  description?: string;
  eyebrow?: string;
  icon?: ReactNode;
  action?: ReactNode;
  className?: string;
}

/**
 * Minimalist archival empty state used across tables, timelines, and search views.
 */
export function EmptyState({
  title,
  description,
  eyebrow,
  icon,
  action,
  className,
}: EmptyStateProps) {
  return (
    <div
      className={cn(
        'flex flex-col items-center justify-center rounded-[2px] border border-rule-hairline bg-ivory px-6 py-12 text-center',
        className,
      )}
    >
      {icon ? (
        <div
          aria-hidden="true"
          className="mb-3 flex h-10 w-10 items-center justify-center rounded-[2px] border border-rule-hairline bg-vellum text-ink-secondary"
        >
          {icon}
        </div>
      ) : null}

      {eyebrow ? (
        <p className="font-mono text-[10px] font-semibold uppercase tracking-[0.14em] text-ink-muted">
          {eyebrow}
        </p>
      ) : null}

      <h3 className="mt-1 font-serif text-2xl leading-tight text-ink-primary">{title}</h3>

      {description ? (
        <p className="mt-1.5 max-w-md font-sans text-sm text-ink-secondary">{description}</p>
      ) : null}

      {action ? <div className="mt-5 flex items-center justify-center gap-2">{action}</div> : null}
    </div>
  );
}
