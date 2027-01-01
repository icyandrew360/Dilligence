import { render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import type { ColumnDef } from '@tanstack/react-table';
import { describe, expect, it, vi } from 'vitest';
import { DataTable, type DataTableExportColumn } from '@/components/data-display';

interface SecurityRow {
  ticker: string;
  legal_name: string;
  exchange: string;
  instruments: number;
}

const SAMPLE_ROWS: SecurityRow[] = [
  { ticker: 'MSFT', legal_name: 'Microsoft Corp', exchange: 'XNAS', instruments: 2 },
  { ticker: 'AAPL', legal_name: 'Apple, Inc.', exchange: 'XNAS', instruments: 1 },
  { ticker: 'BRK.A', legal_name: '=Berkshire Hathaway', exchange: 'XNYS', instruments: 3 },
];

const COLUMNS: ColumnDef<SecurityRow>[] = [
  { accessorKey: 'ticker', header: 'Ticker' },
  { accessorKey: 'legal_name', header: 'Legal Name' },
  { accessorKey: 'exchange', header: 'Exchange' },
  { accessorKey: 'instruments', header: 'Instruments' },
];

describe('FE-03: DataTable', () => {
  it('supports sorting, global search filtering, and formula-safe CSV / JSON export', async () => {
    const user = userEvent.setup();
    const onExportCsv = vi.fn();
    const onExportJson = vi.fn();

    render(
      <DataTable
        data={SAMPLE_ROWS}
        columns={COLUMNS}
        searchable
        enableExport
        exportFilename="universe-snapshot"
        onExportCsv={onExportCsv}
        onExportJson={onExportJson}
      />,
    );

    // Click Ticker header to sort ascending -> AAPL first.
    await user.click(screen.getByRole('button', { name: 'Ticker' }));
    const tbody = screen.getAllByRole('rowgroup')[1]!;
    const firstRowCells = within(tbody).getAllByRole('row')[0]!;
    expect(within(firstRowCells).getByText('AAPL')).toBeInTheDocument();

    // Export CSV should include formula-injection neutralization and RFC 4180 quoting.
    await user.click(screen.getByRole('button', { name: /Export CSV/i }));
    expect(onExportCsv).toHaveBeenCalledTimes(1);

    const [csvText, csvFilename] = onExportCsv.mock.calls[0] as [string, string];
    expect(csvFilename).toBe('universe-snapshot.csv');
    expect(csvText).toBe(
      [
        'Ticker,Legal Name,Exchange,Instruments',
        'MSFT,Microsoft Corp,XNAS,2',
        'AAPL,"Apple, Inc.",XNAS,1',
        "BRK.A,'=Berkshire Hathaway,XNYS,3",
      ].join('\r\n'),
    );

    // Filter rows to XNYS and export JSON -> only filtered rows exported.
    await user.type(screen.getByPlaceholderText('Filter rows…'), 'XNYS');
    expect(screen.getByText('1 record')).toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: 'JSON' }));
    expect(onExportJson).toHaveBeenCalledTimes(1);
    const [jsonText, jsonFilename] = onExportJson.mock.calls[0] as [string, string];
    expect(jsonFilename).toBe('universe-snapshot.json');
    expect(JSON.parse(jsonText)).toEqual([SAMPLE_ROWS[2]]);
  });

  it('uses explicit exportColumns and triggers browser Blob download when no override callback is given', async () => {
    const user = userEvent.setup();
    const createObjectURL = vi.fn().mockReturnValue('blob:mock-csv');
    const revokeObjectURL = vi.fn();
    const clickSpy = vi
      .spyOn(HTMLAnchorElement.prototype, 'click')
      .mockImplementation(() => {});

    const origCreateObjectUrl = URL.createObjectURL;
    const origRevokeObjectUrl = URL.revokeObjectURL;
    URL.createObjectURL = createObjectURL;
    URL.revokeObjectURL = revokeObjectURL;

    try {
      const exportColumns: DataTableExportColumn<SecurityRow>[] = [
        { header: 'Symbol', accessor: (row) => row.ticker },
        { header: 'MIC', accessor: (row) => row.exchange },
      ];

      render(
        <DataTable
          data={SAMPLE_ROWS}
          columns={COLUMNS}
          enableExport
          exportFilename="custom-export"
          exportColumns={exportColumns}
        />,
      );

      await user.click(screen.getByRole('button', { name: /Export CSV/i }));

      expect(createObjectURL).toHaveBeenCalledTimes(1);
      expect(clickSpy).toHaveBeenCalledTimes(1);
      expect(revokeObjectURL).toHaveBeenCalledWith('blob:mock-csv');
    } finally {
      clickSpy.mockRestore();
      URL.createObjectURL = origCreateObjectUrl;
      URL.revokeObjectURL = origRevokeObjectUrl;
    }
  });

  it('supports server-side pagination, loading skeletons, and empty states', async () => {
    const user = userEvent.setup();
    const onPaginationChange = vi.fn();

    const { rerender } = render(
      <DataTable
        data={SAMPLE_ROWS}
        columns={COLUMNS}
        paginationMode="server"
        serverPagination={{
          totalCount: 75,
          pageIndex: 0,
          pageSize: 25,
          onPaginationChange,
        }}
      />,
    );

    expect(screen.getByText('75 records')).toBeInTheDocument();
    expect(screen.getByText('Page 1 of 3')).toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: 'Next page' }));
    expect(onPaginationChange).toHaveBeenCalledWith({ pageIndex: 1, pageSize: 25 });

    // Loading state
    rerender(<DataTable data={[]} columns={COLUMNS} isLoading skeletonRows={4} />);
    expect(screen.getAllByTestId('datatable-skeleton-row')).toHaveLength(4);

    // Empty state
    rerender(
      <DataTable
        data={[]}
        columns={COLUMNS}
        emptyTitle="No issuers match"
        emptyDescription="Clear filters to see all issuers."
      />,
    );
    expect(screen.getByText('No issuers match')).toBeInTheDocument();
    expect(screen.getByText('Clear filters to see all issuers.')).toBeInTheDocument();
  });
});
