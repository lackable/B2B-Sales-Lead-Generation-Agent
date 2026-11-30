import { act, render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, describe, expect, test, vi } from 'vitest';
import { jsonResponse } from '../test/fakes';
import ExcelExportButton from './ExcelExportButton';

let anchorClicks;

beforeEach(() => {
  anchorClicks = [];
  URL.createObjectURL = vi.fn(() => 'blob:report');
  URL.revokeObjectURL = vi.fn();
  vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(function click() {
    anchorClicks.push({ href: this.href, download: this.download, attached: document.body.contains(this) });
  });
});

function mockExport(response) {
  const fetchMock = vi.fn(async () => response);
  vi.stubGlobal('fetch', fetchMock);
  return fetchMock;
}

const exportButton = () => screen.getByRole('button', { name: /Export to Excel|Generating|Downloaded/ });

test('starts idle with the export label', () => {
  render(<ExcelExportButton />);

  expect(exportButton()).toHaveTextContent('📊 Export to Excel');
  expect(exportButton()).toBeEnabled();
});

describe('successful export', () => {
  test('downloads the workbook under the server-provided filename and cleans up', async () => {
    const fetchMock = mockExport(jsonResponse('xlsx-bytes', {
      headers: { 'Content-Disposition': 'attachment; filename="leads_2026.xlsx"' },
    }));
    const user = userEvent.setup();
    render(<ExcelExportButton />);

    await user.click(exportButton());

    await screen.findByText('✅ Downloaded!');
    expect(fetchMock.mock.calls[0][0]).toMatch(/\/export\/consolidated$/);
    expect(anchorClicks).toEqual([{ href: 'blob:report', download: 'leads_2026.xlsx', attached: true }]);
    expect(document.querySelector('a[download]')).toBeNull();
    expect(URL.revokeObjectURL).toHaveBeenCalledWith('blob:report');
  });

  test('accepts an unquoted filename', async () => {
    mockExport(jsonResponse('x', { headers: { 'Content-Disposition': 'attachment; filename=plain.xlsx' } }));
    const user = userEvent.setup();
    render(<ExcelExportButton />);

    await user.click(exportButton());

    await screen.findByText('✅ Downloaded!');
    expect(anchorClicks[0].download).toBe('plain.xlsx');
  });

  test('falls back to a generated name without a Content-Disposition header', async () => {
    mockExport(jsonResponse('x'));
    const user = userEvent.setup();
    render(<ExcelExportButton />);

    await user.click(exportButton());

    await screen.findByText('✅ Downloaded!');
    expect(anchorClicks[0].download).toMatch(/^export_\d+\.xlsx$/);
  });

  test('shows progress while the file is being generated, then reverts the label after a moment', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    let release;
    vi.stubGlobal('fetch', vi.fn(() => new Promise((resolve) => { release = () => resolve(jsonResponse('x')); })));
    const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime });
    render(<ExcelExportButton />);

    await user.click(exportButton());
    expect(screen.getByRole('button', { name: /Generating Excel/ })).toBeDisabled();

    await act(async () => release());
    await screen.findByText('✅ Downloaded!');

    await act(() => vi.advanceTimersByTimeAsync(3600));
    expect(exportButton()).toHaveTextContent('📊 Export to Excel');
  });
});

describe('failed export', () => {
  test('shows the backend message and clears it after a few seconds', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    mockExport(jsonResponse({ detail: 'Nothing to export yet' }, { status: 400 }));
    const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime });
    render(<ExcelExportButton />);

    await user.click(exportButton());

    expect(await screen.findByText(/Nothing to export yet/)).toBeInTheDocument();
    expect(anchorClicks).toHaveLength(0);
    expect(exportButton()).toBeEnabled();

    await act(() => vi.advanceTimersByTimeAsync(6100));
    await waitFor(() => expect(screen.queryByText(/Nothing to export yet/)).not.toBeInTheDocument());
  });

  test('falls back to the HTTP status when the error has no detail', async () => {
    mockExport(jsonResponse(undefined, { status: 500 }));
    const user = userEvent.setup();
    render(<ExcelExportButton />);

    await user.click(exportButton());

    expect(await screen.findByText(/HTTP 500/)).toBeInTheDocument();
  });

  test('reports a network failure', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => { throw new Error('Failed to fetch'); }));
    const user = userEvent.setup();
    render(<ExcelExportButton />);

    await user.click(exportButton());

    expect(await screen.findByText(/Failed to fetch/)).toBeInTheDocument();
    expect(exportButton()).toBeEnabled();
  });
});
