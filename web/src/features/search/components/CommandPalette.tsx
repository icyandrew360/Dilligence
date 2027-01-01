import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { useNavigate } from 'react-router';
import { ArrowRight, CornerDownLeft, Loader2, Search, X } from 'lucide-react';
import {
  Badge,
  EntityLinkChip,
  ProblemAlert,
  Skeleton,
  StatusBadge,
  type EntityLinkType,
  type ResolutionIdentifierType,
} from '@/components';
import { usePointInTime, withPreservedAsOf } from '@/core/context/PointInTimeContext';
import { SIDEBAR_CHAPTERS } from '@/core/layout/navConfig';
import { todayIsoDate } from '@/core/utils/dates';
import type { ResolvedSecurity, SearchIssuerResult } from '../api';
import { detectQueryKind, type DetectedQuery } from '../detectQueryKind';
import { SEARCH_DEBOUNCE_MS, useGlobalSearch } from '../queries';

const KNOWN_IDENTIFIER_SCHEMES = new Set<string>([
  'ISIN',
  'CUSIP',
  'FIGI_COMPOSITE',
  'SHARE_CLASS_FIGI',
  'SEDOL',
  'RIC',
  'BBG_TICKER',
  'FIGI_EXCHANGE',
]);

function isResolutionIdentifierType(value: string): value is ResolutionIdentifierType {
  return KNOWN_IDENTIFIER_SCHEMES.has(value);
}

const PREFIX_SHORTCUTS = [
  { prefix: 'cik:', example: 'cik:0000320193' },
  { prefix: 'isin:', example: 'isin:US0378331005' },
  { prefix: 'cusip:', example: 'cusip:037833100' },
  { prefix: 'ticker:', example: 'ticker:AAPL' },
] as const;

type PaletteGroupId = 'sections' | 'issuers' | 'tickers' | 'identifiers';

interface PaletteSectionItem {
  id: string;
  domId: string;
  group: 'sections';
  to: string;
  index: string;
  label: string;
}

interface PaletteIssuerItem {
  id: string;
  domId: string;
  group: 'issuers';
  to: string;
  issuer: SearchIssuerResult;
}

interface PaletteTickerItem {
  id: string;
  domId: string;
  group: 'tickers';
  to: string;
  entityType: EntityLinkType;
  entityId: string;
  security: ResolvedSecurity;
}

interface PaletteIdentifierItem {
  id: string;
  domId: string;
  group: 'identifiers';
  to: string;
  entityType: EntityLinkType;
  entityId: string;
  security: ResolvedSecurity;
}

type PaletteItem =
  | PaletteSectionItem
  | PaletteIssuerItem
  | PaletteTickerItem
  | PaletteIdentifierItem;

interface PaletteGroup {
  id: PaletteGroupId;
  label: string;
  items: ReadonlyArray<PaletteItem>;
}

function formatDetectedKindLabel(detected: DetectedQuery): string | null {
  if (detected.kind === 'empty') {
    return null;
  }
  if (detected.isExplicit && detected.explicitPrefix) {
    if (detected.kind === 'identifier' && detected.identifierSchemes[0]) {
      return `Exact · ${detected.identifierSchemes[0]}`;
    }
    return `Exact · ${detected.explicitPrefix.toUpperCase()}`;
  }
  switch (detected.kind) {
    case 'cik':
      return 'CIK';
    case 'identifier':
      return detected.identifierSchemes.join(' / ');
    case 'ticker':
      return 'Ticker';
    case 'issuer':
      return 'Issuer';
    default:
      return null;
  }
}

export interface CommandPaletteProps {
  open: boolean;
  onClose: () => void;
  /** Optional debounce override (useful in deterministic unit tests). */
  debounceMs?: number;
}

export function CommandPalette({
  open,
  onClose,
  debounceMs = SEARCH_DEBOUNCE_MS,
}: CommandPaletteProps) {
  const navigate = useNavigate();
  const { asOfDate, isHistorical } = usePointInTime();
  const inputRef = useRef<HTMLInputElement | null>(null);
  const itemRefs = useRef<Map<string, HTMLDivElement>>(new Map());

  const [rawQuery, setRawQuery] = useState('');
  const [activeIndex, setActiveIndex] = useState(0);

  // Reset search input & focus whenever opened
  useEffect(() => {
    if (!open) {
      return;
    }
    setRawQuery('');
    setActiveIndex(0);
    // Focus on next frame so the input is mounted
    const raf = window.requestAnimationFrame(() => {
      inputRef.current?.focus();
    });
    return () => window.cancelAnimationFrame(raf);
  }, [open]);

  // Close on Escape globally (keeps compatibility with window-level Escape events)
  useEffect(() => {
    if (!open) {
      return;
    }
    function handleWindowKeyDown(event: KeyboardEvent) {
      if (event.key === 'Escape') {
        event.preventDefault();
        onClose();
      }
    }
    window.addEventListener('keydown', handleWindowKeyDown);
    return () => window.removeEventListener('keydown', handleWindowKeyDown);
  }, [open, onClose]);

  const liveDetected = useMemo(() => detectQueryKind(rawQuery), [rawQuery]);
  const search = useGlobalSearch({
    rawQuery,
    asOfDate,
    enabled: open,
    debounceMs,
  });

  const hasQueryText = rawQuery.trim().length > 0;
  const effectiveAsOf = asOfDate ?? todayIsoDate();

  const groups = useMemo<ReadonlyArray<PaletteGroup>>(() => {
    if (!hasQueryText) {
      return [
        {
          id: 'sections',
          label: 'Archive Sections',
          items: SIDEBAR_CHAPTERS.map((chapter) => ({
            id: `section:${chapter.to}`,
            domId: `cmd-item-section-${chapter.index}`,
            group: 'sections' as const,
            to: chapter.to,
            index: chapter.index,
            label: chapter.label,
          })),
        },
      ];
    }

    const resultGroups: PaletteGroup[] = [];
    const results = search.data;
    if (!results) {
      return resultGroups;
    }

    if (results.issuers.length > 0) {
      resultGroups.push({
        id: 'issuers',
        label: 'Issuers',
        items: results.issuers.map((issuer, idx) => ({
          id: `issuer:${issuer.issuer_id}`,
          domId: `cmd-item-issuer-${idx}`,
          group: 'issuers' as const,
          to: `/issuers/${encodeURIComponent(issuer.issuer_id)}`,
          issuer,
        })),
      });
    }

    if (results.tickers.length > 0) {
      resultGroups.push({
        id: 'tickers',
        label: 'Listings & Tickers',
        items: results.tickers.map((security, idx) => {
          const entityType: EntityLinkType = security.listing_id ? 'listing' : 'instrument';
          const entityId = security.listing_id ?? security.instrument_id;
          const to = security.listing_id
            ? `/listings/${encodeURIComponent(security.listing_id)}`
            : `/instruments/${encodeURIComponent(security.instrument_id)}`;
          return {
            id: `ticker:${entityId}:${security.exchange ?? ''}:${security.ticker ?? ''}:${idx}`,
            domId: `cmd-item-ticker-${idx}`,
            group: 'tickers' as const,
            to,
            entityType,
            entityId,
            security,
          };
        }),
      });
    }

    if (results.identifiers.length > 0) {
      resultGroups.push({
        id: 'identifiers',
        label: 'Identifiers',
        items: results.identifiers.map((security, idx) => {
          const entityType: EntityLinkType = security.listing_id ? 'listing' : 'instrument';
          const entityId = security.listing_id ?? security.instrument_id;
          const to = security.listing_id
            ? `/listings/${encodeURIComponent(security.listing_id)}`
            : `/instruments/${encodeURIComponent(security.instrument_id)}`;
          return {
            id: `identifier:${security.matched_scheme}:${security.matched_value}:${entityId}:${idx}`,
            domId: `cmd-item-identifier-${idx}`,
            group: 'identifiers' as const,
            to,
            entityType,
            entityId,
            security,
          };
        }),
      });
    }

    return resultGroups;
  }, [hasQueryText, search.data]);

  const flatItems = useMemo<ReadonlyArray<PaletteItem>>(
    () => groups.flatMap((group) => group.items),
    [groups],
  );

  // Build an O(1) lookup from item id -> flat index
  const flatIndexById = useMemo(() => {
    const map = new Map<string, number>();
    flatItems.forEach((item, index) => {
      map.set(item.id, index);
    });
    return map;
  }, [flatItems]);

  // Clamp / reset activeIndex when result set changes
  const flatItemsSignature = useMemo(
    () => flatItems.map((item) => item.id).join('|'),
    [flatItems],
  );
  useEffect(() => {
    setActiveIndex(0);
  }, [flatItemsSignature]);

  // Keep keyboard-selected item scrolled into view when supported
  useEffect(() => {
    const active = flatItems[activeIndex];
    if (!active) {
      return;
    }
    const element = itemRefs.current.get(active.id);
    if (element && typeof element.scrollIntoView === 'function') {
      element.scrollIntoView({ block: 'nearest' });
    }
  }, [activeIndex, flatItems]);

  const selectItem = useCallback(
    (item: PaletteItem) => {
      const targetUrl = withPreservedAsOf(item.to, asOfDate);
      onClose();
      void navigate(targetUrl);
    },
    [asOfDate, navigate, onClose],
  );

  const handleInputKeyDown = useCallback(
    (event: React.KeyboardEvent<HTMLInputElement>) => {
      if (event.key === 'ArrowDown') {
        if (flatItems.length === 0) {
          return;
        }
        event.preventDefault();
        setActiveIndex((prev) => (prev + 1) % flatItems.length);
        return;
      }

      if (event.key === 'ArrowUp') {
        if (flatItems.length === 0) {
          return;
        }
        event.preventDefault();
        setActiveIndex((prev) => (prev - 1 + flatItems.length) % flatItems.length);
        return;
      }

      if (event.key === 'Home' && flatItems.length > 0) {
        event.preventDefault();
        setActiveIndex(0);
        return;
      }

      if (event.key === 'End' && flatItems.length > 0) {
        event.preventDefault();
        setActiveIndex(flatItems.length - 1);
        return;
      }

      if (event.key === 'Enter') {
        const activeItem = flatItems[activeIndex];
        if (activeItem) {
          event.preventDefault();
          selectItem(activeItem);
        }
      }
    },
    [activeIndex, flatItems, selectItem],
  );

  const applyPrefixShortcut = useCallback((prefix: string) => {
    setRawQuery(prefix);
    inputRef.current?.focus();
  }, []);

  if (!open) {
    return null;
  }

  const activeItem = flatItems[activeIndex];
  const detectedLabel = formatDetectedKindLabel(liveDetected);
  const isSearching = hasQueryText && (search.isDebouncing || search.isLoading || search.isFetching);
  const showEmptyResults =
    hasQueryText &&
    !search.isDebouncing &&
    !search.isLoading &&
    !search.isFetching &&
    search.detected.kind !== 'empty' &&
    flatItems.length === 0 &&
    !search.error;

  return (
    <div className="fixed inset-0 z-50 flex items-start justify-center px-4 pt-14 sm:pt-20">
      {/* Backdrop scrim */}
      <div
        aria-hidden="true"
        onClick={onClose}
        className="fixed inset-0 bg-ink-primary/20"
      />

      {/* Helvetica Archive Ivory Command Folio */}
      <div
        role="dialog"
        aria-modal="true"
        aria-label="Quick Jump Navigation"
        className="relative z-10 flex w-full max-w-2xl flex-col overflow-hidden rounded-[2px] border border-rule-strong bg-ivory text-ink-primary"
      >
        {/* Top Search Input Row */}
        <div className="flex items-center gap-3 border-b border-rule-hairline px-4 py-3">
          {isSearching ? (
            <Loader2
              className="h-4 w-4 shrink-0 animate-spin text-cobalt"
              aria-hidden="true"
            />
          ) : (
            <Search className="h-4 w-4 shrink-0 text-ink-secondary" aria-hidden="true" />
          )}

          <input
            ref={inputRef}
            type="text"
            role="combobox"
            aria-label="Search issuers, tickers, CIK, or identifiers"
            aria-expanded="true"
            aria-controls="command-palette-results"
            aria-activedescendant={activeItem?.domId}
            aria-autocomplete="list"
            autoComplete="off"
            spellCheck={false}
            value={rawQuery}
            onChange={(event) => setRawQuery(event.target.value)}
            onKeyDown={handleInputKeyDown}
            placeholder="Jump by ticker, ISIN, CUSIP, SEDOL, FIGI, CIK, or issuer name…"
            className="min-w-0 flex-1 bg-transparent font-sans text-sm text-ink-primary placeholder:text-ink-muted focus:outline-none"
          />

          {detectedLabel ? (
            <Badge
              tone={liveDetected.isExplicit ? 'cobalt' : 'default'}
              variant={liveDetected.isExplicit ? 'outline' : 'subtle'}
              data-testid="command-palette-detected-kind"
            >
              {detectedLabel}
            </Badge>
          ) : null}

          {hasQueryText ? (
            <button
              type="button"
              onClick={() => {
                setRawQuery('');
                inputRef.current?.focus();
              }}
              aria-label="Clear search query"
              className="inline-flex h-6 w-6 shrink-0 items-center justify-center rounded-[2px] text-ink-secondary transition-colors hover:bg-vellum hover:text-ink-primary"
            >
              <X className="h-3.5 w-3.5" aria-hidden="true" />
            </button>
          ) : null}

          <button
            type="button"
            onClick={onClose}
            aria-label="Close Quick Jump"
            className="inline-flex h-7 items-center rounded-[2px] border border-rule-hairline bg-vellum px-2 font-mono text-[10px] uppercase tracking-[0.08em] text-ink-secondary transition-colors hover:border-ink-primary hover:text-ink-primary"
          >
            Esc
          </button>
        </div>

        {/* Point-in-Time Context & Prefix Overrides Strip */}
        <div
          className={`flex flex-wrap items-center justify-between gap-2 border-b border-rule-hairline px-4 py-2 ${
            isHistorical ? 'bg-pit-wash' : 'bg-vellum'
          }`}
        >
          <div className="flex items-center gap-2">
            {isHistorical && asOfDate ? (
              <Badge tone="vermilion" variant="stamp" data-testid="command-palette-pit-badge">
                PIT ARCHIVE: {asOfDate}
              </Badge>
            ) : (
              <span
                data-testid="command-palette-pit-badge"
                className="inline-flex items-center gap-1.5 font-mono text-[10px] uppercase tracking-[0.1em] tabular-nums-strict text-ink-secondary"
              >
                <span className="h-1.5 w-1.5 rounded-full bg-teal" aria-hidden="true" />
                Live · Resolve as of {effectiveAsOf}
              </span>
            )}
          </div>

          <div className="flex flex-wrap items-center gap-1.5">
            <span className="font-sans text-[10px] uppercase tracking-[0.1em] text-ink-muted">
              Prefix:
            </span>
            {PREFIX_SHORTCUTS.map((shortcut) => (
              <button
                key={shortcut.prefix}
                type="button"
                onClick={() => applyPrefixShortcut(shortcut.prefix)}
                title={`Target exact scheme (e.g. ${shortcut.example})`}
                className="rounded-[2px] border border-rule-hairline bg-ivory px-1.5 py-0.5 font-mono text-[10px] text-ink-secondary transition-colors hover:border-ink-primary hover:text-ink-primary"
              >
                {shortcut.prefix}
              </button>
            ))}
          </div>
        </div>

        {/* Results Region */}
        <div
          id="command-palette-results"
          role="listbox"
          aria-label="Quick jump results"
          className="max-h-[60vh] overflow-y-auto divide-y divide-rule-hairline"
        >
          {/* Loading Skeleton while first lookup for a query is pending */}
          {isSearching && flatItems.length === 0 ? (
            <div className="space-y-2.5 p-4" aria-live="polite" data-testid="command-palette-loading">
              <p className="font-mono text-[10px] uppercase tracking-[0.12em] text-ink-muted">
                Searching Security Master as of {effectiveAsOf}…
              </p>
              <Skeleton className="h-11 w-full" />
              <Skeleton className="h-11 w-full" />
              <Skeleton className="h-11 w-full" />
            </div>
          ) : null}

          {/* Non-404 Server / Network Error */}
          {hasQueryText && search.error && flatItems.length === 0 && !isSearching ? (
            <div className="p-4">
              <ProblemAlert error={search.error} title="Lookup Unavailable" />
            </div>
          ) : null}

          {/* Empty State for Unmatched Query */}
          {showEmptyResults ? (
            <div
              className="px-6 py-10 text-center"
              data-testid="command-palette-empty"
            >
              <p className="font-serif text-xl text-ink-primary">
                No matching records found
              </p>
              <p className="mt-1.5 font-sans text-xs text-ink-secondary">
                No issuer, listing ticker, or identifier matched{' '}
                <span className="font-mono text-ink-primary">“{search.debouncedQuery}”</span> as of{' '}
                <span className="font-mono tabular-nums-strict text-ink-primary">
                  {effectiveAsOf}
                </span>
                .
              </p>
              <p className="mt-3 font-mono text-[11px] text-ink-muted">
                Try an explicit prefix such as <span className="text-ink-secondary">cik:</span>,{' '}
                <span className="text-ink-secondary">isin:</span>,{' '}
                <span className="text-ink-secondary">cusip:</span>,{' '}
                <span className="text-ink-secondary">sedol:</span>, or{' '}
                <span className="text-ink-secondary">ticker:</span>.
              </p>
            </div>
          ) : null}

          {/* Explicit prefix entered with empty value prompt */}
          {hasQueryText &&
          liveDetected.isExplicit &&
          liveDetected.kind === 'empty' &&
          !isSearching ? (
            <div className="px-6 py-8 text-center">
              <p className="font-mono text-xs text-ink-secondary">
                Type a value after{' '}
                <span className="font-semibold text-ink-primary">
                  {liveDetected.explicitPrefix}:
                </span>{' '}
                to run an exact scheme lookup.
              </p>
            </div>
          ) : null}

          {/* Grouped Results */}
          {groups.map((group) => (
            <section
              key={group.id}
              aria-label={group.label}
              data-testid={`command-group-${group.id}`}
              className="bg-ivory"
            >
              <div className="flex items-center justify-between border-b border-rule-hairline bg-vellum/60 px-4 py-1.5">
                <h2 className="font-sans text-[10px] font-semibold uppercase tracking-[0.14em] text-ink-secondary">
                  {group.label}
                </h2>
                <span className="font-mono text-[10px] tabular-nums-strict text-ink-muted">
                  {group.items.length}
                </span>
              </div>

              <div className="divide-y divide-rule-hairline">
                {group.items.map((item) => {
                  const flatIndex = flatIndexById.get(item.id) ?? -1;
                  const isSelected = flatIndex === activeIndex;

                  return (
                    <div
                      key={item.id}
                      id={item.domId}
                      ref={(node) => {
                        if (node) {
                          itemRefs.current.set(item.id, node);
                        } else {
                          itemRefs.current.delete(item.id);
                        }
                      }}
                      role="option"
                      aria-selected={isSelected}
                      data-testid={`command-option-${item.group}`}
                      onMouseEnter={() => {
                        if (flatIndex >= 0) {
                          setActiveIndex(flatIndex);
                        }
                      }}
                      onClick={(event) => {
                        event.preventDefault();
                        selectItem(item);
                      }}
                      className={`flex cursor-pointer items-center justify-between gap-3 border-l-[3px] px-4 py-2.5 transition-colors ${
                        isSelected
                          ? 'border-l-vermilion bg-vellum'
                          : 'border-l-transparent bg-ivory hover:bg-vellum/70'
                      }`}
                    >
                      {item.group === 'sections' ? (
                        <>
                          <div className="flex items-baseline gap-3">
                            <span className="font-mono text-[11px] tabular-nums-strict text-ink-muted">
                              {item.index}
                            </span>
                            <span className="font-serif text-lg leading-tight text-ink-primary">
                              {item.label}
                            </span>
                          </div>
                          <div className="flex items-center gap-2">
                            <span className="font-mono text-[11px] text-ink-muted">
                              {item.to}
                            </span>
                            {isSelected ? (
                              <ArrowRight
                                className="h-3.5 w-3.5 text-vermilion"
                                aria-hidden="true"
                              />
                            ) : null}
                          </div>
                        </>
                      ) : null}

                      {item.group === 'issuers' ? (
                        <>
                          <div className="flex min-w-0 flex-1 flex-wrap items-center gap-2">
                            <EntityLinkChip
                              entityType="issuer"
                              id={item.issuer.issuer_id}
                              label={item.issuer.legal_name ?? 'No active history'}
                              asOfDate={asOfDate}
                              copyable={false}
                            />
                            {item.issuer.cik ? (
                              <span className="font-mono text-[11px] tabular-nums-strict text-ink-secondary">
                                CIK {item.issuer.cik}
                              </span>
                            ) : null}
                            {item.issuer.country ? (
                              <Badge tone="outline" variant="outline">
                                {item.issuer.country}
                              </Badge>
                            ) : null}
                          </div>
                          <div className="flex shrink-0 items-center gap-2">
                            {item.issuer.instrument_count !== null ? (
                              <span className="hidden font-mono text-[11px] tabular-nums-strict text-ink-muted sm:inline">
                                {item.issuer.instrument_count}{' '}
                                {item.issuer.instrument_count === 1
                                  ? 'instrument'
                                  : 'instruments'}
                              </span>
                            ) : null}
                            {item.issuer.status ? (
                              <StatusBadge
                                kind="issuerStatus"
                                value={item.issuer.status}
                              />
                            ) : item.issuer.matchedVia === 'cik' ? (
                              <Badge tone="cobalt" variant="outline">
                                CIK Match
                              </Badge>
                            ) : null}
                          </div>
                        </>
                      ) : null}

                      {item.group === 'tickers' ? (
                        <>
                          <div className="flex min-w-0 flex-1 flex-wrap items-center gap-2">
                            <EntityLinkChip
                              entityType={item.entityType}
                              id={item.entityId}
                              label={item.security.ticker ?? item.security.matched_value}
                              asOfDate={asOfDate}
                              copyable={false}
                            />
                            {item.security.exchange ? (
                              <Badge tone="default" variant="outline">
                                {item.security.exchange}
                              </Badge>
                            ) : null}
                            {item.security.currency ? (
                              <span className="font-mono text-[11px] text-ink-muted">
                                {item.security.currency}
                              </span>
                            ) : null}
                            {item.security.legal_name ? (
                              <span className="truncate font-sans text-xs text-ink-secondary">
                                {item.security.legal_name}
                              </span>
                            ) : null}
                          </div>
                          <div className="flex shrink-0 items-center gap-2">
                            <StatusBadge
                              kind="securityType"
                              value={item.security.security_type}
                            />
                          </div>
                        </>
                      ) : null}

                      {item.group === 'identifiers' ? (
                        <>
                          <div className="flex min-w-0 flex-1 flex-wrap items-center gap-2">
                            <EntityLinkChip
                              entityType={item.entityType}
                              id={item.entityId}
                              label={
                                item.security.legal_name ??
                                item.security.ticker ??
                                item.security.matched_value
                              }
                              asOfDate={asOfDate}
                              copyable={false}
                            />
                            {isResolutionIdentifierType(item.security.matched_scheme) ? (
                              <StatusBadge
                                kind="identifierType"
                                value={item.security.matched_scheme}
                              />
                            ) : (
                              <Badge tone="cobalt" variant="outline">
                                {item.security.matched_scheme}
                              </Badge>
                            )}
                            <span className="font-mono text-[11px] tabular-nums-strict text-ink-primary">
                              {item.security.matched_value}
                            </span>
                            {item.security.exchange ? (
                              <Badge tone="default" variant="outline">
                                {item.security.exchange}
                              </Badge>
                            ) : null}
                          </div>
                          <div className="flex shrink-0 items-center gap-2">
                            <StatusBadge
                              kind="securityType"
                              value={item.security.security_type}
                            />
                          </div>
                        </>
                      ) : null}
                    </div>
                  );
                })}
              </div>
            </section>
          ))}
        </div>

        {/* Bottom Archival Keyboard Legend */}
        <div className="flex flex-wrap items-center justify-between gap-2 border-t border-rule-hairline bg-vellum px-4 py-2 font-mono text-[10px] text-ink-secondary">
          <div className="flex items-center gap-3">
            <span className="inline-flex items-center gap-1">
              <kbd className="rounded-[2px] border border-rule-hairline bg-ivory px-1 py-0.5 text-[10px] text-ink-primary">
                ↑↓
              </kbd>
              Navigate
            </span>
            <span className="inline-flex items-center gap-1">
              <kbd className="inline-flex items-center rounded-[2px] border border-rule-hairline bg-ivory px-1 py-0.5 text-[10px] text-ink-primary">
                <CornerDownLeft className="h-2.5 w-2.5" aria-hidden="true" />
              </kbd>
              Open
            </span>
            <span className="inline-flex items-center gap-1">
              <kbd className="rounded-[2px] border border-rule-hairline bg-ivory px-1 py-0.5 text-[10px] text-ink-primary">
                Esc
              </kbd>
              Close
            </span>
          </div>

          <span className="tabular-nums-strict text-ink-muted">
            {hasQueryText
              ? isSearching
                ? 'Searching…'
                : `${flatItems.length} ${flatItems.length === 1 ? 'match' : 'matches'}`
              : 'Universal Security Master Jump'}
          </span>
        </div>
      </div>
    </div>
  );
}
