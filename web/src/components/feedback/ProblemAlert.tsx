/* eslint-disable react-refresh/only-export-components */
import { useCallback, useEffect, useRef, useState } from 'react';
import type { FieldPath, FieldValues, UseFormSetError } from 'react-hook-form';
import { AlertTriangle, Check, Copy, RefreshCw, X } from 'lucide-react';
import {
  ApiProblemError,
  isApiProblemError,
  type ProblemDetail,
  type ValidationErrorItem,
} from '@/core/api/problem';
import { Badge } from '../ui/Badge';
import { Button } from '../ui/Button';
import { cn } from '../ui/cn';

export interface ProblemAlertProps {
  error: ApiProblemError | ProblemDetail | Error | null | undefined;
  /** Optional custom heading overriding `problem.title`. */
  title?: string;
  /** Optional retry callback (e.g. for transient 503/504 errors). */
  onRetry?: () => void;
  /** Optional dismiss callback. */
  onDismiss?: () => void;
  /** Optional callback triggered when the error is `409 ambiguous_resolution`. */
  onResolveAmbiguity?: (problem: ApiProblemError) => void;
  className?: string;
}

function isProblemDetailLike(value: unknown): value is ProblemDetail {
  return (
    typeof value === 'object' &&
    value !== null &&
    'status' in value &&
    'code' in value &&
    'detail' in value &&
    'title' in value
  );
}

function normalizeToProblem(
  error: ApiProblemError | ProblemDetail | Error,
): ApiProblemError | null {
  if (isApiProblemError(error)) {
    return error;
  }
  if (isProblemDetailLike(error)) {
    return new ApiProblemError(error);
  }
  return null;
}

function formatValidationPath(loc: ReadonlyArray<string | number>): string {
  const cleaned = loc.filter((segment, idx) => !(idx === 0 && (segment === 'body' || segment === 'query')));
  return cleaned.length > 0 ? cleaned.join('.') : 'request';
}

/**
 * Map RFC 9457 `422` validation `errors[]` directly onto React Hook Form fields.
 * Returns the number of field errors mapped.
 */
export function applyProblemValidationErrors<TFieldValues extends FieldValues>(
  error: unknown,
  setError: UseFormSetError<TFieldValues>,
  allowedFields?: ReadonlySet<string>,
): number {
  if (!isApiProblemError(error) || !error.errors || error.errors.length === 0) {
    return 0;
  }

  let mapped = 0;
  for (const item of error.errors) {
    const fieldName = formatValidationPath(item.loc);
    if (fieldName === 'request') {
      continue;
    }
    if (allowedFields && !allowedFields.has(fieldName)) {
      continue;
    }
    setError(fieldName as FieldPath<TFieldValues>, {
      type: 'server',
      message: item.msg,
    });
    mapped += 1;
  }

  return mapped;
}

/**
 * Helvetica Archive printed-notice renderer for RFC 9457 `application/problem+json`
 * errors with copyable `X-Request-ID`, DB `constraint` stamps, and `422` field details.
 */
export function ProblemAlert({
  error,
  title,
  onRetry,
  onDismiss,
  onResolveAmbiguity,
  className,
}: ProblemAlertProps) {
  const [copiedRequestId, setCopiedRequestId] = useState(false);
  const timerRef = useRef<ReturnType<typeof setTimeout> | null>(null);

  useEffect(() => {
    return () => {
      if (timerRef.current !== null) {
        clearTimeout(timerRef.current);
      }
    };
  }, []);

  const problem = error ? normalizeToProblem(error) : null;
  const requestId = problem?.requestId ?? null;

  const handleCopyRequestId = useCallback(async () => {
    if (!requestId) {
      return;
    }
    try {
      if (typeof navigator !== 'undefined' && navigator.clipboard?.writeText) {
        await navigator.clipboard.writeText(requestId);
      }
      setCopiedRequestId(true);
      if (timerRef.current !== null) {
        clearTimeout(timerRef.current);
      }
      timerRef.current = setTimeout(() => setCopiedRequestId(false), 1500);
    } catch {
      // Ignore clipboard failures in restricted environments.
    }
  }, [requestId]);

  if (!error) {
    return null;
  }

  const heading = title ?? problem?.title ?? 'Request Failed';
  const detail =
    problem?.detail ??
    (error instanceof Error ? error.message : null) ??
    'An unexpected error occurred.';
  const validationErrors: ReadonlyArray<ValidationErrorItem> = problem?.errors ?? [];
  const isAmbiguous = Boolean(problem?.isAmbiguousResolution);
  const matchCount = problem?.matches?.length ?? 0;

  return (
    <div
      role="alert"
      className={cn(
        'rounded-[2px] border border-rule-hairline border-l-[3px] border-l-vermilion bg-ivory px-4 py-3.5 text-ink-primary',
        className,
      )}
    >
      <div className="flex items-start justify-between gap-3">
        <div className="min-w-0 flex-1">
          <div className="flex flex-wrap items-center gap-1.5">
            <AlertTriangle className="h-3.5 w-3.5 shrink-0 text-vermilion" aria-hidden="true" />
            {problem ? (
              <>
                <Badge tone="vermilion" variant="stamp">
                  {problem.status}
                </Badge>
                <Badge tone="outline" variant="outline" data-testid="problem-code">
                  {problem.code}
                </Badge>
              </>
            ) : (
              <Badge tone="vermilion" variant="stamp">
                ERROR
              </Badge>
            )}

            {problem?.constraint ? (
              <Badge tone="ochre" variant="subtle" data-testid="problem-constraint">
                constraint: {problem.constraint}
              </Badge>
            ) : null}

            {problem?.item_index !== null && problem?.item_index !== undefined ? (
              <Badge tone="cobalt" variant="subtle" data-testid="problem-item-index">
                item #{problem.item_index}
              </Badge>
            ) : null}
          </div>

          <h4 className="mt-2 font-serif text-lg leading-snug text-ink-primary">{heading}</h4>
          <p className="mt-0.5 font-sans text-sm leading-relaxed text-ink-secondary">{detail}</p>

          {validationErrors.length > 0 ? (
            <ul
              data-testid="problem-validation-errors"
              className="mt-2.5 divide-y divide-rule-hairline rounded-[2px] border border-rule-hairline bg-vellum/60 font-mono text-xs"
            >
              {validationErrors.map((item, idx) => (
                <li key={`${item.loc.join('.')}-${idx}`} className="flex flex-wrap gap-2 px-2.5 py-1.5">
                  <span className="font-semibold text-vermilion">
                    {formatValidationPath(item.loc)}:
                  </span>
                  <span className="font-sans text-ink-primary">{item.msg}</span>
                </li>
              ))}
            </ul>
          ) : null}

          <div className="mt-3 flex flex-wrap items-center gap-2">
            {isAmbiguous && problem && onResolveAmbiguity ? (
              <Button
                variant="primary"
                size="sm"
                onClick={() => onResolveAmbiguity(problem)}
              >
                Disambiguate{matchCount > 0 ? ` (${matchCount} matches)` : ''}
              </Button>
            ) : null}

            {onRetry ? (
              <Button variant="secondary" size="sm" onClick={onRetry}>
                <RefreshCw className="h-3 w-3" aria-hidden="true" />
                Retry
              </Button>
            ) : null}

            {requestId ? (
              <div className="inline-flex items-center gap-1 rounded-[2px] border border-rule-hairline bg-vellum px-2 py-0.5 font-mono text-[11px] tabular-nums-strict text-ink-secondary">
                <span className="text-ink-muted">X-Request-ID:</span>
                <span data-testid="problem-request-id" className="text-ink-primary">
                  {requestId}
                </span>
                <button
                  type="button"
                  onClick={() => void handleCopyRequestId()}
                  aria-label={
                    copiedRequestId
                      ? `Copied Request ID ${requestId}`
                      : `Copy Request ID ${requestId}`
                  }
                  title={copiedRequestId ? 'Copied' : `Copy ${requestId}`}
                  className="ml-1 inline-flex h-5 w-5 items-center justify-center rounded-[2px] text-ink-secondary hover:bg-ivory hover:text-ink-primary"
                >
                  {copiedRequestId ? (
                    <Check className="h-3 w-3 text-teal" aria-hidden="true" />
                  ) : (
                    <Copy className="h-3 w-3" aria-hidden="true" />
                  )}
                </button>
              </div>
            ) : null}
          </div>
        </div>

        {onDismiss ? (
          <button
            type="button"
            onClick={onDismiss}
            aria-label="Dismiss error alert"
            className="inline-flex h-7 w-7 shrink-0 items-center justify-center rounded-[3px] border border-rule-hairline bg-vellum text-ink-secondary hover:border-ink-primary hover:text-ink-primary"
          >
            <X className="h-3.5 w-3.5" aria-hidden="true" />
          </button>
        ) : null}
      </div>
    </div>
  );
}
