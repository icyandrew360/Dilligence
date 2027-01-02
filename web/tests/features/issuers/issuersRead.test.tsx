import { QueryClientProvider } from '@tanstack/react-query';
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { http, HttpResponse } from 'msw';
import { MemoryRouter, Route, Routes, useLocation } from 'react-router';
import { describe, expect, it } from 'vitest';
import { AppRoutes } from '@/App';
import type { components } from '@/core/api/generated/schema';
import { createQueryClient } from '@/core/api/queryClient';
import { PointInTimeProvider } from '@/core/context/PointInTimeContext';
import { IssuerDetailPage, type IssuerDetailPageProps } from '@/features/issuers';
import { server } from '../../mocks/server';

type HealthResponse = components['schemas']['HealthResponse'];
type Issuer = components['schemas']['Issuer'];
type IssuerHistory = components['schemas']['IssuerHistory'];
type IssuerSummaryPageResponse = components['schemas']['IssuerSummaryPageResponse'];
type IssuerSummaryResponse = components['schemas']['IssuerSummaryResponse'];

const HEALTHY_RESPONSE: HealthResponse = {
  status: 'ok',
  services: {
    postgres: { ok: true, latency_ms: 3.9, error: null },
    clickhouse: { ok: true, latency_ms: 12.1, error: null },
  },
};

const APPLE_ID = '11111111-1111-4111-8111-111111111111';
const BARE_ISSUER_ID = '22222222-2222-4222-8222-222222222222';
const MERGED_ISSUER_ID = '33333333-3333-4333-8333-333333333333';
const MISSING_ISSUER_ID = '99999999-9999-4999-8999-999999999999';

const APPLE_ISSUER: Issuer = {
  issuer_id: APPLE_ID,
  status: 'active',
  created_at: '2020-01-01T00:00:00Z',
  updated_at: '2024-06-15T12:30:00Z',
};

const BARE_ISSUER: Issuer = {
  issuer_id: BARE_ISSUER_ID,
  status: 'inactive',
  created_at: '2023-05-01T00:00:00Z',
  updated_at: '2023-05-01T00:00:00Z',
};

const APPLE_HISTORY: IssuerHistory[] = [
  {
    issuer_history_id: 'aaaa1111-1111-4111-8111-111111111111',
    issuer_id: APPLE_ID,
    legal_name: 'Apple Computer, Inc.',
    cik: '0000320193',
    country: 'US',
    valid_from: '1980-12-12',
    valid_to: '2007-01-09',
    created_at: '2020-01-01T00:00:00Z',
    updated_at: '2020-01-01T00:00:00Z',
  },
  {
    issuer_history_id: 'bbbb2222-2222-4222-8222-222222222222',
    issuer_id: APPLE_ID,
    legal_name: 'Apple Inc.',
    cik: '0000320193',
    country: 'US',
    valid_from: '2007-01-09',
    valid_to: null,
    created_at: '2020-01-01T00:00:00Z',
    updated_at: '2024-06-15T12:30:00Z',
  },
];

const DIRECTORY_ITEMS: IssuerSummaryResponse[] = [
  {
    issuer_id: APPLE_ID,
    status: 'active',
    created_at: '2020-01-01T00:00:00Z',
    updated_at: '2024-06-15T12:30:00Z',
    legal_name: 'Apple Inc.',
    cik: '320193',
    country: 'US',
    history_valid_from: '2007-01-09',
    history_valid_to: null,
    instrument_count: 3,
  },
  {
    issuer_id: BARE_ISSUER_ID,
    status: 'inactive',
    created_at: '2023-05-01T00:00:00Z',
    updated_at: '2023-05-01T00:00:00Z',
    legal_name: null,
    cik: null,
    country: null,
    history_valid_from: null,
    history_valid_to: null,
    instrument_count: 0,
  },
  {
    issuer_id: MERGED_ISSUER_ID,
    status: 'merged',
    created_at: '2019-01-01T00:00:00Z',
    updated_at: '2023-10-13T00:00:00Z',
    legal_name: 'Activision Blizzard, Inc.',
    cik: '0000718877',
    country: 'US',
    history_valid_from: '2008-07-09',
    history_valid_to: '2023-10-13',
    instrument_count: 1,
  },
];

function LocationObserver() {
  const location = useLocation();
  return (
    <output data-testid="location-observer">
      {`${location.pathname}${location.search}`}
    </output>
  );
}

function renderAppAt(initialEntries: string[]) {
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

function renderDetailWithSlots(initialEntry: string, props: IssuerDetailPageProps) {
  const queryClient = createQueryClient();
  return render(
    <QueryClientProvider client={queryClient}>
      <MemoryRouter initialEntries={[initialEntry]}>
        <PointInTimeProvider>
          <LocationObserver />
          <Routes>
            <Route path="/issuers/:issuerId" element={<IssuerDetailPage {...props} />} />
          </Routes>
        </PointInTimeProvider>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

describe('FE-05: Issuer Directory, Detail Overview & Temporal History Timeline', () => {
  it('renders issuer directory from GET /api/v1/issuers/summaries including bare issuers without active history', async () => {
    server.use(
      http.get('/health', () => HttpResponse.json(HEALTHY_RESPONSE)),
      http.get('/api/v1/issuers/summaries', () => {
        const payload: IssuerSummaryPageResponse = {
          items: DIRECTORY_ITEMS,
          total: 3,
          limit: 25,
          offset: 0,
        };
        return HttpResponse.json(payload, {
          headers: { 'X-Total-Count': '3' },
        });
      }),
    );

    renderAppAt(['/issuers']);

    expect(await screen.findByRole('heading', { name: 'Issuer Directory' })).toBeInTheDocument();
    expect(await screen.findByText('Apple Inc.')).toBeInTheDocument();

    // Exact total count and zero-padded CIK + instrument count
    expect(screen.getByTestId('issuers-total-count')).toHaveTextContent('3');
    expect(screen.getByText('0000320193')).toBeInTheDocument();
    expect(screen.getByText('Activision Blizzard, Inc.')).toBeInTheDocument();

    // Bare issuer renders italicized "No active history" fallback badge
    const noHistoryBadge = screen.getByTestId(`no-active-history-${BARE_ISSUER_ID}`);
    expect(noHistoryBadge).toHaveTextContent('No active history');
    expect(noHistoryBadge.className).toContain('italic');
    expect(screen.getByText('Unnamed Issuer')).toBeInTheDocument();
  });

  it('syncs status, country, q, and global as_of filters to URL params and queries /issuers/summaries', async () => {
    const capturedQueries: URLSearchParams[] = [];

    server.use(
      http.get('/health', () => HttpResponse.json(HEALTHY_RESPONSE)),
      http.get('/api/v1/issuers/summaries', ({ request }) => {
        const url = new URL(request.url);
        capturedQueries.push(url.searchParams);

        const asOf = url.searchParams.get('as_of');
        const status = url.searchParams.get('status');
        const country = url.searchParams.get('country');
        const q = url.searchParams.get('q');

        const items = DIRECTORY_ITEMS.filter((item) => {
          if (status && item.status !== status) return false;
          if (country && item.country !== country) return false;
          if (q && !(item.legal_name ?? '').toLowerCase().includes(q.toLowerCase())) return false;
          return true;
        }).map((item) =>
          asOf === '2005-06-30' && item.issuer_id === APPLE_ID
            ? {
                ...item,
                legal_name: 'Apple Computer, Inc.',
                history_valid_from: '1980-12-12',
                history_valid_to: '2007-01-09',
              }
            : item,
        );

        return HttpResponse.json({
          items,
          total: items.length,
          limit: Number(url.searchParams.get('limit') ?? '25'),
          offset: Number(url.searchParams.get('offset') ?? '0'),
        });
      }),
    );

    renderAppAt(['/issuers']);
    expect(await screen.findByText('Apple Inc.')).toBeInTheDocument();

    // Apply status filter
    fireEvent.change(screen.getByLabelText('Issuer status'), {
      target: { value: 'active' },
    });

    await waitFor(() => {
      expect(screen.getByTestId('location-observer')).toHaveTextContent('/issuers?status=active');
    });

    // Apply country filter (lowercase input auto-uppercased)
    fireEvent.change(screen.getByLabelText(/Domicile/i), {
      target: { value: 'us' },
    });

    await waitFor(() => {
      expect(screen.getByTestId('location-observer')).toHaveTextContent(
        '/issuers?status=active&country=US',
      );
    });

    // Apply search query q and press Enter for immediate commit
    const searchInput = screen.getByLabelText(/Legal Name or CIK/i);
    fireEvent.change(searchInput, { target: { value: 'Apple' } });
    fireEvent.keyDown(searchInput, { key: 'Enter' });

    await waitFor(() => {
      expect(screen.getByTestId('location-observer')).toHaveTextContent(
        '/issuers?status=active&country=US&q=Apple',
      );
    });

    // Set global Time Machine as_of date
    fireEvent.change(screen.getByLabelText(/As-of date/i), {
      target: { value: '2005-06-30' },
    });

    // Historical name is returned from GET /api/v1/issuers/summaries?as_of=2005-06-30...
    expect(await screen.findByText('Apple Computer, Inc.')).toBeInTheDocument();
    expect(screen.getByTestId('issuers-temporal-horizon')).toHaveTextContent('PIT 2005-06-30');

    const lastParams = capturedQueries[capturedQueries.length - 1];
    expect(lastParams?.get('status')).toBe('active');
    expect(lastParams?.get('country')).toBe('US');
    expect(lastParams?.get('q')).toBe('Apple');
    expect(lastParams?.get('as_of')).toBe('2005-06-30');

    // Clear filters resets q/status/country while keeping ?as_of=2005-06-30
    fireEvent.click(screen.getByRole('button', { name: /Clear \(3\)/i }));
    await waitFor(() => {
      expect(screen.getByTestId('location-observer')).toHaveTextContent('/issuers?as_of=2005-06-30');
    });
  });

  it('supports exact server-side pagination (total, limit, offset) and page-size changes', async () => {
    const requestedOffsets: Array<{ limit: number; offset: number }> = [];

    server.use(
      http.get('/health', () => HttpResponse.json(HEALTHY_RESPONSE)),
      http.get('/api/v1/issuers/summaries', ({ request }) => {
        const url = new URL(request.url);
        const limit = Number(url.searchParams.get('limit') ?? '25');
        const offset = Number(url.searchParams.get('offset') ?? '0');
        requestedOffsets.push({ limit, offset });

        const total = 52;
        const count = Math.max(0, Math.min(limit, total - offset));
        const items: IssuerSummaryResponse[] = Array.from({ length: count }, (_, idx) => {
          const num = offset + idx + 1;
          return {
            issuer_id: `00000000-0000-4000-8000-${String(num).padStart(12, '0')}`,
            status: 'active',
            created_at: '2020-01-01T00:00:00Z',
            updated_at: '2024-01-01T00:00:00Z',
            legal_name: `Issuer Corporation #${num}`,
            cik: String(100000 + num).padStart(10, '0'),
            country: 'US',
            history_valid_from: '2020-01-01',
            history_valid_to: null,
            instrument_count: 1,
          };
        });

        return HttpResponse.json({ items, total, limit, offset });
      }),
    );

    renderAppAt(['/issuers']);

    expect(await screen.findByText('Issuer Corporation #1')).toBeInTheDocument();
    expect(screen.getByTestId('issuers-total-count')).toHaveTextContent('52');
    expect(screen.getByText('52 records')).toBeInTheDocument();
    expect(screen.getByText('Page 1 of 3')).toBeInTheDocument();

    // Navigate to Page 2
    fireEvent.click(screen.getByRole('button', { name: 'Next page' }));
    expect(await screen.findByText('Issuer Corporation #26')).toBeInTheDocument();
    expect(screen.getByText('Page 2 of 3')).toBeInTheDocument();
    expect(screen.getByTestId('location-observer')).toHaveTextContent('/issuers?page=2');

    // Change page size to 10 -> resets to Page 1 of 6
    fireEvent.change(screen.getByLabelText('Rows per page'), {
      target: { value: '10' },
    });
    expect(await screen.findByText('Issuer Corporation #1')).toBeInTheDocument();
    expect(screen.getByText('Page 1 of 6')).toBeInTheDocument();
    expect(screen.getByTestId('location-observer')).toHaveTextContent('/issuers?limit=10');

    expect(requestedOffsets).toContainEqual({ limit: 25, offset: 0 });
    expect(requestedOffsets).toContainEqual({ limit: 25, offset: 25 });
    expect(requestedOffsets).toContainEqual({ limit: 10, offset: 0 });
  });

  it('navigates to IssuerDetailPage preserving ?as_of and renders IssuerHistoryTimeline with active & PIT highlights', async () => {
    const pitHistoryRequests: string[] = [];

    server.use(
      http.get('/health', () => HttpResponse.json(HEALTHY_RESPONSE)),
      http.get('/api/v1/issuers/summaries', () =>
        HttpResponse.json({
          items: [
            {
              ...DIRECTORY_ITEMS[0],
              legal_name: 'Apple Computer, Inc.',
              history_valid_from: '1980-12-12',
              history_valid_to: '2007-01-09',
            },
          ],
          total: 1,
          limit: 25,
          offset: 0,
        }),
      ),
      http.get(`/api/v1/issuers/${APPLE_ID}`, () => HttpResponse.json(APPLE_ISSUER)),
      http.get(`/api/v1/issuers/${APPLE_ID}/history/active`, () =>
        HttpResponse.json(APPLE_HISTORY[1]),
      ),
      http.get(`/api/v1/issuers/${APPLE_ID}/history`, ({ request }) => {
        const asOf = new URL(request.url).searchParams.get('as_of');
        if (asOf) {
          pitHistoryRequests.push(asOf);
          return HttpResponse.json([APPLE_HISTORY[0]]);
        }
        return HttpResponse.json(APPLE_HISTORY);
      }),
    );

    renderAppAt(['/issuers?as_of=2005-06-30']);
    expect(await screen.findByText('Apple Computer, Inc.')).toBeInTheDocument();

    // Click Dossier link to navigate to IssuerDetailPage with ?as_of preserved
    fireEvent.click(screen.getByRole('link', { name: /Dossier/i }));

    expect(
      await screen.findByRole('heading', { name: 'Apple Computer, Inc.' }),
    ).toBeInTheDocument();
    expect(screen.getByTestId('location-observer')).toHaveTextContent(
      `/issuers/${APPLE_ID}?as_of=2005-06-30`,
    );
    expect(screen.getByTestId('issuer-detail-pit-stamp')).toHaveTextContent('PIT 2005-06-30');
    expect(screen.getByTestId('issuer-detail-cik')).toHaveTextContent('0000320193');
    expect(screen.getByTestId('issuer-detail-country')).toHaveTextContent('US');

    // Visual TemporalIntervalBar renders both intervals and vermilion as_of cursor
    expect(
      screen.getByTestId(`temporal-segment-${APPLE_HISTORY[0]!.issuer_history_id}`),
    ).toHaveAttribute('data-active-at-as-of', 'true');
    expect(
      screen.getByTestId(`temporal-segment-${APPLE_HISTORY[1]!.issuer_history_id}`),
    ).toHaveAttribute('data-active-at-as-of', 'false');
    expect(screen.getByTestId('temporal-as-of-cursor')).toBeInTheDocument();

    // Chronological table clearly marks Active interval AND as_of Match row
    const activeBadge = screen.getByTestId(
      `history-active-badge-${APPLE_HISTORY[1]!.issuer_history_id}`,
    );
    expect(activeBadge).toHaveTextContent('Active');

    const pitBadge = screen.getByTestId(
      `history-pit-badge-${APPLE_HISTORY[0]!.issuer_history_id}`,
    );
    expect(pitBadge).toHaveTextContent('as_of Match');

    // PIT-matched table row receives highlight styling
    const pitRow = pitBadge.closest('tr');
    expect(pitRow?.className).toContain('border-l-vermilion');

    expect(pitHistoryRequests).toContain('2005-06-30');
  });

  it('handles bare issuers (404 on /history/active) and 404 missing issuers cleanly', async () => {
    server.use(
      http.get('/health', () => HttpResponse.json(HEALTHY_RESPONSE)),
      http.get(`/api/v1/issuers/${BARE_ISSUER_ID}`, () => HttpResponse.json(BARE_ISSUER)),
      http.get(`/api/v1/issuers/${BARE_ISSUER_ID}/history`, () => HttpResponse.json([])),
      http.get(`/api/v1/issuers/${BARE_ISSUER_ID}/history/active`, () =>
        HttpResponse.json(
          {
            type: 'about:blank',
            title: 'Not Found',
            status: 404,
            code: 'not_found',
            detail: 'No active issuer_history record found.',
          },
          { status: 404, headers: { 'Content-Type': 'application/problem+json' } },
        ),
      ),
      http.get(`/api/v1/issuers/${MISSING_ISSUER_ID}`, () =>
        HttpResponse.json(
          {
            type: 'about:blank',
            title: 'Issuer Not Found',
            status: 404,
            code: 'not_found',
            detail: `Issuer ${MISSING_ISSUER_ID} was not found.`,
          },
          {
            status: 404,
            headers: {
              'Content-Type': 'application/problem+json',
              'X-Request-ID': 'req-issuer-404',
            },
          },
        ),
      ),
    );

    // 1. Bare issuer renders cleanly with fallback badge & empty timeline state
    const { unmount } = renderAppAt([`/issuers/${BARE_ISSUER_ID}`]);
    expect(await screen.findByRole('heading', { name: 'Unnamed Issuer' })).toBeInTheDocument();
    expect(screen.getByTestId('issuer-detail-no-history-badge')).toHaveTextContent(
      'No active history',
    );
    expect(await screen.findByText('No temporal history recorded')).toBeInTheDocument();
    unmount();

    // 2. Missing issuer renders ProblemAlert with X-Request-ID
    renderAppAt([`/issuers/${MISSING_ISSUER_ID}`]);
    const alert = await screen.findByRole('alert');
    expect(within(alert).getByText('Unable to load issuer dossier')).toBeInTheDocument();
    expect(within(alert).getByTestId('problem-request-id')).toHaveTextContent('req-issuer-404');
  });

  it('syncs detail tabs to ?tab= URL param and renders declarative FE-06/FE-07/FE-14/FE-15 tab outlets', async () => {
    const user = userEvent.setup();

    server.use(
      http.get(`/api/v1/issuers/${APPLE_ID}`, () => HttpResponse.json(APPLE_ISSUER)),
      http.get(`/api/v1/issuers/${APPLE_ID}/history`, () => HttpResponse.json(APPLE_HISTORY)),
      http.get(`/api/v1/issuers/${APPLE_ID}/history/active`, () =>
        HttpResponse.json(APPLE_HISTORY[1]),
      ),
    );

    renderDetailWithSlots(`/issuers/${APPLE_ID}?as_of=2022-06-30`, {
      renderHeaderActions: (ctx) => (
        <button type="button">Curate {ctx.issuer.status}</button>
      ),
      renderHistoryActions: (ctx) => (
        <button type="button">Transition ({ctx.history.length})</button>
      ),
      renderInstrumentsTab: (ctx) => (
        <div data-testid="custom-instruments-outlet">
          Instruments for {ctx.activeHistory?.legal_name} (as_of: {ctx.asOfDate})
        </div>
      ),
      renderFilingsTab: (ctx) => (
        <div data-testid="custom-filings-outlet">Filings for {ctx.issuer.issuer_id}</div>
      ),
      renderCorporateActionsTab: (ctx) => (
        <div data-testid="custom-ca-outlet">CA Ledger for {ctx.issuer.issuer_id}</div>
      ),
    });

    expect(await screen.findByRole('button', { name: 'Curate active' })).toBeInTheDocument();
    expect(await screen.findByRole('button', { name: 'Transition (2)' })).toBeInTheDocument();

    // Switch to Instruments tab
    await user.click(screen.getByRole('tab', { name: 'Instruments' }));
    expect(screen.getByTestId('custom-instruments-outlet')).toHaveTextContent(
      'Instruments for Apple Inc. (as_of: 2022-06-30)',
    );
    expect(screen.getByTestId('location-observer')).toHaveTextContent(
      `/issuers/${APPLE_ID}?as_of=2022-06-30&tab=instruments`,
    );

    // Switch to Filings tab
    await user.click(screen.getByRole('tab', { name: 'Filings' }));
    expect(screen.getByTestId('custom-filings-outlet')).toHaveTextContent(
      `Filings for ${APPLE_ID}`,
    );

    // Switch to Corporate Actions tab
    await user.click(screen.getByRole('tab', { name: 'Corporate Actions' }));
    expect(screen.getByTestId('custom-ca-outlet')).toHaveTextContent(`CA Ledger for ${APPLE_ID}`);

    // Switching back to Temporal History removes redundant ?tab= param while keeping ?as_of=
    await user.click(screen.getByRole('tab', { name: /Temporal History/i }));
    expect(screen.getByTestId('location-observer')).toHaveTextContent(
      `/issuers/${APPLE_ID}?as_of=2022-06-30`,
    );
  });
});
