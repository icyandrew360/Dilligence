import { QueryClientProvider } from '@tanstack/react-query';
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { http, HttpResponse } from 'msw';
import { MemoryRouter, useLocation } from 'react-router';
import { describe, expect, it } from 'vitest';
import { AppRoutes } from '@/App';
import type { components } from '@/core/api/generated/schema';
import { createQueryClient } from '@/core/api/queryClient';
import {
  CurationGuard,
  PointInTimeProvider,
  usePointInTime,
  withPreservedAsOf,
} from '@/core/context/PointInTimeContext';
import { server } from '../mocks/server';

type HealthResponse = components['schemas']['HealthResponse'];

const HEALTHY_RESPONSE: HealthResponse = {
  status: 'ok',
  services: {
    postgres: {
      ok: true,
      latency_ms: 4.1,
      error: null,
    },
    clickhouse: {
      ok: true,
      latency_ms: 14.6,
      error: null,
    },
  },
};

const DEGRADED_RESPONSE: HealthResponse = {
  status: 'degraded',
  services: {
    postgres: {
      ok: true,
      latency_ms: 4.2,
      error: null,
    },
    clickhouse: {
      ok: false,
      latency_ms: 2501.4,
      error: 'connection refused on tcp://clickhouse:8123',
    },
  },
};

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

describe('FE-02: App Shell, Point-in-Time Context & System Health Drawer', () => {
  it('updates ?as_of=YYYY-MM-DD in the URL, tints PIT mode, persists across sidebar navigation, and returns to Live', async () => {
    server.use(
      http.get('/health', () =>
        HttpResponse.json(HEALTHY_RESPONSE, {
          status: 200,
          headers: { 'X-Request-ID': 'req-pit-nav' },
        }),
      ),
      http.get('/api/v1/issuers/summaries', () =>
        HttpResponse.json({ items: [], total: 0, limit: 25, offset: 0 }),
      ),
    );

    renderAppAt(['/universe?tab=diff']);

    // Wait for lazy placeholder route to resolve
    expect(
      await screen.findByRole('heading', { name: /Point-in-Time Equity Universe/i }),
    ).toBeInTheDocument();

    // Initially Live mode
    const header = screen.getByRole('banner');
    expect(header).toHaveAttribute('data-pit-mode', 'live');
    expect(screen.getByTestId('pit-mode-badge')).toHaveTextContent(/Live/i);

    // Change global as_of date
    const dateInput = screen.getByLabelText(/As-of date/i);
    fireEvent.change(dateInput, { target: { value: '2022-06-30' } });

    // URL includes ?as_of=2022-06-30 while preserving existing ?tab=diff
    expect(screen.getByTestId('location-observer')).toHaveTextContent(
      '/universe?tab=diff&as_of=2022-06-30',
    );
    expect(header).toHaveAttribute('data-pit-mode', 'historical');
    expect(screen.getByTestId('pit-mode-badge')).toHaveTextContent('PIT ARCHIVE: 2022-06-30');

    // Navigate via sidebar to Issuers and verify ?as_of persists
    const nav = screen.getByRole('navigation', { name: /Security Master sections/i });
    fireEvent.click(within(nav).getByRole('link', { name: /Issuers/i }));

    expect(await screen.findByRole('heading', { name: /Issuer Directory/i })).toBeInTheDocument();
    expect(screen.getByTestId('location-observer')).toHaveTextContent('/issuers?as_of=2022-06-30');
    expect(screen.getByText('PIT 2022-06-30')).toBeInTheDocument();

    // Navigate via sidebar to Resolution and verify ?as_of still persists
    fireEvent.click(within(nav).getByRole('link', { name: /Resolution/i }));
    expect(
      await screen.findByRole('heading', { name: /Point-in-Time Resolution Studio/i }),
    ).toBeInTheDocument();
    expect(screen.getByTestId('location-observer')).toHaveTextContent('/resolve?as_of=2022-06-30');

    // Return to Live clears ?as_of from the URL
    fireEvent.click(screen.getByRole('button', { name: /Return to Live/i }));
    expect(screen.getByTestId('location-observer')).toHaveTextContent('/resolve');
    expect(header).toHaveAttribute('data-pit-mode', 'live');
  });

  it('preserves ?as_of on root redirect and ignores invalid ?as_of dates', async () => {
    server.use(http.get('/health', () => HttpResponse.json(HEALTHY_RESPONSE, { status: 200 })));

    const { unmount } = renderAppAt(['/?as_of=2021-12-31']);
    expect(
      await screen.findByRole('heading', { name: /Point-in-Time Equity Universe/i }),
    ).toBeInTheDocument();
    expect(screen.getByTestId('location-observer')).toHaveTextContent('/universe?as_of=2021-12-31');
    expect(screen.getByTestId('pit-mode-badge')).toHaveTextContent('PIT ARCHIVE: 2021-12-31');
    unmount();

    renderAppAt(['/universe?as_of=2022-02-30']);
    expect(
      await screen.findByRole('heading', { name: /Point-in-Time Equity Universe/i }),
    ).toBeInTheDocument();
    expect(screen.getByRole('banner')).toHaveAttribute('data-pit-mode', 'live');
  });

  it('renders a small, unassuming health trigger without a pill and opens the drawer on healthy (200) responses', async () => {
    server.use(
      http.get('/health', () =>
        HttpResponse.json(HEALTHY_RESPONSE, {
          status: 200,
          headers: { 'X-Request-ID': 'req-health-200' },
        }),
      ),
    );

    renderAppAt(['/universe']);

    const trigger = screen.getByTestId('health-status-trigger');
    await waitFor(() => {
      expect(trigger).toHaveTextContent('2/2 OK · 14.6 ms');
    });

    // Explicitly verify unassuming, non-pill styling (no border or pill capsule classes)
    expect(trigger.className).toContain('bg-transparent');
    expect(trigger.className).toContain('border-0');
    expect(trigger.className).not.toContain('rounded-full');

    // Open HealthStatusDrawer
    fireEvent.click(trigger);

    const dialog = screen.getByRole('dialog', { name: /System Health/i });
    expect(dialog).toBeInTheDocument();
    expect(within(dialog).getByText(/GET \/health · 200 OK/i)).toBeInTheDocument();
    expect(within(dialog).getByText(/X-Request-ID: req-health-200/i)).toBeInTheDocument();

    const pgCard = within(dialog).getByTestId('health-service-postgres');
    expect(within(pgCard).getByText('PostgreSQL (dilligence)')).toBeInTheDocument();
    expect(within(pgCard).getByText('OPERATIONAL')).toBeInTheDocument();
    expect(within(pgCard).getByText('4.1 ms')).toBeInTheDocument();

    const chCard = within(dialog).getByTestId('health-service-clickhouse');
    expect(within(chCard).getByText('ClickHouse (dilligence_ts)')).toBeInTheDocument();
    expect(within(chCard).getByText('OPERATIONAL')).toBeInTheDocument();
    expect(within(chCard).getByText('14.6 ms')).toBeInTheDocument();

    expect(within(dialog).getByText('0 active errors')).toBeInTheDocument();

    // Escape closes the drawer
    fireEvent.keyDown(window, { key: 'Escape' });
    expect(screen.queryByRole('dialog', { name: /System Health/i })).not.toBeInTheDocument();
  });

  it('parses degraded (503) HealthResponse JSON and displays per-service ok, latency_ms, and error details', async () => {
    let callCount = 0;
    server.use(
      http.get('/health', () => {
        callCount += 1;
        if (callCount === 1) {
          return HttpResponse.json(DEGRADED_RESPONSE, {
            status: 503,
            headers: { 'X-Request-ID': 'req-health-503' },
          });
        }
        return HttpResponse.json(HEALTHY_RESPONSE, {
          status: 200,
          headers: { 'X-Request-ID': 'req-health-recovered' },
        });
      }),
    );

    renderAppAt(['/universe']);

    const trigger = screen.getByTestId('health-status-trigger');
    await waitFor(() => {
      expect(trigger).toHaveTextContent('1/2 Degraded');
    });

    fireEvent.click(trigger);

    const dialog = screen.getByRole('dialog', { name: /System Health/i });
    expect(within(dialog).getByText(/GET \/health · 503 SERVICE UNAVAILABLE/i)).toBeInTheDocument();

    const pgCard = within(dialog).getByTestId('health-service-postgres');
    expect(within(pgCard).getByText('OPERATIONAL')).toBeInTheDocument();
    expect(within(pgCard).getByText('4.2 ms')).toBeInTheDocument();

    const chCard = within(dialog).getByTestId('health-service-clickhouse');
    expect(within(chCard).getByText('DEGRADED')).toBeInTheDocument();
    expect(within(chCard).getByText('2501.4 ms')).toBeInTheDocument();
    expect(
      within(chCard).getByText('connection refused on tcp://clickhouse:8123'),
    ).toBeInTheDocument();
    expect(within(dialog).getByText('1 active error')).toBeInTheDocument();

    // Clicking re-probe recovers when backend returns 200
    fireEvent.click(within(dialog).getByRole('button', { name: /Re-probe system health/i }));
    await waitFor(() => {
      expect(within(dialog).getByText(/GET \/health · 200 OK/i)).toBeInTheDocument();
    });
    expect(within(dialog).getByText('0 active errors')).toBeInTheDocument();
  });

  it('handles network failures gracefully when GET /health is unreachable', async () => {
    server.use(http.get('/health', () => HttpResponse.error()));

    renderAppAt(['/universe']);

    const trigger = screen.getByTestId('health-status-trigger');
    await waitFor(() => {
      expect(trigger).toHaveTextContent('Health unavailable');
    });

    fireEvent.click(trigger);
    const dialog = screen.getByRole('dialog', { name: /System Health/i });
    expect(within(dialog).getByText(/Endpoint Unreachable/i)).toBeInTheDocument();
  });

  it('toggles Research/Curate mode cleanly and enforces CurationGuard hide/disable behavior', async () => {
    server.use(http.get('/health', () => HttpResponse.json(HEALTHY_RESPONSE, { status: 200 })));

    function GuardHarness() {
      const { curationEnabled, setCurationEnabled } = usePointInTime();
      return (
        <div>
          <span data-testid="curation-state">{curationEnabled ? 'curate' : 'research'}</span>
          <button type="button" onClick={() => setCurationEnabled(!curationEnabled)}>
            Toggle Mode
          </button>
          <CurationGuard mode="hide" fallback={<span>Read-only notice</span>}>
            <button type="button">Create Issuer</button>
          </CurationGuard>
          <CurationGuard mode="disable">
            <button type="button">Delist Listing</button>
          </CurationGuard>
        </div>
      );
    }

    render(
      <MemoryRouter initialEntries={['/issuers']}>
        <PointInTimeProvider>
          <GuardHarness />
        </PointInTimeProvider>
      </MemoryRouter>,
    );

    // Defaults to Research (read-only)
    expect(screen.getByTestId('curation-state')).toHaveTextContent('research');
    expect(screen.queryByRole('button', { name: 'Create Issuer' })).not.toBeInTheDocument();
    expect(screen.getByText('Read-only notice')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Delist Listing' })).toBeDisabled();

    // Switch to Curate mode
    fireEvent.click(screen.getByRole('button', { name: 'Toggle Mode' }));
    expect(screen.getByTestId('curation-state')).toHaveTextContent('curate');
    expect(screen.getByRole('button', { name: 'Create Issuer' })).toBeEnabled();
    expect(screen.getByRole('button', { name: 'Delist Listing' })).toBeEnabled();
  });

  it('exposes Platform Roadmap forthcoming items as disabled and opens Quick Jump via Cmd+K', async () => {
    server.use(http.get('/health', () => HttpResponse.json(HEALTHY_RESPONSE, { status: 200 })));

    renderAppAt(['/filings']);
    expect(
      await screen.findByRole('heading', { name: /Regulatory Filings Archive/i }),
    ).toBeInTheDocument();

    // Roadmap items exist and are disabled
    const roadmap = screen.getByRole('region', { name: /Platform Roadmap/i });
    for (const label of ['Prices', 'Fundamentals', 'Ingestion Runs']) {
      const itemText = within(roadmap).getByText(label);
      const disabledSpan = itemText.closest('[aria-disabled="true"]');
      expect(disabledSpan).not.toBeNull();
    }

    // Research / Curate buttons in top bar toggle the page's CurationGuard button
    const curationButton = screen.getByRole('button', { name: /Curation Action/i });
    expect(curationButton).toBeDisabled();
    fireEvent.click(screen.getByRole('button', { name: 'Curate' }));
    expect(curationButton).toBeEnabled();

    // Cmd+K opens Quick Jump modal
    fireEvent.keyDown(window, { key: 'k', metaKey: true });
    expect(screen.getByRole('dialog', { name: /Quick Jump Navigation/i })).toBeInTheDocument();
    fireEvent.keyDown(window, { key: 'Escape' });
    expect(screen.queryByRole('dialog', { name: /Quick Jump Navigation/i })).not.toBeInTheDocument();
  });

  it('withPreservedAsOf merges as_of cleanly without clobbering existing query params', () => {
    expect(withPreservedAsOf('/issuers', '2022-06-30')).toBe('/issuers?as_of=2022-06-30');
    expect(withPreservedAsOf('/issuers?status=active', '2022-06-30')).toBe(
      '/issuers?status=active&as_of=2022-06-30',
    );
    expect(withPreservedAsOf('/issuers?status=active', null)).toBe('/issuers?status=active');
    expect(withPreservedAsOf('/issuers', 'invalid-date')).toBe('/issuers');
  });

  it('ICY-21: removes Security Master subtitle, aligns masthead in a shared header grid row with TimeMachineBar, and supports mobile drawer toggle', async () => {
    server.use(http.get('/health', () => HttpResponse.json(HEALTHY_RESPONSE, { status: 200 })));

    renderAppAt(['/filings?as_of=2022-06-30']);
    expect(
      await screen.findByRole('heading', { name: /Regulatory Filings Archive/i }),
    ).toBeInTheDocument();

    // Desktop masthead renders Dilligence. without the redundant "Security Master" subtitle
    const masthead = screen.getByTestId('sidebar-masthead');
    const wordmarkLink = within(masthead).getByRole('link', { name: 'Dilligence.' });
    expect(wordmarkLink).toHaveAttribute('href', '/universe?as_of=2022-06-30');
    expect(within(masthead).queryByText(/Security Master/i)).not.toBeInTheDocument();

    // Masthead and TimeMachineBar share the same CSS Grid container & bottom border class
    // without a fixed h-[84px] lock that would desync their bottom borders
    const shellGrid = screen.getByTestId('app-shell-grid');
    const banner = screen.getByRole('banner');
    expect(shellGrid.className).toContain('grid');
    expect(shellGrid.className).toContain('lg:grid-cols-[16rem_minmax(0,1fr)]');
    expect(masthead.parentElement).toBe(shellGrid);
    expect(banner.parentElement).toBe(shellGrid);
    expect(masthead).toHaveClass('border-b', 'border-rule-strong/30', 'min-h-[84px]');
    expect(masthead).not.toHaveClass('h-[84px]');
    expect(banner).toHaveClass('border-b', 'border-rule-strong/30');

    // Sticky desktop sidebar navigation remains intact
    const primaryAside = screen.getByRole('complementary', { name: /Primary navigation/i });
    expect(primaryAside.parentElement).toBe(shellGrid);
    expect(primaryAside.querySelector('.sticky')).not.toBeNull();

    // Mobile drawer toggle opens a complete SidebarNav without "Security Master" subtitle
    // and with the close button accessible
    fireEvent.click(screen.getByRole('button', { name: /Open navigation menu/i }));
    const closeButton = screen.getByRole('button', { name: /Close navigation menu/i });
    const mobileMasthead = closeButton.closest('[data-testid="sidebar-masthead"]');
    expect(mobileMasthead).not.toBeNull();
    expect(
      within(mobileMasthead as HTMLElement).getByRole('link', { name: 'Dilligence.' }),
    ).toBeInTheDocument();
    expect(
      within(mobileMasthead as HTMLElement).queryByText(/Security Master/i),
    ).not.toBeInTheDocument();

    fireEvent.click(closeButton);
    expect(screen.queryByRole('button', { name: /Close navigation menu/i })).not.toBeInTheDocument();

    // Clicking the Dilligence. wordmark navigates to /universe while preserving ?as_of
    fireEvent.click(wordmarkLink);
    expect(
      await screen.findByRole('heading', { name: /Point-in-Time Equity Universe/i }),
    ).toBeInTheDocument();
    expect(screen.getByTestId('location-observer')).toHaveTextContent('/universe?as_of=2022-06-30');
  });
});
