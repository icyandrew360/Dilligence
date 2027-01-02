import { useEffect, useRef, useState } from 'react';
import { RotateCcw, Search, X } from 'lucide-react';
import { ISSUER_STATUS_META } from '@/components/data-display';
import { Badge, Button, Input } from '@/components/ui';
import { normalizeUpperCode } from '@/core/utils/formatters';
import { ISSUER_STATUSES, isIssuerStatus, type IssuerStatus } from '../api';

export interface IssuerFiltersValue {
  q: string;
  status: IssuerStatus | null;
  country: string;
}

export interface IssuerFiltersBarProps {
  value: IssuerFiltersValue;
  onChange: (next: IssuerFiltersValue) => void;
  /** Optional active global Point-in-Time date displayed as context. */
  asOfDate?: string | null;
  /** Debounce delay in ms for free-text search input (defaults to 200ms). */
  searchDebounceMs?: number;
  className?: string;
}

/**
 * URL-synced directory filter controls for `GET /api/v1/issuers/summaries`
 * covering free-text legal name / CIK search (`q`), issuer `status`, and ISO `country`.
 */
export function IssuerFiltersBar({
  value,
  onChange,
  asOfDate = null,
  searchDebounceMs = 200,
  className,
}: IssuerFiltersBarProps) {
  const [searchDraft, setSearchDraft] = useState(value.q);
  const [countryDraft, setCountryDraft] = useState(value.country);
  const searchTimerRef = useRef<number | null>(null);
  const latestValueRef = useRef(value);
  const latestOnChangeRef = useRef(onChange);

  useEffect(() => {
    latestValueRef.current = value;
  }, [value]);

  useEffect(() => {
    latestOnChangeRef.current = onChange;
  }, [onChange]);

  // Sync local drafts when URL search params change externally (e.g. Back/Forward or Reset).
  useEffect(() => {
    setSearchDraft(value.q);
  }, [value.q]);

  useEffect(() => {
    setCountryDraft(value.country);
  }, [value.country]);

  // Clear any pending debounce timer on unmount.
  useEffect(() => {
    return () => {
      if (searchTimerRef.current !== null) {
        window.clearTimeout(searchTimerRef.current);
      }
    };
  }, []);

  const cancelPendingSearch = () => {
    if (searchTimerRef.current !== null) {
      window.clearTimeout(searchTimerRef.current);
      searchTimerRef.current = null;
    }
  };

  const handleSearchChange = (nextRaw: string) => {
    setSearchDraft(nextRaw);
    cancelPendingSearch();

    const trimmed = nextRaw.trim();
    if (trimmed === latestValueRef.current.q.trim()) {
      return;
    }

    if (trimmed.length === 0 || searchDebounceMs <= 0) {
      latestOnChangeRef.current({ ...latestValueRef.current, q: trimmed });
      return;
    }

    searchTimerRef.current = window.setTimeout(() => {
      searchTimerRef.current = null;
      latestOnChangeRef.current({ ...latestValueRef.current, q: trimmed });
    }, searchDebounceMs);
  };

  const activeFilterCount =
    (value.q.trim().length > 0 ? 1 : 0) +
    (value.status !== null ? 1 : 0) +
    (value.country.trim().length > 0 ? 1 : 0);

  const commitCountry = (raw: string) => {
    cancelPendingSearch();
    const normalized = normalizeUpperCode(raw);
    setCountryDraft(normalized);
    if (normalized !== value.country) {
      onChange({ ...value, country: normalized });
    }
  };

  const handleResetAll = () => {
    cancelPendingSearch();
    setSearchDraft('');
    setCountryDraft('');
    onChange({ q: '', status: null, country: '' });
  };

  return (
    <section
      aria-label="Issuer directory filters"
      className={`rounded-[2px] border border-rule-hairline bg-ivory p-3.5 ${className ?? ''}`}
    >
      <div className="grid grid-cols-1 gap-3 md:grid-cols-12 md:items-end">
        {/* Free-text legal name or CIK search */}
        <div className="md:col-span-5">
          <label
            htmlFor="issuer-filter-q"
            className="mb-1 block font-sans text-[10px] font-semibold uppercase tracking-[0.12em] text-ink-secondary"
          >
            Legal Name or CIK
          </label>
          <div className="relative">
            <Search
              className="pointer-events-none absolute left-2.5 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-ink-muted"
              aria-hidden="true"
            />
            <Input
              id="issuer-filter-q"
              type="search"
              value={searchDraft}
              onChange={(event) => handleSearchChange(event.target.value)}
              onKeyDown={(event) => {
                if (event.key === 'Enter') {
                  event.preventDefault();
                  cancelPendingSearch();
                  const trimmed = searchDraft.trim();
                  if (trimmed !== value.q.trim()) {
                    onChange({ ...value, q: trimmed });
                  }
                }
              }}
              placeholder="Search legal name or SEC CIK…"
              className="pl-8 pr-8"
            />
            {searchDraft.length > 0 ? (
              <button
                type="button"
                aria-label="Clear search query"
                onClick={() => {
                  cancelPendingSearch();
                  setSearchDraft('');
                  onChange({ ...value, q: '' });
                }}
                className="absolute right-2 top-1/2 -translate-y-1/2 rounded-[2px] p-0.5 text-ink-muted hover:text-ink-primary"
              >
                <X className="h-3.5 w-3.5" aria-hidden="true" />
              </button>
            ) : null}
          </div>
        </div>

        {/* Issuer status select */}
        <div className="md:col-span-3">
          <label
            htmlFor="issuer-filter-status"
            className="mb-1 block font-sans text-[10px] font-semibold uppercase tracking-[0.12em] text-ink-secondary"
          >
            Issuer Status
          </label>
          <select
            id="issuer-filter-status"
            aria-label="Issuer status"
            value={value.status ?? ''}
            onChange={(event) => {
              const raw = event.target.value;
              onChange({
                ...value,
                status: isIssuerStatus(raw) ? raw : null,
              });
            }}
            className="flex h-8 w-full rounded-[3px] border border-rule-hairline bg-ivory px-2.5 py-1 font-sans text-sm text-ink-primary transition-colors focus:border-ink-primary focus:outline-none focus:ring-1 focus:ring-ink-primary"
          >
            <option value="">All statuses</option>
            {ISSUER_STATUSES.map((statusOption) => (
              <option key={statusOption} value={statusOption}>
                {ISSUER_STATUS_META[statusOption].label}
              </option>
            ))}
          </select>
        </div>

        {/* ISO country filter */}
        <div className="md:col-span-2">
          <label
            htmlFor="issuer-filter-country"
            className="mb-1 block font-sans text-[10px] font-semibold uppercase tracking-[0.12em] text-ink-secondary"
          >
            Domicile (ISO)
          </label>
          <Input
            id="issuer-filter-country"
            type="text"
            value={countryDraft}
            onChange={(event) => {
              const nextVal = event.target.value.toUpperCase();
              setCountryDraft(nextVal);
              const trimmed = nextVal.trim();
              if (trimmed.length === 0 || trimmed.length >= 2) {
                if (trimmed !== value.country) {
                  onChange({ ...value, country: trimmed });
                }
              }
            }}
            onBlur={() => commitCountry(countryDraft)}
            onKeyDown={(event) => {
              if (event.key === 'Enter') {
                event.preventDefault();
                commitCountry(countryDraft);
              }
            }}
            placeholder="e.g. US"
            maxLength={3}
            monospace
            className="uppercase"
          />
        </div>

        {/* Reset controls */}
        <div className="flex items-center justify-end gap-2 md:col-span-2">
          <Button
            type="button"
            variant="secondary"
            size="sm"
            onClick={handleResetAll}
            disabled={activeFilterCount === 0}
            className="w-full md:w-auto"
          >
            <RotateCcw className="h-3.5 w-3.5" aria-hidden="true" />
            Clear{activeFilterCount > 0 ? ` (${activeFilterCount})` : ''}
          </Button>
        </div>
      </div>

      {/* Active filter / PIT context strip */}
      {activeFilterCount > 0 ? (
        <div className="mt-3 flex flex-wrap items-center gap-2 border-t border-rule-hairline pt-2.5">
          <span className="font-sans text-[10px] font-semibold uppercase tracking-[0.12em] text-ink-muted">
            Active Filters
          </span>
          {asOfDate ? (
            <Badge tone="ochre" variant="stamp" data-testid="issuer-filters-pit-badge">
              as_of: {asOfDate}
            </Badge>
          ) : null}
          {value.status ? (
            <Badge tone="cobalt" variant="subtle">
              status: {ISSUER_STATUS_META[value.status].label}
            </Badge>
          ) : null}
          {value.country ? (
            <Badge tone="default" variant="outline">
              country: {value.country}
            </Badge>
          ) : null}
          {value.q ? (
            <Badge tone="default" variant="outline">
              query: &ldquo;{value.q}&rdquo;
            </Badge>
          ) : null}
        </div>
      ) : null}
    </section>
  );
}
