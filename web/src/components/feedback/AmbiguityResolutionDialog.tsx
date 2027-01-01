/* eslint-disable react-refresh/only-export-components */
import type { components } from '@/core/api/generated/schema';
import {
  ApiProblemError,
  isApiProblemError,
  type ProblemDetail,
} from '@/core/api/problem';
import { padCik, truncateUuid } from '@/core/utils/formatters';
import { StatusBadge, type SecurityType } from '../data-display/StatusBadge';
import { TemporalRangeBadge } from '../data-display/TemporalRangeBadge';
import { Badge } from '../ui/Badge';
import { Button } from '../ui/Button';
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '../ui/Dialog';
import { cn } from '../ui/cn';

export type ResolvedSecurityMatch = components['schemas']['ResolvedSecurity'];
export type AmbiguityMatchCandidate = ResolvedSecurityMatch | Record<string, unknown>;

export interface AmbiguityResolutionDialogProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  /** RFC 9457 `409 ambiguous_resolution` error carrying `matches[]` and `detail`. */
  problem?: ApiProblemError | ProblemDetail | null;
  /** Explicit candidate list overriding `problem.matches`. */
  matches?: ReadonlyArray<AmbiguityMatchCandidate>;
  /** Invoked when the analyst selects a candidate to disambiguate the lookup. */
  onSelectMatch: (match: AmbiguityMatchCandidate, index: number) => void;
  /** Automatically close the dialog after invoking `onSelectMatch` (default `true`). */
  closeOnSelect?: boolean;
  title?: string;
  description?: string;
}

const VALID_SECURITY_TYPES = new Set<string>([
  'common_stock',
  'preferred_stock',
  'adr',
  'etf',
  'debt',
]);

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value);
}

export function isResolvedSecurityMatch(
  candidate: unknown,
): candidate is ResolvedSecurityMatch {
  return (
    isRecord(candidate) &&
    typeof candidate['issuer_id'] === 'string' &&
    typeof candidate['instrument_id'] === 'string' &&
    typeof candidate['matched_scheme'] === 'string' &&
    typeof candidate['matched_value'] === 'string'
  );
}

function getCandidateKey(candidate: AmbiguityMatchCandidate, index: number): string {
  if (isResolvedSecurityMatch(candidate)) {
    return `${candidate.listing_id ?? candidate.instrument_id}-${candidate.exchange ?? index}`;
  }
  return `candidate-${index}`;
}

/**
 * Interactive disambiguation modal for `409 ambiguous_resolution` responses.
 * Lists every matching candidate from `ProblemDetail.matches` so analysts can
 * deterministically choose the target venue/security.
 */
export function AmbiguityResolutionDialog({
  open,
  onOpenChange,
  problem,
  matches,
  onSelectMatch,
  closeOnSelect = true,
  title = 'Disambiguate Resolution Match',
  description,
}: AmbiguityResolutionDialogProps) {
  const normalizedProblem =
    problem && isApiProblemError(problem)
      ? problem
      : problem
        ? new ApiProblemError(problem)
        : null;

  const rawMatches = matches ?? normalizedProblem?.matches ?? [];
  const candidates: AmbiguityMatchCandidate[] = rawMatches.filter(isRecord);

  const resolvedDescription =
    description ??
    normalizedProblem?.detail ??
    'Multiple active securities matched your query. Select the intended candidate below to resolve deterministically.';

  const handleSelect = (candidate: AmbiguityMatchCandidate, index: number) => {
    onSelectMatch(candidate, index);
    if (closeOnSelect) {
      onOpenChange(false);
    }
  };

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-w-3xl">
        <DialogHeader className="border-l-[3px] border-l-vermilion pl-3">
          <div className="flex flex-wrap items-center gap-1.5">
            <Badge tone="vermilion" variant="stamp">
              409 CONFLICT
            </Badge>
            <Badge tone="outline" variant="outline">
              {normalizedProblem?.code ?? 'ambiguous_resolution'}
            </Badge>
            {normalizedProblem?.requestId ? (
              <span className="font-mono text-[10px] text-ink-muted">
                ID: {normalizedProblem.requestId}
              </span>
            ) : null}
          </div>
          <DialogTitle className="mt-1">{title}</DialogTitle>
          <DialogDescription>{resolvedDescription}</DialogDescription>
        </DialogHeader>

        <div className="mt-4">
          {candidates.length === 0 ? (
            <div className="rounded-[2px] border border-rule-hairline bg-vellum px-4 py-6 text-center font-mono text-xs text-ink-muted">
              No disambiguation candidates were included in this response.
            </div>
          ) : (
            <div
              role="list"
              aria-label="Matching resolution candidates"
              className="divide-y divide-rule-hairline rounded-[2px] border border-rule-hairline bg-ivory"
            >
              {candidates.map((candidate, index) => {
                if (isResolvedSecurityMatch(candidate)) {
                  const secType = VALID_SECURITY_TYPES.has(candidate.security_type)
                    ? (candidate.security_type as SecurityType)
                    : null;

                  return (
                    <div
                      key={getCandidateKey(candidate, index)}
                      role="listitem"
                      data-testid={`ambiguity-candidate-${index}`}
                      className={cn(
                        'flex flex-col gap-3 px-4 py-3.5 transition-colors hover:bg-vellum/60 sm:flex-row sm:items-center sm:justify-between',
                      )}
                    >
                      <div className="min-w-0 flex-1 space-y-1.5">
                        <div className="flex flex-wrap items-center gap-2">
                          {candidate.exchange ? (
                            <Badge tone="cobalt" variant="stamp">
                              {candidate.exchange}
                            </Badge>
                          ) : null}
                          <span className="font-mono text-sm font-semibold text-ink-primary">
                            {candidate.ticker ?? candidate.matched_value}
                          </span>
                          {candidate.currency ? (
                            <Badge tone="outline" variant="outline">
                              {candidate.currency}
                            </Badge>
                          ) : null}
                          {secType ? (
                            <StatusBadge kind="securityType" value={secType} />
                          ) : null}
                          {candidate.share_class ? (
                            <span className="font-mono text-[11px] text-ink-secondary">
                              Class {candidate.share_class}
                            </span>
                          ) : null}
                        </div>

                        <div className="flex flex-wrap items-baseline gap-x-3 gap-y-1 text-sm">
                          <span className="font-sans font-medium text-ink-primary">
                            {candidate.legal_name ?? 'Unnamed Issuer'}
                          </span>
                          {candidate.cik ? (
                            <span className="font-mono text-xs tabular-nums-strict text-ink-secondary">
                              CIK {padCik(candidate.cik)}
                            </span>
                          ) : null}
                          {candidate.country ? (
                            <span className="font-mono text-xs text-ink-muted">
                              {candidate.country}
                            </span>
                          ) : null}
                        </div>

                        <div className="flex flex-wrap items-center gap-2.5 text-[11px] text-ink-muted">
                          {candidate.valid_from ? (
                            <TemporalRangeBadge
                              validFrom={candidate.valid_from}
                              validTo={candidate.valid_to}
                              variant="compact"
                            />
                          ) : null}
                          <span className="font-mono tabular-nums-strict">
                            {candidate.matched_scheme}: {candidate.matched_value}
                          </span>
                          {candidate.listing_id ? (
                            <span
                              title={candidate.listing_id}
                              className="font-mono tabular-nums-strict"
                            >
                              listing {truncateUuid(candidate.listing_id)}
                            </span>
                          ) : null}
                          <span
                            title={candidate.instrument_id}
                            className="font-mono tabular-nums-strict"
                          >
                            inst {truncateUuid(candidate.instrument_id)}
                          </span>
                        </div>
                      </div>

                      <div className="shrink-0">
                        <Button
                          variant="primary"
                          size="sm"
                          onClick={() => handleSelect(candidate, index)}
                        >
                          Select{candidate.exchange ? ` ${candidate.exchange}` : ''}
                        </Button>
                      </div>
                    </div>
                  );
                }

                // Generic fallback rendering for non-ResolvedSecurity candidates.
                return (
                  <div
                    key={getCandidateKey(candidate, index)}
                    role="listitem"
                    data-testid={`ambiguity-candidate-${index}`}
                    className="flex items-center justify-between gap-3 px-4 py-3 hover:bg-vellum/60"
                  >
                    <pre className="min-w-0 flex-1 overflow-x-auto font-mono text-xs text-ink-primary">
                      {JSON.stringify(candidate)}
                    </pre>
                    <Button
                      variant="primary"
                      size="sm"
                      onClick={() => handleSelect(candidate, index)}
                    >
                      Select
                    </Button>
                  </div>
                );
              })}
            </div>
          )}
        </div>

        <DialogFooter>
          <Button variant="secondary" onClick={() => onOpenChange(false)}>
            Cancel
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
