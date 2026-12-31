import { http, HttpResponse } from 'msw';
import { describe, expect, it } from 'vitest';
import {
  apiClient,
  apiRequest,
  apiRequestWithMeta,
  buildApiUrl,
  parseTotalCountHeader,
  serializeQueryParams,
} from '@/core/api/client';
import type { components } from '@/core/api/generated/schema';
import {
  ApiProblemError,
  PROBLEM_MEDIA_TYPE,
  extractRequestIdFromInstance,
  isApiProblemError,
} from '@/core/api/problem';
import {
  MAX_TRANSIENT_QUERY_RETRIES,
  createQueryClient,
  shouldRetryQuery,
} from '@/core/api/queryClient';
import { server } from '../mocks/server';

type HealthResponse = components['schemas']['HealthResponse'];
type IssuerSummaryPageResponse = components['schemas']['IssuerSummaryPageResponse'];
type IssuerResponse = components['schemas']['Issuer'];
type IssuerCreateRequest = components['schemas']['IssuerCreateRequest'];
type ProblemDetail = components['schemas']['ProblemDetail'];

describe('core/api/client query serialization & URL building', () => {
  it('serializes array query params as repeated keys matching FastAPI Query() lists', () => {
    const encoded = serializeQueryParams({
      as_of: '2024-06-30',
      exchanges: ['XNAS', 'XNYS'],
      security_types: ['common_stock', 'adr'],
      require_active_ticker: true,
      limit: 100,
      country: null,
      q: undefined,
    });

    expect(encoded).toBe(
      'as_of=2024-06-30&exchanges=XNAS&exchanges=XNYS&security_types=common_stock&security_types=adr&require_active_ticker=true&limit=100',
    );
  });

  it('skips empty arrays and nullish entries inside arrays', () => {
    const encoded = serializeQueryParams({
      exchanges: [null, 'XNAS', undefined, 'XNYS'],
      currencies: [],
    });

    expect(encoded).toBe('exchanges=XNAS&exchanges=XNYS');
  });

  it('builds URLs for both same-origin proxy paths and direct API base origins', () => {
    expect(
      buildApiUrl('/api/v1/universe', { exchanges: ['XNAS', 'XNYS'], as_of: '2024-01-02' }, ''),
    ).toBe('/api/v1/universe?exchanges=XNAS&exchanges=XNYS&as_of=2024-01-02');

    expect(
      buildApiUrl('api/v1/issuers/summaries', { limit: 50, offset: 0 }, 'http://localhost:8000/'),
    ).toBe('http://localhost:8000/api/v1/issuers/summaries?limit=50&offset=0');

    expect(buildApiUrl('/api/v1/issuers?status=active', { limit: 25 }, '')).toBe(
      '/api/v1/issuers?status=active&limit=25',
    );
  });

  it('parses X-Total-Count header safely', () => {
    expect(parseTotalCountHeader(new Headers({ 'X-Total-Count': '42' }))).toBe(42);
    expect(parseTotalCountHeader(new Headers({ 'x-total-count': '0' }))).toBe(0);
    expect(parseTotalCountHeader(new Headers())).toBeNull();
    expect(parseTotalCountHeader(new Headers({ 'X-Total-Count': '-5' }))).toBeNull();
    expect(parseTotalCountHeader(new Headers({ 'X-Total-Count': 'abc' }))).toBeNull();
  });
});

describe('core/api/client HTTP requests & metadata extraction (MSW)', () => {
  it('sends repeated array query params and extracts X-Total-Count & X-Request-ID', async () => {
    let observedExchanges: string[] = [];
    let observedRequestIdHeader: string | null = null;

    const mockPage: IssuerSummaryPageResponse = {
      items: [
        {
          issuer_id: '11111111-1111-1111-1111-111111111111',
          status: 'active',
          legal_name: 'Apple Inc.',
          cik: '0000320193',
          country: 'US',
          history_valid_from: '1980-12-12',
          history_valid_to: null,
          instrument_count: 1,
          created_at: '2024-01-01T00:00:00Z',
          updated_at: '2024-01-01T00:00:00Z',
        },
      ],
      total: 128,
      limit: 50,
      offset: 0,
    };

    server.use(
      http.get('http://localhost:8000/api/v1/issuers/summaries', ({ request }) => {
        const url = new URL(request.url);
        observedExchanges = url.searchParams.getAll('exchanges');
        observedRequestIdHeader = request.headers.get('x-request-id');

        return HttpResponse.json(mockPage, {
          status: 200,
          headers: {
            'X-Total-Count': '128',
            'X-Request-ID': 'req-abc-123',
          },
        });
      }),
    );

    const result = await apiClient.getWithMeta<IssuerSummaryPageResponse>(
      '/api/v1/issuers/summaries',
      {
        baseUrl: 'http://localhost:8000',
        requestId: 'client-trace-01',
        query: { exchanges: ['XNAS', 'XNYS'], limit: 50, offset: 0 },
      },
    );

    expect(observedExchanges).toEqual(['XNAS', 'XNYS']);
    expect(observedRequestIdHeader).toBe('client-trace-01');
    expect(result.data).toEqual(mockPage);
    expect(result.meta.status).toBe(200);
    expect(result.meta.totalCount).toBe(128);
    expect(result.meta.requestId).toBe('req-abc-123');
  });

  it('supports POST, PUT, PATCH, and 204 DELETE requests with JSON serialization', async () => {
    let capturedContentType: string | null = null;
    let capturedPostBody: unknown = null;

    const createdIssuer: IssuerResponse = {
      issuer_id: '22222222-2222-2222-2222-222222222222',
      status: 'active',
      created_at: '2024-01-01T00:00:00Z',
      updated_at: '2024-01-01T00:00:00Z',
    };

    server.use(
      http.post('http://localhost:8000/api/v1/issuers', async ({ request }) => {
        capturedContentType = request.headers.get('content-type');
        capturedPostBody = await request.json();
        return HttpResponse.json(createdIssuer, { status: 201 });
      }),
      http.patch('http://localhost:8000/api/v1/issuers/:id', async ({ request }) => {
        const body = (await request.json()) as { status: 'inactive' };
        return HttpResponse.json({ ...createdIssuer, status: body.status });
      }),
      http.put('http://localhost:8000/api/v1/filings/by-accession/:acc', async ({ request }) => {
        const body = await request.json();
        return HttpResponse.json({ created: true, payload: body });
      }),
      http.delete('http://localhost:8000/api/v1/items/:id', () => {
        return new HttpResponse(null, { status: 204 });
      }),
    );

    const payload: IssuerCreateRequest = { status: 'active' };
    const created = await apiClient.post<IssuerResponse>('/api/v1/issuers', payload, {
      baseUrl: 'http://localhost:8000',
    });
    expect(capturedContentType).toBe('application/json');
    expect(capturedPostBody).toEqual({ status: 'active' });
    expect(created.issuer_id).toBe(createdIssuer.issuer_id);

    const patched = await apiClient.patch<IssuerResponse>(
      `/api/v1/issuers/${createdIssuer.issuer_id}`,
      { status: 'inactive' },
      { baseUrl: 'http://localhost:8000' },
    );
    expect(patched.status).toBe('inactive');

    const putRes = await apiClient.put<{ created: boolean }>(
      '/api/v1/filings/by-accession/0000320193-24-000123',
      { filing_type: '10-K' },
      { baseUrl: 'http://localhost:8000' },
    );
    expect(putRes.created).toBe(true);

    const deleted = await apiClient.delete<void>('/api/v1/items/1', {
      baseUrl: 'http://localhost:8000',
    });
    expect(deleted).toBeUndefined();
  });

  it('allows explicit non-2xx statuses via acceptStatuses (e.g. degraded 503 GET /health)', async () => {
    const degradedHealth: HealthResponse = {
      status: 'degraded',
      services: {
        postgres: { ok: true, latency_ms: 2.1, error: null },
        clickhouse: { ok: false, latency_ms: 1500.0, error: 'Connection refused' },
      },
    };

    server.use(
      http.get('http://localhost:8000/health', () =>
        HttpResponse.json(degradedHealth, {
          status: 503,
          headers: { 'X-Request-ID': 'health-req-503' },
        }),
      ),
    );

    const { data, meta } = await apiRequestWithMeta<HealthResponse>('/health', {
      baseUrl: 'http://localhost:8000',
      acceptStatuses: [503],
    });

    expect(meta.status).toBe(503);
    expect(meta.requestId).toBe('health-req-503');
    expect(data.status).toBe('degraded');
    expect(data.services['clickhouse']?.ok).toBe(false);
  });
});

describe('core/api/problem RFC 9457 application/problem+json parsing (MSW)', () => {
  it('parses 404 entity_not_found problem responses', async () => {
    const problem: ProblemDetail = {
      type: 'urn:dilligence:error:entity_not_found',
      title: 'Not Found',
      status: 404,
      detail: 'Issuer 11111111-1111-1111-1111-111111111111 not found.',
      code: 'entity_not_found',
      instance: 'urn:dilligence:request:req-404-instance',
    };

    server.use(
      http.get('http://localhost:8000/api/v1/issuers/:id', () =>
        HttpResponse.json(problem, {
          status: 404,
          headers: {
            'Content-Type': PROBLEM_MEDIA_TYPE,
            'X-Request-ID': 'req-404-header',
          },
        }),
      ),
    );

    let caught: unknown;
    try {
      await apiClient.get('/api/v1/issuers/11111111-1111-1111-1111-111111111111', {
        baseUrl: 'http://localhost:8000',
      });
    } catch (error) {
      caught = error;
    }

    expect(isApiProblemError(caught)).toBe(true);
    const err = caught as ApiProblemError;
    expect(err.status).toBe(404);
    expect(err.code).toBe('entity_not_found');
    expect(err.title).toBe('Not Found');
    expect(err.detail).toBe(problem.detail);
    expect(err.requestId).toBe('req-404-header');
    expect(err.isNotFound).toBe(true);
    expect(err.isTransient).toBe(false);
  });

  it('parses 409 ambiguous_resolution with matches[], item_index, and constraint', async () => {
    const candidateMatches = [
      { listing_id: 'aaaa', exchange: 'XNAS', ticker: 'ABC', currency: 'USD' },
      { listing_id: 'bbbb', exchange: 'XLON', ticker: 'ABC', currency: 'GBP' },
    ];
    const problem: ProblemDetail = {
      type: 'urn:dilligence:error:ambiguous_resolution',
      title: 'Conflict',
      status: 409,
      detail: 'Ticker ABC matched 2 listings on 2024-06-30.',
      code: 'ambiguous_resolution',
      instance: 'urn:dilligence:request:req-409-ambig',
      constraint: 'uq_ticker_exchange_window',
      item_index: 3,
      matches: candidateMatches,
    };

    server.use(
      http.post('http://localhost:8000/api/v1/resolve/tickers/batch', () =>
        HttpResponse.json(problem, {
          status: 409,
          headers: {
            'Content-Type': PROBLEM_MEDIA_TYPE,
            'X-Request-ID': 'req-409-ambig',
          },
        }),
      ),
    );

    let caught: unknown;
    try {
      await apiClient.post('/api/v1/resolve/tickers/batch', { keys: [] }, {
        baseUrl: 'http://localhost:8000',
      });
    } catch (error) {
      caught = error;
    }

    expect(isApiProblemError(caught)).toBe(true);
    const err = caught as ApiProblemError;
    expect(err.status).toBe(409);
    expect(err.code).toBe('ambiguous_resolution');
    expect(err.isAmbiguousResolution).toBe(true);
    expect(err.item_index).toBe(3);
    expect(err.constraint).toBe('uq_ticker_exchange_window');
    expect(err.matches).toEqual(candidateMatches);
    expect(err.requestId).toBe('req-409-ambig');
  });

  it('parses 422 validation_error with structured errors[] array', async () => {
    const problem: ProblemDetail = {
      type: 'urn:dilligence:error:validation_error',
      title: 'Unprocessable Entity',
      status: 422,
      detail: 'Request validation failed: valid_from must be strictly before valid_to',
      code: 'validation_error',
      instance: 'urn:dilligence:request:req-422-val',
      errors: [
        {
          loc: ['body', 'valid_to'],
          msg: 'valid_from (2024-06-01) must be strictly before valid_to (2024-06-01)',
          type: 'value_error',
        },
      ],
    };

    server.use(
      http.post('http://localhost:8000/api/v1/issuers/123/history', () =>
        HttpResponse.json(problem, {
          status: 422,
          headers: {
            'Content-Type': PROBLEM_MEDIA_TYPE,
            'X-Request-ID': 'req-422-val',
          },
        }),
      ),
    );

    let caught: unknown;
    try {
      await apiClient.post(
        '/api/v1/issuers/123/history',
        { valid_from: '2024-06-01', valid_to: '2024-06-01' },
        { baseUrl: 'http://localhost:8000' },
      );
    } catch (error) {
      caught = error;
    }

    expect(isApiProblemError(caught)).toBe(true);
    const err = caught as ApiProblemError;
    expect(err.status).toBe(422);
    expect(err.code).toBe('validation_error');
    expect(err.isValidationError).toBe(true);
    expect(err.errors).toEqual([
      {
        loc: ['body', 'valid_to'],
        msg: 'valid_from (2024-06-01) must be strictly before valid_to (2024-06-01)',
        type: 'value_error',
      },
    ]);
  });

  it('parses 503 service_unavailable and falls back to instance URN for requestId', async () => {
    const problem: ProblemDetail = {
      type: 'urn:dilligence:error:service_unavailable',
      title: 'Service Unavailable',
      status: 503,
      detail: 'Database service is temporarily unavailable.',
      code: 'service_unavailable',
      instance: 'urn:dilligence:request:fallback-req-503',
    };

    server.use(
      http.get('http://localhost:8000/api/v1/universe', () =>
        HttpResponse.json(problem, {
          status: 503,
          headers: { 'Content-Type': PROBLEM_MEDIA_TYPE },
        }),
      ),
    );

    let caught: unknown;
    try {
      await apiRequest('/api/v1/universe', { baseUrl: 'http://localhost:8000' });
    } catch (error) {
      caught = error;
    }

    expect(isApiProblemError(caught)).toBe(true);
    const err = caught as ApiProblemError;
    expect(err.status).toBe(503);
    expect(err.code).toBe('service_unavailable');
    expect(err.isTransient).toBe(true);
    expect(err.requestId).toBe('fallback-req-503');
    expect(extractRequestIdFromInstance('urn:dilligence:request:abc')).toBe('abc');
    expect(extractRequestIdFromInstance('/api/v1/universe')).toBeNull();
  });

  it('gracefully wraps non-JSON gateway error bodies into ApiProblemError', async () => {
    server.use(
      http.get('http://localhost:8000/api/v1/issuers', () =>
        new HttpResponse('Bad Gateway from upstream proxy', {
          status: 502,
          statusText: 'Bad Gateway',
          headers: { 'Content-Type': 'text/plain' },
        }),
      ),
    );

    let caught: unknown;
    try {
      await apiClient.get('/api/v1/issuers', { baseUrl: 'http://localhost:8000' });
    } catch (error) {
      caught = error;
    }

    expect(isApiProblemError(caught)).toBe(true);
    const err = caught as ApiProblemError;
    expect(err.status).toBe(502);
    expect(err.code).toBe('http_502');
    expect(err.detail).toBe('Bad Gateway from upstream proxy');
    expect(err.requestId).toBeNull();
  });
});

describe('core/api/queryClient retry policy', () => {
  const makeError = (status: number, code = `http_${status}`) =>
    new ApiProblemError({
      type: `urn:dilligence:error:${code}`,
      title: 'Error',
      status,
      detail: 'Error detail',
      code,
    });

  it('never auto-retries 4xx errors', () => {
    for (const status of [400, 401, 403, 404, 409, 422]) {
      expect(shouldRetryQuery(0, makeError(status))).toBe(false);
    }
  });

  it('retries only transient 503 and 504 up to MAX_TRANSIENT_QUERY_RETRIES', () => {
    expect(shouldRetryQuery(0, makeError(503, 'service_unavailable'))).toBe(true);
    expect(shouldRetryQuery(1, makeError(504, 'query_timeout'))).toBe(true);
    expect(shouldRetryQuery(MAX_TRANSIENT_QUERY_RETRIES, makeError(503))).toBe(false);
    expect(shouldRetryQuery(0, makeError(500, 'internal_error'))).toBe(false);
    expect(shouldRetryQuery(0, new Error('generic error'))).toBe(false);
  });

  it('configures mutations with retry disabled', () => {
    const qc = createQueryClient();
    expect(qc.getDefaultOptions().mutations?.retry).toBe(false);
    expect(qc.getDefaultOptions().queries?.retry).toBe(shouldRetryQuery);
  });
});
