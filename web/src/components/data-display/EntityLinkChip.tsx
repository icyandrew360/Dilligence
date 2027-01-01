/* eslint-disable react-refresh/only-export-components */
import { useCallback, useEffect, useRef, useState } from 'react';
import { Link, useInRouterContext, useLocation } from 'react-router';
import {
  Building2,
  Check,
  Copy,
  FileText,
  GitBranch,
  Globe,
  Layers,
  type LucideIcon,
} from 'lucide-react';
import { AS_OF_QUERY_PARAM, withPreservedAsOf } from '@/core/context/PointInTimeContext';
import { isValidIsoDate } from '@/core/utils/dates';
import { truncateUuid } from '@/core/utils/formatters';
import { cn } from '../ui/cn';

export type EntityLinkType = 'issuer' | 'instrument' | 'listing' | 'lineage' | 'filing';

const ENTITY_ROUTE_PREFIX: Record<EntityLinkType, string> = {
  issuer: '/issuers',
  instrument: '/instruments',
  listing: '/listings',
  lineage: '/lineage',
  filing: '/filings',
};

const ENTITY_ICONS: Record<EntityLinkType, LucideIcon> = {
  issuer: Building2,
  instrument: Layers,
  listing: Globe,
  lineage: GitBranch,
  filing: FileText,
};

const ENTITY_TYPE_LABELS: Record<EntityLinkType, string> = {
  issuer: 'Issuer',
  instrument: 'Instrument',
  listing: 'Listing',
  lineage: 'Lineage',
  filing: 'Filing',
};

export function getEntityRoute(entityType: EntityLinkType, id: string): string {
  return `${ENTITY_ROUTE_PREFIX[entityType]}/${encodeURIComponent(id)}`;
}

export interface EntityLinkChipProps {
  entityType: EntityLinkType;
  id: string;
  /** Human-readable display label (e.g. legal name, ticker, security type). Defaults to entity type label. */
  label?: string | null;
  /** Optional explicit `?as_of=` date to preserve; automatically reads URL `?as_of=` when inside React Router. */
  asOfDate?: string | null;
  /** Number of UUID characters displayed (default `8`). */
  uuidLength?: number;
  /** Show the 1-click Copy UUID button (default `true`). */
  copyable?: boolean;
  /** Optional callback fired after copying the UUID. */
  onCopy?: (id: string) => void;
  className?: string;
}

function RouterAwareEntityLink({
  to,
  explicitAsOf,
  className,
  children,
}: {
  to: string;
  explicitAsOf?: string | null;
  className: string;
  children: React.ReactNode;
}) {
  const location = useLocation();
  const urlAsOf = new URLSearchParams(location.search).get(AS_OF_QUERY_PARAM);
  const effectiveAsOf =
    explicitAsOf !== undefined
      ? explicitAsOf
      : urlAsOf && isValidIsoDate(urlAsOf)
        ? urlAsOf
        : null;

  return (
    <Link to={withPreservedAsOf(to, effectiveAsOf)} className={className}>
      {children}
    </Link>
  );
}

/**
 * Renders `[Icon] Label (8-char UUID)` with full-UUID tooltip, 1-click copy, and
 * canonical route navigation preserving any active Point-in-Time `?as_of=` date.
 */
export function EntityLinkChip({
  entityType,
  id,
  label,
  asOfDate,
  uuidLength = 8,
  copyable = true,
  onCopy,
  className,
}: EntityLinkChipProps) {
  const inRouter = useInRouterContext();
  const [copied, setCopied] = useState(false);
  const resetTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);

  useEffect(() => {
    return () => {
      if (resetTimerRef.current !== null) {
        clearTimeout(resetTimerRef.current);
      }
    };
  }, []);

  const handleCopy = useCallback(async () => {
    try {
      if (typeof navigator !== 'undefined' && navigator.clipboard?.writeText) {
        await navigator.clipboard.writeText(id);
      }
      setCopied(true);
      onCopy?.(id);
      if (resetTimerRef.current !== null) {
        clearTimeout(resetTimerRef.current);
      }
      resetTimerRef.current = setTimeout(() => {
        setCopied(false);
      }, 1500);
    } catch {
      // Ignore clipboard permission errors in restricted contexts.
    }
  }, [id, onCopy]);

  const Icon = ENTITY_ICONS[entityType];
  const displayLabel = label && label.trim().length > 0 ? label : ENTITY_TYPE_LABELS[entityType];
  const shortId = truncateUuid(id, uuidLength);
  const baseHref = getEntityRoute(entityType, id);

  const linkClassName =
    'inline-flex min-w-0 items-center gap-1.5 px-2 py-0.5 text-xs text-ink-primary transition-colors hover:text-cobalt focus-visible:outline-2 focus-visible:outline-ink-primary';

  const linkInner = (
    <>
      <Icon className="h-3.5 w-3.5 shrink-0 text-ink-secondary" aria-hidden="true" />
      <span className="truncate font-sans font-medium">{displayLabel}</span>
      <span
        title={id}
        data-testid="entity-chip-uuid"
        className="shrink-0 font-mono text-[11px] tabular-nums-strict text-ink-muted"
      >
        ({shortId})
      </span>
    </>
  );

  return (
    <span
      className={cn(
        'inline-flex max-w-full items-center divide-x divide-rule-hairline rounded-[3px] border border-rule-hairline bg-ivory transition-colors hover:border-ink-primary',
        className,
      )}
    >
      {inRouter ? (
        <RouterAwareEntityLink
          to={baseHref}
          explicitAsOf={asOfDate}
          className={linkClassName}
        >
          {linkInner}
        </RouterAwareEntityLink>
      ) : (
        <a href={withPreservedAsOf(baseHref, asOfDate ?? null)} className={linkClassName}>
          {linkInner}
        </a>
      )}

      {copyable ? (
        <button
          type="button"
          onClick={() => void handleCopy()}
          title={copied ? 'Copied UUID' : `Copy UUID: ${id}`}
          aria-label={copied ? `Copied ${id}` : `Copy full UUID ${id}`}
          className="inline-flex h-6 w-6 shrink-0 items-center justify-center text-ink-secondary transition-colors hover:bg-vellum hover:text-ink-primary focus-visible:outline-2 focus-visible:outline-ink-primary"
        >
          {copied ? (
            <Check className="h-3 w-3 text-teal" aria-hidden="true" />
          ) : (
            <Copy className="h-3 w-3" aria-hidden="true" />
          )}
        </button>
      ) : null}
    </span>
  );
}
