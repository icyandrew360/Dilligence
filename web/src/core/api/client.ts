import { parseProblemResponse } from './problem';

export type HttpMethod = 'GET' | 'POST' | 'PUT' | 'PATCH' | 'DELETE';

export type QueryParamPrimitive = string | number | boolean;
export type QueryParamValue =
  | QueryParamPrimitive
  | ReadonlyArray<QueryParamPrimitive | null | undefined>
  | null
  | undefined;

export type QueryParams = Record<string, QueryParamValue>;

export interface ApiResponseMeta {
  status: number;
  requestId: string | null;
  totalCount: number | null;
  headers: Headers;
}

export interface ApiResponseWithMeta<T> {
  data: T;
  meta: ApiResponseMeta;
}

export interface ApiRequestOptions {
  method?: HttpMethod;
  query?: QueryParams;
  body?: unknown;
  headers?: HeadersInit;
  signal?: AbortSignal;
  /** Optional caller-supplied correlation ID sent via `X-Request-ID`. */
  requestId?: string;
  /** Override API base URL (defaults to `VITE_API_BASE_URL` or same-origin). */
  baseUrl?: string;
  /**
   * Additional non-2xx status codes whose JSON body should be returned rather
   * than throwing `ApiProblemError` (e.g. `[503]` for `GET /health`).
   */
  acceptStatuses?: ReadonlyArray<number>;
}

export type ApiMethodOptions = Omit<ApiRequestOptions, 'method' | 'body'>;

/**
 * Serialize query parameters using repeated keys for arrays so they match
 * FastAPI `Query()` list semantics (e.g. `exchanges=XNAS&exchanges=XNYS`).
 */
export function serializeQueryParams(query?: QueryParams): string {
  if (!query) {
    return '';
  }

  const params = new URLSearchParams();
  for (const [key, value] of Object.entries(query)) {
    if (value === null || value === undefined) {
      continue;
    }

    if (Array.isArray(value)) {
      for (const item of value) {
        if (item !== null && item !== undefined) {
          params.append(key, String(item));
        }
      }
      continue;
    }

    params.append(key, String(value));
  }

  return params.toString();
}

export function getConfiguredApiBaseUrl(): string {
  const configured = import.meta.env.VITE_API_BASE_URL;
  if (typeof configured !== 'string') {
    return '';
  }
  return configured.trim().replace(/\/+$/, '');
}

/**
 * Build an API request URL supporting both direct cross-origin `VITE_API_BASE_URL`
 * (powered by BE-01 CORS) and same-origin Vite dev proxy paths.
 */
export function buildApiUrl(
  path: string,
  query?: QueryParams,
  baseUrlOverride?: string,
): string {
  const resolvedBase =
    baseUrlOverride !== undefined
      ? baseUrlOverride.trim().replace(/\/+$/, '')
      : getConfiguredApiBaseUrl();

  const isAbsolutePath = /^https?:\/\//i.test(path);
  const normalizedPath = isAbsolutePath
    ? path
    : path.startsWith('/')
      ? path
      : `/${path}`;

  const baseWithPath = isAbsolutePath ? normalizedPath : `${resolvedBase}${normalizedPath}`;
  const queryString = serializeQueryParams(query);
  if (!queryString) {
    return baseWithPath;
  }

  const separator = baseWithPath.includes('?') ? '&' : '?';
  return `${baseWithPath}${separator}${queryString}`;
}

export function parseTotalCountHeader(headers: Headers): number | null {
  const raw = headers.get('x-total-count');
  if (raw === null) {
    return null;
  }
  const trimmed = raw.trim();
  if (!/^\d+$/.test(trimmed)) {
    return null;
  }
  const parsed = Number.parseInt(trimmed, 10);
  return Number.isSafeInteger(parsed) ? parsed : null;
}

async function parseResponseBody(response: Response): Promise<unknown> {
  if (response.status === 204 || response.status === 205) {
    return undefined;
  }

  const text = await response.text();
  if (text.length === 0) {
    return undefined;
  }

  const contentType = response.headers.get('content-type')?.toLowerCase() ?? '';
  const expectsJson =
    contentType.includes('application/json') ||
    contentType.includes('application/problem+json') ||
    contentType.includes('+json');

  if (expectsJson) {
    try {
      return JSON.parse(text) as unknown;
    } catch {
      return text;
    }
  }

  try {
    return JSON.parse(text) as unknown;
  } catch {
    return text;
  }
}

export async function apiRequestWithMeta<T>(
  path: string,
  options: ApiRequestOptions = {},
): Promise<ApiResponseWithMeta<T>> {
  const {
    method = 'GET',
    query,
    body,
    headers: customHeaders,
    signal,
    requestId,
    baseUrl,
    acceptStatuses,
  } = options;

  const url = buildApiUrl(path, query, baseUrl);
  const headers = new Headers(customHeaders);

  if (!headers.has('Accept')) {
    headers.set('Accept', 'application/json, application/problem+json');
  }

  if (requestId) {
    headers.set('X-Request-ID', requestId);
  }

  let encodedBody: BodyInit | undefined;
  if (body !== undefined) {
    if (body instanceof FormData || body instanceof URLSearchParams || typeof body === 'string') {
      encodedBody = body;
    } else {
      if (!headers.has('Content-Type')) {
        headers.set('Content-Type', 'application/json');
      }
      encodedBody = JSON.stringify(body);
    }
  }

  const response = await fetch(url, {
    method,
    headers,
    body: encodedBody,
    signal,
  });

  const responseRequestId = response.headers.get('x-request-id')?.trim() || null;
  const totalCount = parseTotalCountHeader(response.headers);
  const parsedBody = await parseResponseBody(response);

  const isAccepted =
    response.ok || (acceptStatuses !== undefined && acceptStatuses.includes(response.status));

  if (!isAccepted) {
    throw parseProblemResponse(
      response.status,
      response.statusText,
      parsedBody,
      responseRequestId,
    );
  }

  return {
    data: parsedBody as T,
    meta: {
      status: response.status,
      requestId: responseRequestId,
      totalCount,
      headers: response.headers,
    },
  };
}

export async function apiRequest<T>(
  path: string,
  options: ApiRequestOptions = {},
): Promise<T> {
  const { data } = await apiRequestWithMeta<T>(path, options);
  return data;
}

export const apiClient = {
  request: apiRequest,
  requestWithMeta: apiRequestWithMeta,

  get<T>(path: string, options?: ApiMethodOptions): Promise<T> {
    return apiRequest<T>(path, { ...options, method: 'GET' });
  },

  getWithMeta<T>(path: string, options?: ApiMethodOptions): Promise<ApiResponseWithMeta<T>> {
    return apiRequestWithMeta<T>(path, { ...options, method: 'GET' });
  },

  post<T>(path: string, body?: unknown, options?: ApiMethodOptions): Promise<T> {
    return apiRequest<T>(path, { ...options, method: 'POST', body });
  },

  postWithMeta<T>(
    path: string,
    body?: unknown,
    options?: ApiMethodOptions,
  ): Promise<ApiResponseWithMeta<T>> {
    return apiRequestWithMeta<T>(path, { ...options, method: 'POST', body });
  },

  put<T>(path: string, body?: unknown, options?: ApiMethodOptions): Promise<T> {
    return apiRequest<T>(path, { ...options, method: 'PUT', body });
  },

  putWithMeta<T>(
    path: string,
    body?: unknown,
    options?: ApiMethodOptions,
  ): Promise<ApiResponseWithMeta<T>> {
    return apiRequestWithMeta<T>(path, { ...options, method: 'PUT', body });
  },

  patch<T>(path: string, body?: unknown, options?: ApiMethodOptions): Promise<T> {
    return apiRequest<T>(path, { ...options, method: 'PATCH', body });
  },

  patchWithMeta<T>(
    path: string,
    body?: unknown,
    options?: ApiMethodOptions,
  ): Promise<ApiResponseWithMeta<T>> {
    return apiRequestWithMeta<T>(path, { ...options, method: 'PATCH', body });
  },

  delete<T>(path: string, options?: ApiMethodOptions): Promise<T> {
    return apiRequest<T>(path, { ...options, method: 'DELETE' });
  },
} as const;
