/**
 * RFC 9457 Problem Details model & ApiProblemError class backed directly by
 * OpenAPI-generated `ProblemDetail` from `sw/api/schemas/common.py`.
 */

import type { components } from './generated/schema';

export const PROBLEM_MEDIA_TYPE = 'application/problem+json';
export const REQUEST_URN_PREFIX = 'urn:dilligence:request:';

export type ProblemDetail = components['schemas']['ProblemDetail'];

export interface ValidationErrorItem {
  loc: ReadonlyArray<string | number>;
  msg: string;
  type: string;
  input?: unknown;
  ctx?: Record<string, unknown>;
}

export function extractRequestIdFromInstance(
  instance: string | null | undefined,
): string | null {
  if (!instance || !instance.startsWith(REQUEST_URN_PREFIX)) {
    return null;
  }
  const suffix = instance.slice(REQUEST_URN_PREFIX.length).trim();
  return suffix.length > 0 ? suffix : null;
}

export class ApiProblemError extends Error {
  readonly status: number;
  readonly code: string;
  readonly title: string;
  readonly detail: string;
  readonly type: string;
  readonly instance: string | null;
  readonly constraint: string | null;
  readonly item_index: number | null;
  readonly matches: unknown[] | null;
  readonly errors: ValidationErrorItem[] | null;
  readonly requestId: string | null;
  readonly problem: ProblemDetail;

  constructor(problem: ProblemDetail, requestIdHeader?: string | null) {
    const message = problem.detail || problem.title || `HTTP ${problem.status}`;
    super(message);
    Object.setPrototypeOf(this, new.target.prototype);

    this.name = 'ApiProblemError';
    this.problem = problem;
    this.status = problem.status;
    this.code = problem.code;
    this.title = problem.title;
    this.detail = problem.detail;
    this.type = problem.type;
    this.instance = problem.instance ?? null;
    this.constraint = problem.constraint ?? null;
    this.item_index = problem.item_index ?? null;
    this.matches = problem.matches ?? null;
    this.errors = asValidationErrors(problem.errors);

    const normalizedHeader = requestIdHeader?.trim();
    this.requestId =
      normalizedHeader && normalizedHeader.length > 0
        ? normalizedHeader
        : extractRequestIdFromInstance(problem.instance);
  }

  get isValidationError(): boolean {
    return this.status === 422;
  }

  get isAmbiguousResolution(): boolean {
    return this.status === 409 && this.code === 'ambiguous_resolution';
  }

  get isNotFound(): boolean {
    return this.status === 404;
  }

  get isTransient(): boolean {
    return this.status === 503 || this.status === 504;
  }
}

export function isApiProblemError(error: unknown): error is ApiProblemError {
  return error instanceof ApiProblemError;
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value);
}

function asOptionalString(value: unknown): string | null {
  return typeof value === 'string' ? value : null;
}

function asOptionalNumber(value: unknown): number | null {
  return typeof value === 'number' && Number.isFinite(value) ? value : null;
}

function asValidationErrors(value: unknown): ValidationErrorItem[] | null {
  if (!Array.isArray(value)) {
    return null;
  }
  return value.map((item) => {
    if (isRecord(item)) {
      const rawLoc = Array.isArray(item['loc']) ? item['loc'] : [];
      const loc = rawLoc.filter(
        (segment): segment is string | number =>
          typeof segment === 'string' || typeof segment === 'number',
      );
      return {
        loc,
        msg: typeof item['msg'] === 'string' ? item['msg'] : String(item['msg'] ?? 'Invalid value'),
        type: typeof item['type'] === 'string' ? item['type'] : 'value_error',
        ...(item['input'] !== undefined ? { input: item['input'] } : {}),
        ...(isRecord(item['ctx']) ? { ctx: item['ctx'] } : {}),
      };
    }
    return {
      loc: [],
      msg: String(item),
      type: 'value_error',
    };
  });
}

/**
 * Parse a non-2xx HTTP response payload into an `ApiProblemError`.
 * Handles canonical RFC 9457 `application/problem+json` bodies as well as
 * non-JSON fallback bodies (e.g. proxy 502 HTML or empty responses).
 */
export function parseProblemResponse(
  status: number,
  statusText: string,
  body: unknown,
  requestIdHeader: string | null = null,
): ApiProblemError {
  if (isRecord(body)) {
    const parsedStatus = asOptionalNumber(body['status']) ?? status;
    const title = asOptionalString(body['title']) ?? (statusText || 'HTTP Error');
    const code = asOptionalString(body['code']) ?? `http_${parsedStatus}`;
    const detail =
      asOptionalString(body['detail']) ??
      (title || `Request failed with status ${parsedStatus}`);
    const type = asOptionalString(body['type']) ?? 'about:blank';

    const problem: ProblemDetail = {
      type,
      title,
      status: parsedStatus,
      detail,
      code,
      instance: asOptionalString(body['instance']),
      constraint: asOptionalString(body['constraint']),
      item_index: asOptionalNumber(body['item_index']),
      matches: Array.isArray(body['matches']) ? body['matches'] : null,
      errors: asValidationErrors(body['errors']),
    };

    return new ApiProblemError(problem, requestIdHeader);
  }

  const fallbackDetail =
    typeof body === 'string' && body.trim().length > 0
      ? body.trim()
      : statusText || `Request failed with status ${status}`;

  const fallbackProblem: ProblemDetail = {
    type: 'about:blank',
    title: statusText || 'HTTP Error',
    status,
    detail: fallbackDetail,
    code: `http_${status}`,
    instance: null,
    constraint: null,
    item_index: null,
    matches: null,
    errors: null,
  };

  return new ApiProblemError(fallbackProblem, requestIdHeader);
}
