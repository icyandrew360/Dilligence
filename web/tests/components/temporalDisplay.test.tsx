import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router';
import { describe, expect, it, vi } from 'vitest';
import {
  EntityLinkChip,
  JsonDiffViewer,
  StatusBadge,
  TemporalIntervalBar,
  TemporalRangeBadge,
  type TemporalIntervalItem,
} from '@/components/data-display';

describe('FE-03: TemporalRangeBadge', () => {
  it('formats open-ended intervals with Present and a half-open exclusivity tooltip', () => {
    render(<TemporalRangeBadge validFrom="2020-01-01" validTo={null} />);

    const badge = screen.getByText('[2020-01-01 → Present]').closest('span[title]');
    expect(badge).not.toBeNull();
    expect(badge).toHaveAttribute('data-open-ended', 'true');
    expect(badge?.getAttribute('title')).toContain('[2020-01-01, ∞)');
    expect(badge?.getAttribute('title')).toContain('inclusive of start date 2020-01-01');
  });

  it('formats closed intervals and enforces half-open [valid_from, valid_to) exclusivity on asOfDate', () => {
    const { rerender } = render(
      <TemporalRangeBadge
        validFrom="2020-01-01"
        validTo="2024-06-30"
        asOfDate="2020-01-01"
      />,
    );

    const atStart = screen.getByText('[2020-01-01 → 2024-06-30]').closest('span[title]');
    expect(atStart).toHaveAttribute('data-open-ended', 'false');
    expect(atStart).toHaveAttribute('data-active-at-as-of', 'true');
    expect(atStart?.getAttribute('title')).toContain('[2020-01-01, 2024-06-30)');
    expect(atStart?.getAttribute('title')).toContain('exclusive of end date 2024-06-30');

    // Exactly on validTo must NOT be active because [valid_from, valid_to) is half-open.
    rerender(
      <TemporalRangeBadge
        validFrom="2020-01-01"
        validTo="2024-06-30"
        asOfDate="2024-06-30"
      />,
    );
    const atEnd = screen.getByText('[2020-01-01 → 2024-06-30]').closest('span[title]');
    expect(atEnd).toHaveAttribute('data-active-at-as-of', 'false');
  });
});

describe('FE-03: TemporalIntervalBar', () => {
  const gappedIntervals: TemporalIntervalItem[] = [
    {
      id: 'v1',
      label: 'Apple Computer Inc.',
      validFrom: '2000-01-01',
      validTo: '2007-01-09',
    },
    {
      id: 'v2',
      label: 'Apple Inc.',
      validFrom: '2008-01-01',
      validTo: null,
    },
  ];

  it('visualizes gapped SCD2 intervals, renders the as_of cursor, and supports selection', async () => {
    const user = userEvent.setup();
    const onSelect = vi.fn();

    render(
      <TemporalIntervalBar
        intervals={gappedIntervals}
        asOfDate="2005-06-15"
        referenceEndDate="2025-01-01"
        onSelectInterval={onSelect}
        label="Issuer Legal Name History"
      />,
    );

    expect(screen.getByTestId('temporal-gap-count')).toHaveTextContent('1 gap');
    expect(screen.getAllByTestId('temporal-interval-gap')).toHaveLength(1);
    expect(screen.getByTestId('temporal-as-of-cursor')).toBeInTheDocument();

    const seg1 = screen.getByTestId('temporal-segment-v1');
    const seg2 = screen.getByTestId('temporal-segment-v2');
    expect(seg1).toHaveAttribute('data-active-at-as-of', 'true');
    expect(seg2).toHaveAttribute('data-active-at-as-of', 'false');

    await user.click(seg2);
    expect(onSelect).toHaveBeenCalledTimes(1);
    expect(onSelect).toHaveBeenCalledWith(gappedIntervals[1]);
  });

  it('marks contiguous intervals without gap indicators', () => {
    render(
      <TemporalIntervalBar
        intervals={[
          { id: 't1', label: 'FB', validFrom: '2012-05-18', validTo: '2022-06-09' },
          { id: 't2', label: 'META', validFrom: '2022-06-09', validTo: null },
        ]}
        asOfDate="2022-06-09"
        referenceEndDate="2025-01-01"
      />,
    );

    expect(screen.getByText('contiguous')).toBeInTheDocument();
    expect(screen.queryByTestId('temporal-interval-gap')).not.toBeInTheDocument();
    // On transition date 2022-06-09, FB [2012-05-18, 2022-06-09) is closed and META is active.
    expect(screen.getByTestId('temporal-segment-t1')).toHaveAttribute(
      'data-active-at-as-of',
      'false',
    );
    expect(screen.getByTestId('temporal-segment-t2')).toHaveAttribute(
      'data-active-at-as-of',
      'true',
    );
  });
});

describe('FE-03: StatusBadge', () => {
  it('renders canonical labels across all centralized OpenAPI enum domains', () => {
    render(
      <div>
        <StatusBadge kind="issuerStatus" value="active" />
        <StatusBadge kind="instrumentStatus" value="matured" />
        <StatusBadge kind="listingStatus" value="suspended" />
        <StatusBadge kind="securityType" value="common_stock" />
        <StatusBadge kind="delistingReason" value="non_compliance" />
        <StatusBadge kind="corporateActionStatus" value="quarantined" />
        <StatusBadge kind="corporateActionType" value="exchange_transfer" />
        <StatusBadge kind="lineageEventType" value="spinoff" />
        <StatusBadge kind="affectedEntityRole" value="promoted_primary" />
      </div>,
    );

    expect(screen.getByText('Active')).toBeInTheDocument();
    expect(screen.getByText('Matured')).toBeInTheDocument();
    expect(screen.getByText('Suspended')).toBeInTheDocument();
    expect(screen.getByText('Common Stock')).toBeInTheDocument();
    expect(screen.getByText('Non-Compliance')).toBeInTheDocument();
    expect(screen.getByText('Quarantined')).toBeInTheDocument();
    expect(screen.getByText('Exchange Transfer')).toBeInTheDocument();
    expect(screen.getByText('Spinoff')).toBeInTheDocument();
    expect(screen.getByText('Promoted Primary')).toBeInTheDocument();
  });
});

describe('FE-03: EntityLinkChip', () => {
  it('links to canonical entity routes preserving ?as_of=, truncates UUID to 8 chars, and copies full UUID', async () => {
    const user = userEvent.setup();
    const writeText = vi.fn().mockResolvedValue(undefined);
    Object.defineProperty(navigator, 'clipboard', {
      value: { writeText },
      configurable: true,
    });
    const onCopy = vi.fn();

    const fullUuid = '550e8400-e29b-41d4-a716-446655440000';

    render(
      <MemoryRouter initialEntries={['/universe?as_of=2022-06-30']}>
        <EntityLinkChip
          entityType="issuer"
          id={fullUuid}
          label="Apple Inc."
          onCopy={onCopy}
        />
      </MemoryRouter>,
    );

    const link = screen.getByRole('link', { name: /Apple Inc\./i });
    expect(link).toHaveAttribute('href', `/issuers/${fullUuid}?as_of=2022-06-30`);

    const uuidEl = screen.getByTestId('entity-chip-uuid');
    expect(uuidEl).toHaveTextContent('(550e8400)');
    expect(uuidEl).toHaveAttribute('title', fullUuid);

    const copyBtn = screen.getByRole('button', { name: `Copy full UUID ${fullUuid}` });
    await user.click(copyBtn);

    expect(writeText).toHaveBeenCalledWith(fullUuid);
    expect(onCopy).toHaveBeenCalledWith(fullUuid);
  });
});

describe('FE-03: JsonDiffViewer', () => {
  it('highlights added, removed, and modified paths and supports Changes Only filtering', async () => {
    const user = userEvent.setup();

    render(
      <JsonDiffViewer
        title="Issuer Rename Diff"
        before={{ legal_name: 'Facebook Inc.', country: 'US', obsolete_flag: true }}
        after={{ legal_name: 'Meta Platforms Inc.', country: 'US', cik: '0001326801' }}
      />,
    );

    expect(screen.getByText('3 changes')).toBeInTheDocument();
    expect(screen.getByText('country')).toBeInTheDocument();
    expect(screen.getByText('legal_name')).toBeInTheDocument();
    expect(screen.getByText('cik')).toBeInTheDocument();
    expect(screen.getByText('obsolete_flag')).toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: 'Changes Only' }));

    expect(screen.queryByText('country')).not.toBeInTheDocument();
    expect(screen.getByText('legal_name')).toBeInTheDocument();
    expect(screen.getByText('cik')).toBeInTheDocument();
    expect(screen.getByText('obsolete_flag')).toBeInTheDocument();
  });
});
