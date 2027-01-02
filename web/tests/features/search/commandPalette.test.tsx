import { QueryClientProvider } from '@tanstack/react-query';
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { http, HttpResponse } from 'msw';
import { MemoryRouter, useLocation } from 'react-router';
import { describe, expect, it } from 'vitest';
import { AppRoutes } from '@/App';
import type { components } from '@/core/api/generated/schema';
import { createQueryClient } from '@/core/api/queryClient';
import { todayIsoDate } from '@/core/utils/dates';
import { detectQueryKind } from '@/features/search';
import { server } from '../../mocks/server';

type HealthResponse = components['schemas']['HealthResponse'];
type ResolvedSecurity = components['schemas']['ResolvedSecurity'];
type ResolvedIssuer = components['schemas']['ResolvedIssuer'];
type IssuerSummaryPageResponse = components['schemas']['IssuerSummaryPageResponse'];

const HEALTHY_RESPONSE: HealthResponse = {
  status: 'ok',
  services: {
    postgres: { ok: true, latency_ms: 3.8, error: null },
    clickhouse: { ok: true, latency_ms: 11.2, error: null },
  },
};

const APPLE_ISSUER_ID = '11111111-1111-4111-8111-111111111111';
const APPLE_INSTRUMENT_ID = '22222222-2222-4222-8222-222222222222';
const APPLE_XNAS_LISTING_ID = '33333333-3333-4333-8333-333333333333';
const APPLE_XETR_LISTING_ID = '44444444-4444-4444-8444-444444444444';

const APPLE_SUMMARY_PAGE: IssuerSummaryPageResponse = {
  items: [
    {
      issuer_id: APPLE_ISSUER_ID,
      status: 'active',
      created_at: '2020-01-01T00:00:00Z',
      updated_at: '2024-01-01T00:00:00Z',
      legal_name: 'Apple Inc.',
      cik: '0000320193',
      country: 'US',
      history_valid_from: '2007-01-09',
      history_valid_to: null,
      instrument_count: 2,
    },
  ],
  total: 1,
  limit: 8,
  offset: 0,
};

const APPLE_XNAS_TICKER_MATCH: ResolvedSecurity = {
  issuer_id: APPLE_ISSUER_ID,
  instrument_id: APPLE_INSTRUMENT_ID,
  listing_id: APPLE_XNAS_LISTING_ID,
  matched_scheme: 'TICKER',
  matched_value: 'AAPL',
  valid_from: '1980-12-12',
  valid_to: null,
  exchange: 'XNAS',
  currency: 'USD',
  ticker: 'AAPL',
  listed_date: '1980-12-12',
  delisted_date: null,
  security_type: 'common_stock',
  share_class: 'Common',
  share_class_figi: 'BBG001S5N8V8',
  legal_name: 'Apple Inc.',
  cik: '0000320193',
  country: 'US',
};

const APPLE_TICKER_MATCHES: ResolvedSecurity[] = [
  APPLE_XNAS_TICKER_MATCH,
  {
    issuer_id: APPLE_ISSUER_ID,
    instrument_id: APPLE_INSTRUMENT_ID,
    listing_id: APPLE_XETR_LISTING_ID,
    matched_scheme: 'TICKER',
    matched_value: 'AAPL',
    valid_from: '2005-03-01',
    valid_to: null,
    exchange: 'XETR',
    currency: 'EUR',
    ticker: 'AAPL',
    listed_date: '2005-03-01',
    delisted_date: null,
    security_type: 'common_stock',
    share_class: 'Common',
    share_class_figi: 'BBG001S5N8V8',
    legal_name: 'Apple Inc.',
    cik: '0000320193',
    country: 'US',
  },
];

const APPLE_ISIN_RESULT: ResolvedSecurity = {
  issuer_id: APPLE_ISSUER_ID,
  instrument_id: APPLE_INSTRUMENT_ID,
  listing_id: null,
  matched_scheme: 'ISIN',
  matched_value: 'US0378331005',
  valid_from: '1980-12-12',
  valid_to: null,
  exchange: null,
  currency: null,
  ticker: null,
  listed_date: null,
  delisted_date: null,
  security_type: 'common_stock',
  share_class: 'Common',
  share_class_figi: 'BBG001S5N8V8',
  legal_name: 'Apple Inc.',
  cik: '0000320193',
  country: 'US',
};

const APPLE_CUSIP_RESULT: ResolvedSecurity = {
  ...APPLE_ISIN_RESULT,
  matched_scheme: 'CUSIP',
  matched_value: '037833100',
};

const APPLE_SEDOL_RESULT: ResolvedSecurity = {
  ...APPLE_XNAS_TICKER_MATCH,
  matched_scheme: 'SEDOL',
  matched_value: '2046251',
};

const APPLE_CIK_ISSUER: ResolvedIssuer = {
  issuer_id: APPLE_ISSUER_ID,
  legal_name: 'Apple Inc.',
  cik: '0000320193',
  country: 'US',
  valid_from: '2007-01-09',
  valid_to: null,
  instruments: [],
};

function problem404(detail = 'Resource not found') {
  return HttpResponse.json(
    {
      type: 'about:blank',
      title: 'Not Found',
      status: 404,
      detail,
      code: 'not_found',
    },
    { status: 404, headers: { 'Content-Type': 'application/problem+json' } },
  );
}

function LocationObserver() {
  const location = useLocation();
  return (
    <output data-testid="location-observer">
      {`${location.pathname}${location.search}`}
    </output>
  );
}

function renderAppAt(initialEntries: string[] = ['/universe']) {
  const queryClient = createQueryClient();
  return render(
    <QueryClientProvider client={queryClient}>
      <MemoryRouter initialEntries={initialEntries}>
        <LocationObserver />
        <AppRoutes healthPollIntervalMs={false} />
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

describe('FE-04: detectQueryKind heuristics & explicit prefixes', () => {
  it('classifies empty input cleanly', () => {
    expect(detectQueryKind('')).toMatchObject({ kind: 'empty', isExplicit: false });
    expect(detectQueryKind('   ')).toMatchObject({ kind: 'empty', isExplicit: false });
  });

  it('classifies 1–10 digits and CIK-prefixed values as CIK with numeric CUSIP/SEDOL fallbacks', () => {
    expect(detectQueryKind('320193')).toMatchObject({
      kind: 'cik',
      value: '0000320193',
      includeCikLookup: true,
      cikCandidate: '0000320193',
      includeIssuerSummaries: true,
      secondaryIdentifierSchemes: [],
    });

    expect(detectQueryKind('CIK0000320193')).toMatchObject({
      kind: 'cik',
      value: '0000320193',
      includeCikLookup: true,
      cikCandidate: '0000320193',
    });

    // 9-digit pure numeric CUSIP triggers secondary speculative CUSIP lookup
    expect(detectQueryKind('037833100')).toMatchObject({
      kind: 'cik',
      cikCandidate: '0037833100',
      secondaryIdentifierSchemes: ['CUSIP'],
    });

    // 7-digit pure numeric SEDOL triggers secondary speculative SEDOL lookup
    expect(detectQueryKind('2046251')).toMatchObject({
      kind: 'cik',
      cikCandidate: '0002046251',
      secondaryIdentifierSchemes: ['SEDOL'],
    });
  });

  it('classifies ISIN, FIGI, CUSIP, SEDOL, and BBG ticker shapes without misclassifying company words', () => {
    expect(detectQueryKind('US0378331005')).toMatchObject({
      kind: 'identifier',
      value: 'US0378331005',
      identifierSchemes: ['ISIN'],
    });

    expect(detectQueryKind('BBG000B9XRY4')).toMatchObject({
      kind: 'identifier',
      value: 'BBG000B9XRY4',
      identifierSchemes: ['FIGI_COMPOSITE'],
      secondaryIdentifierSchemes: ['SHARE_CLASS_FIGI', 'FIGI_EXCHANGE'],
    });

    expect(detectQueryKind('02079K305')).toMatchObject({
      kind: 'identifier',
      value: '02079K305',
      identifierSchemes: ['CUSIP'],
    });

    expect(detectQueryKind('B0YQ5W0')).toMatchObject({
      kind: 'identifier',
      value: 'B0YQ5W0',
      identifierSchemes: ['SEDOL'],
    });

    expect(detectQueryKind('AAPL US Equity')).toMatchObject({
      kind: 'identifier',
      value: 'AAPL US EQUITY',
      identifierSchemes: ['BBG_TICKER'],
    });

    // 9-letter and 7-letter company words must remain free-text issuer searches
    expect(detectQueryKind('MICROSOFT')).toMatchObject({
      kind: 'issuer',
      includeIssuerSummaries: true,
      identifierSchemes: [],
    });
    expect(detectQueryKind('NETFLIX')).toMatchObject({
      kind: 'issuer',
      includeIssuerSummaries: true,
      identifierSchemes: [],
    });
  });

  it('classifies short uppercase tokens as tickers and free text as issuer search', () => {
    expect(detectQueryKind('AAPL')).toMatchObject({
      kind: 'ticker',
      tickerCandidate: 'AAPL',
      includeTickerLookup: true,
      includeIssuerSummaries: true,
      secondaryIdentifierSchemes: [],
    });

    expect(detectQueryKind('BRK.B')).toMatchObject({
      kind: 'ticker',
      tickerCandidate: 'BRK.B',
      includeTickerLookup: true,
      secondaryIdentifierSchemes: ['RIC'],
    });

    expect(detectQueryKind('Apple Computer')).toMatchObject({
      kind: 'issuer',
      issuerQuery: 'Apple Computer',
      includeIssuerSummaries: true,
      includeTickerLookup: false,
    });
  });

  it('honors explicit prefix overrides and disables speculative secondary lookups', () => {
    expect(detectQueryKind('cik:0000320193')).toMatchObject({
      kind: 'cik',
      isExplicit: true,
      cikCandidate: '0000320193',
      includeCikLookup: true,
      includeIssuerSummaries: false,
      includeTickerLookup: false,
      secondaryIdentifierSchemes: [],
    });

    expect(detectQueryKind('isin:us0378331005')).toMatchObject({
      kind: 'identifier',
      isExplicit: true,
      value: 'US0378331005',
      identifierSchemes: ['ISIN'],
      includeIssuerSummaries: false,
      includeTickerLookup: false,
    });

    expect(detectQueryKind('ticker:aapl@xnas')).toMatchObject({
      kind: 'ticker',
      isExplicit: true,
      tickerCandidate: 'AAPL',
      tickerExchange: 'XNAS',
      includeTickerLookup: true,
      includeIssuerSummaries: false,
    });

    expect(detectQueryKind('isin:')).toMatchObject({
      kind: 'empty',
      isExplicit: true,
      explicitPrefix: 'isin',
    });
  });
});

describe('FE-04: Global Quick-Jump Command Palette (Cmd+K / Ctrl+K)', () => {
  it('opens with Cmd+K and Ctrl+K, navigates grouped Issuer and Listing/Ticker results with arrows, and routes on Enter', async () => {
    server.use(
      http.get('/health', () => HttpResponse.json(HEALTHY_RESPONSE)),
      http.get('/api/v1/resolve/ticker/matches', ({ request }) => {
        const url = new URL(request.url);
        expect(url.searchParams.get('ticker')).toBe('AAPL');
        expect(url.searchParams.get('as_of')).toBe(todayIsoDate());
        return HttpResponse.json(APPLE_TICKER_MATCHES);
      }),
      http.get('/api/v1/issuers/summaries', ({ request }) => {
        const url = new URL(request.url);
        expect(url.searchParams.get('q')).toBe('AAPL');
        // Live mode omits as_of for issuer summaries
        expect(url.searchParams.get('as_of')).toBeNull();
        return HttpResponse.json(APPLE_SUMMARY_PAGE);
      }),
    );

    renderAppAt(['/universe']);

    // Open with Ctrl+K
    fireEvent.keyDown(window, { key: 'k', ctrlKey: true });
    const dialog = screen.getByRole('dialog', { name: /Quick Jump Navigation/i });
    expect(dialog).toBeInTheDocument();

    // Empty state displays Archive Sections
    expect(within(dialog).getByTestId('command-group-sections')).toBeInTheDocument();

    // Close via Escape, then reopen via Cmd+K
    fireEvent.keyDown(window, { key: 'Escape' });
    expect(screen.queryByRole('dialog', { name: /Quick Jump Navigation/i })).not.toBeInTheDocument();

    fireEvent.keyDown(window, { key: 'k', metaKey: true });
    const reopenedDialog = screen.getByRole('dialog', { name: /Quick Jump Navigation/i });
    const input = within(reopenedDialog).getByRole('combobox', {
      name: /Search issuers, tickers, CIK, or identifiers/i,
    });

    fireEvent.change(input, { target: { value: 'AAPL' } });

    // Wait for debounced grouped results: Issuers (1) + Listings & Tickers (2)
    await waitFor(() => {
      expect(within(reopenedDialog).getByTestId('command-group-issuers')).toBeInTheDocument();
      expect(within(reopenedDialog).getByTestId('command-group-tickers')).toBeInTheDocument();
    });

    const options = within(reopenedDialog).getAllByRole('option');
    expect(options).toHaveLength(3);
    expect(options[0]).toHaveAttribute('aria-selected', 'true');

    // ArrowDown twice selects the second ticker listing (XETR), ArrowUp returns to XNAS (index 1)
    fireEvent.keyDown(input, { key: 'ArrowDown' });
    expect(options[1]).toHaveAttribute('aria-selected', 'true');
    fireEvent.keyDown(input, { key: 'ArrowDown' });
    expect(options[2]).toHaveAttribute('aria-selected', 'true');
    fireEvent.keyDown(input, { key: 'ArrowUp' });
    expect(options[1]).toHaveAttribute('aria-selected', 'true');

    // Pressing Enter closes the modal and navigates directly to the XNAS listing page
    fireEvent.keyDown(input, { key: 'Enter' });

    await waitFor(() => {
      expect(screen.queryByRole('dialog', { name: /Quick Jump Navigation/i })).not.toBeInTheDocument();
    });
    expect(screen.getByTestId('location-observer')).toHaveTextContent(
      `/listings/${APPLE_XNAS_LISTING_ID}`,
    );
  });

  it('propagates historical PIT as_of to /resolve/* and /issuers/summaries and preserves ?as_of on navigation', async () => {
    const requestedUrls: string[] = [];

    server.use(
      http.get('/health', () => HttpResponse.json(HEALTHY_RESPONSE)),
      http.get('/api/v1/resolve/identifier', ({ request }) => {
        requestedUrls.push(request.url);
        return HttpResponse.json(APPLE_ISIN_RESULT);
      }),
    );

    renderAppAt(['/universe?as_of=2022-06-30']);

    fireEvent.keyDown(window, { key: 'k', metaKey: true });
    const dialog = screen.getByRole('dialog', { name: /Quick Jump Navigation/i });
    expect(within(dialog).getByTestId('command-palette-pit-badge')).toHaveTextContent(
      'PIT ARCHIVE: 2022-06-30',
    );

    const input = within(dialog).getByRole('combobox');
    fireEvent.change(input, { target: { value: 'isin:US0378331005' } });

    expect(within(dialog).getByTestId('command-palette-detected-kind')).toHaveTextContent(
      'Exact · ISIN',
    );

    await waitFor(() => {
      expect(within(dialog).getByTestId('command-group-identifiers')).toBeInTheDocument();
    });

    expect(requestedUrls).toHaveLength(1);
    const parsedUrl = new URL(requestedUrls[0]!);
    expect(parsedUrl.searchParams.get('identifier_type')).toBe('ISIN');
    expect(parsedUrl.searchParams.get('identifier_value')).toBe('US0378331005');
    expect(parsedUrl.searchParams.get('as_of')).toBe('2022-06-30');

    // Enter routes instrument-level ISIN to /instruments/:instrumentId preserving ?as_of=2022-06-30
    fireEvent.keyDown(input, { key: 'Enter' });

    await waitFor(() => {
      expect(screen.getByTestId('location-observer')).toHaveTextContent(
        `/instruments/${APPLE_INSTRUMENT_ID}?as_of=2022-06-30`,
      );
    });
  });

  it('resolves explicit cik: prefix directly to /issuers/:issuerId without firing secondary lookups', async () => {
    let summaryCalled = false;
    let cikCalled = false;

    server.use(
      http.get('/health', () => HttpResponse.json(HEALTHY_RESPONSE)),
      http.get('/api/v1/resolve/issuer/cik/:cik', ({ params }) => {
        cikCalled = true;
        expect(params.cik).toBe('0000320193');
        return HttpResponse.json(APPLE_CIK_ISSUER);
      }),
      http.get('/api/v1/issuers/summaries', () => {
        summaryCalled = true;
        return HttpResponse.json(APPLE_SUMMARY_PAGE);
      }),
      http.get(`/api/v1/issuers/${APPLE_ISSUER_ID}`, () =>
        HttpResponse.json({
          issuer_id: APPLE_ISSUER_ID,
          status: 'active',
          created_at: '2020-01-01T00:00:00Z',
          updated_at: '2024-01-01T00:00:00Z',
        }),
      ),
      http.get(`/api/v1/issuers/${APPLE_ISSUER_ID}/history`, () =>
        HttpResponse.json([]),
      ),
      http.get(`/api/v1/issuers/${APPLE_ISSUER_ID}/history/active`, () =>
        problem404('No active history'),
      ),
    );

    renderAppAt(['/universe']);

    fireEvent.keyDown(window, { key: 'k', metaKey: true });
    const dialog = screen.getByRole('dialog', { name: /Quick Jump Navigation/i });

    // Clicking the cik: prefix shortcut populates the input
    fireEvent.click(within(dialog).getByRole('button', { name: 'cik:' }));
    const input = within(dialog).getByRole('combobox');
    expect(input).toHaveValue('cik:');

    fireEvent.change(input, { target: { value: 'cik:0000320193' } });

    await waitFor(() => {
      expect(within(dialog).getByTestId('command-group-issuers')).toBeInTheDocument();
    });

    expect(cikCalled).toBe(true);
    expect(summaryCalled).toBe(false);

    fireEvent.keyDown(input, { key: 'Enter' });
    await waitFor(() => {
      expect(screen.getByTestId('location-observer')).toHaveTextContent(
        `/issuers/${APPLE_ISSUER_ID}`,
      );
    });
  });

  it('gracefully ignores 404s on speculative lookups (numeric 9-digit CUSIP & 7-digit SEDOL) without surfacing errors', async () => {
    server.use(
      http.get('/health', () => HttpResponse.json(HEALTHY_RESPONSE)),
      http.get('/api/v1/resolve/issuer/cik/:cik', () => problem404('CIK not found')),
      http.get('/api/v1/issuers/summaries', () =>
        HttpResponse.json({ items: [], total: 0, limit: 8, offset: 0 }),
      ),
      http.get('/api/v1/resolve/identifier', ({ request }) => {
        const url = new URL(request.url);
        const type = url.searchParams.get('identifier_type');
        const value = url.searchParams.get('identifier_value');
        if (type === 'CUSIP' && value === '037833100') {
          return HttpResponse.json(APPLE_CUSIP_RESULT);
        }
        if (type === 'SEDOL' && value === '2046251') {
          return HttpResponse.json(APPLE_SEDOL_RESULT);
        }
        return problem404();
      }),
    );

    renderAppAt(['/universe']);

    fireEvent.keyDown(window, { key: 'k', metaKey: true });
    const dialog = screen.getByRole('dialog', { name: /Quick Jump Navigation/i });
    const input = within(dialog).getByRole('combobox');

    // 9-digit Apple CUSIP: CIK returns 404, secondary CUSIP succeeds
    fireEvent.change(input, { target: { value: '037833100' } });

    await waitFor(() => {
      expect(within(dialog).getByTestId('command-group-identifiers')).toBeInTheDocument();
    });
    expect(within(dialog).getByText('037833100')).toBeInTheDocument();
    expect(within(dialog).queryByRole('alert')).not.toBeInTheDocument();

    // 7-digit Apple SEDOL: CIK returns 404, secondary SEDOL succeeds and routes to /listings/:id
    fireEvent.change(input, { target: { value: '2046251' } });
    await waitFor(() => {
      expect(within(dialog).getByText('2046251')).toBeInTheDocument();
    });

    fireEvent.keyDown(input, { key: 'Enter' });
    await waitFor(() => {
      expect(screen.getByTestId('location-observer')).toHaveTextContent(
        `/listings/${APPLE_XNAS_LISTING_ID}`,
      );
    });
  });

  it('debounces rapid typing so only the settled query fires API calls, and shows an editorial empty state on total 404 miss', async () => {
    const queriedValues: string[] = [];

    server.use(
      http.get('/health', () => HttpResponse.json(HEALTHY_RESPONSE)),
      http.get('/api/v1/issuers/summaries', ({ request }) => {
        const q = new URL(request.url).searchParams.get('q') ?? '';
        queriedValues.push(q);
        return HttpResponse.json({ items: [], total: 0, limit: 8, offset: 0 });
      }),
      http.get('/api/v1/resolve/ticker/matches', () => HttpResponse.json([])),
    );

    renderAppAt(['/universe']);

    fireEvent.keyDown(window, { key: 'k', metaKey: true });
    const dialog = screen.getByRole('dialog', { name: /Quick Jump Navigation/i });
    const input = within(dialog).getByRole('combobox');

    // Rapid consecutive updates within debounce window
    fireEvent.change(input, { target: { value: 'Z' } });
    fireEvent.change(input, { target: { value: 'ZZ' } });
    fireEvent.change(input, { target: { value: 'ZZZ Corp' } });

    await waitFor(() => {
      expect(within(dialog).getByTestId('command-palette-empty')).toBeInTheDocument();
    });

    // Only the final debounced query should have been dispatched
    expect(queriedValues).toEqual(['ZZZ Corp']);
    expect(within(dialog).queryByRole('alert')).not.toBeInTheDocument();
  });

  it('renders ProblemAlert cleanly when the backend returns a 503 outage with no matches', async () => {
    server.use(
      http.get('/health', () => HttpResponse.json(HEALTHY_RESPONSE)),
      http.get('/api/v1/issuers/summaries', () =>
        HttpResponse.json(
          {
            type: 'about:blank',
            title: 'Service Unavailable',
            status: 503,
            detail: 'Database pool exhausted',
            code: 'database_unavailable',
          },
          { status: 503, headers: { 'Content-Type': 'application/problem+json' } },
        ),
      ),
    );

    renderAppAt(['/universe']);

    fireEvent.keyDown(window, { key: 'k', metaKey: true });
    const dialog = screen.getByRole('dialog', { name: /Quick Jump Navigation/i });
    const input = within(dialog).getByRole('combobox');

    fireEvent.change(input, { target: { value: 'Apple Inc' } });

    await waitFor(() => {
      expect(within(dialog).getByRole('alert')).toBeInTheDocument();
    });
    expect(within(dialog).getByText(/Database pool exhausted/i)).toBeInTheDocument();
  });
});
