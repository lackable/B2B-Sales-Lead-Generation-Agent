import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, test, vi } from 'vitest';
import API from '../api';
import { jsonResponse, routeFetch } from '../test/fakes';
import LinkedInPanel from './LinkedInPanel';

const COMPANIES = [
  { company_name: 'Acme Corp', ticker: 'ACME', linkedin_url: 'https://www.linkedin.com/company/acme', website: 'https://acme.test' },
  { company_name: 'Beta Ltd', ticker: '', linkedin_url: '', website: '' },
];

function report(filename) {
  return { filename, download_url: `/linkedin/download/${filename}` };
}

function mockReports(...filenames) {
  const fetchMock = routeFetch({
    'GET /linkedin/files': jsonResponse({ files: filenames.map(report) }),
  });
  vi.stubGlobal('fetch', fetchMock);
  return fetchMock;
}

function renderPanel(props = {}) {
  const onRun = vi.fn();
  const view = render(
    <LinkedInPanel companies={COMPANIES} onRun={onRun} disabled={false} status="idle" {...props} />,
  );
  return { onRun, ...view };
}

describe('company selection and run', () => {
  test('selects every company by default and sends the selection to onRun', async () => {
    mockReports();
    const user = userEvent.setup();
    const { onRun } = renderPanel();

    expect(screen.getByText(/of 2 companies selected/)).toHaveTextContent('2 of 2 companies selected');

    await user.click(screen.getByRole('button', { name: 'Run LinkedIn Finder' }));

    expect(onRun).toHaveBeenCalledWith(
      [
        { company_name: 'Acme Corp', linkedin_url: 'https://www.linkedin.com/company/acme', website: 'https://acme.test' },
        { company_name: 'Beta Ltd', linkedin_url: '', website: '' },
      ],
      10,
    );
  });

  test('unticking a company removes it from the run payload', async () => {
    mockReports();
    const user = userEvent.setup();
    const { onRun } = renderPanel();

    await user.click(document.getElementById('linkedin-select-0'));
    await user.click(screen.getByRole('button', { name: 'Run LinkedIn Finder' }));

    expect(onRun).toHaveBeenCalledWith([{ company_name: 'Beta Ltd', linkedin_url: '', website: '' }], 10);
  });

  test('select-all toggles everything off and disables the run button', async () => {
    mockReports();
    const user = userEvent.setup();
    renderPanel();

    await user.click(document.getElementById('linkedin-select-all'));
    expect(screen.getByText(/of 2 companies selected/)).toHaveTextContent('0 of 2 companies selected');
    expect(screen.getByRole('button', { name: 'Run LinkedIn Finder' })).toBeDisabled();

    await user.click(document.getElementById('linkedin-select-all'));
    expect(screen.getByText(/of 2 companies selected/)).toHaveTextContent('2 of 2 companies selected');
    expect(screen.getByRole('button', { name: 'Run LinkedIn Finder' })).toBeEnabled();
  });

  test('concurrency limit is clamped to at least 1 and forwarded', async () => {
    mockReports();
    const user = userEvent.setup();
    const { onRun } = renderPanel();

    const input = screen.getByLabelText(/Concurrency Limit/);
    fireEvent.change(input, { target: { value: '4' } });
    await user.click(screen.getByRole('button', { name: 'Run LinkedIn Finder' }));
    expect(onRun.mock.calls.at(-1)[1]).toBe(4);

    fireEvent.change(input, { target: { value: '0' } });
    expect(input).toHaveValue(1);
  });

  test('a changed company list resets the selection to all', async () => {
    mockReports();
    const user = userEvent.setup();
    const { rerender, onRun } = renderPanel();
    await user.click(document.getElementById('linkedin-select-all'));

    rerender(<LinkedInPanel companies={[COMPANIES[1]]} onRun={onRun} disabled={false} status="idle" />);

    expect(screen.getByText(/of 1 company selected/)).toHaveTextContent('1 of 1 company selected');
  });

  test('renders links, placeholders and the disabled state while running', () => {
    mockReports();
    renderPanel({ status: 'running', disabled: true });

    expect(screen.getByRole('link', { name: /linkedin.com\/company\/acme/ })).toHaveAttribute(
      'href', 'https://www.linkedin.com/company/acme',
    );
    expect(screen.getByRole('link', { name: 'https://acme.test' })).toBeInTheDocument();
    expect(screen.getAllByText('Not available')).toHaveLength(2);
    expect(screen.getByRole('button', { name: 'Running Parallel...' })).toBeDisabled();
    expect(screen.getAllByText('Processing...')).toHaveLength(2);
    expect(screen.getByText('Running')).toBeInTheDocument();
  });
});

describe('report downloads', () => {
  test('shows the number of reports and opens the download URL', async () => {
    mockReports('contacts_Acme_Corp_default_session.xlsx');
    const open = vi.spyOn(window, 'open').mockReturnValue(null);
    const user = userEvent.setup();
    renderPanel();

    const button = await screen.findByRole('button', { name: /Download Excel/ });
    expect(screen.getByText('(1 Excel report available)')).toBeInTheDocument();

    await user.click(button);
    expect(open).toHaveBeenCalledWith(`${API}/linkedin/download/contacts_Acme_Corp_default_session.xlsx`, '_blank');
  });

  test('keeps working when the report listing fails', async () => {
    const fetchMock = routeFetch({ 'GET /linkedin/files': jsonResponse({}, { status: 500 }) });
    vi.stubGlobal('fetch', fetchMock);
    renderPanel();

    await waitFor(() => expect(fetchMock.calls).toHaveLength(1));
    expect(screen.queryByRole('button', { name: /Download Excel/ })).not.toBeInTheDocument();
  });

  test('keeps working when the report request throws', async () => {
    const fetchMock = routeFetch({ 'GET /linkedin/files': new Error('offline') });
    vi.stubGlobal('fetch', fetchMock);
    renderPanel();

    await waitFor(() => expect(fetchMock.calls).toHaveLength(1));
    expect(screen.queryByRole('button', { name: /Download Excel/ })).not.toBeInTheDocument();
  });

  test('polls the report list every 3 seconds', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const fetchMock = mockReports();
    renderPanel();

    await vi.advanceTimersByTimeAsync(3100);
    expect(fetchMock.calls.length).toBeGreaterThanOrEqual(2);
  });

  // Backend filename shapes: contacts_<safe>_<session>.xlsx (CLI),
  // contacts_<session>-<safe>.xlsx (in-process subgraph), legacy ..._default_session.xlsx.
  describe('matches a company to its own report only', () => {
    function rowFor(name) {
      return screen.getByText(name).closest('tr');
    }

    test('CLI, subgraph and legacy filename shapes each match their company', async () => {
      mockReports(
        'contacts_Tata_Motors_default_session.xlsx',
        'contacts_session-20260101-120000-Veridian.xlsx',
        'contacts_Acme_session-20260101-120000.xlsx',
      );
      renderPanel({
        companies: [
          { company_name: 'Tata Motors' },
          { company_name: 'Veridian' },
          { company_name: 'Acme' },
          { company_name: 'Unrelated' },
        ],
      });

      const tata = await within(rowFor('Tata Motors')).findByRole('button', { name: /Download Excel/ });
      expect(tata).toHaveAttribute('title', 'Download contacts_Tata_Motors_default_session.xlsx');
      expect(within(rowFor('Veridian')).getByRole('button', { name: /Download Excel/ })).toHaveAttribute(
        'title', 'Download contacts_session-20260101-120000-Veridian.xlsx',
      );
      expect(within(rowFor('Acme')).getByRole('button', { name: /Download Excel/ })).toHaveAttribute(
        'title', 'Download contacts_Acme_session-20260101-120000.xlsx',
      );
      expect(within(rowFor('Unrelated')).queryByRole('button', { name: /Download Excel/ })).not.toBeInTheDocument();
    });

    test('in-process subgraph names strip spaces and punctuation and cut at 15 characters', async () => {
      mockReports(
        'contacts_Tata_Motors_session-1-TataMotors.xlsx',
        'contacts_session-1-Verylongcompany.xlsx',
      );
      renderPanel({
        companies: [{ company_name: 'Tata Motors' }, { company_name: 'Verylongcompanyname Inc' }],
      });

      expect(await within(rowFor('Tata Motors')).findByRole('button', { name: /Download Excel/ })).toBeInTheDocument();
      expect(within(rowFor('Verylongcompanyname Inc')).getByRole('button', { name: /Download Excel/ })).toBeInTheDocument();
    });

    test('a company whose name starts another name only gets its own report', async () => {
      mockReports(
        'contacts_Tata_Motors_session-1-TataMotors.xlsx',
        'contacts_session-1-Tata.xlsx',
        'contacts_Tata_Motors_default_session.xlsx',
        'contacts_Tata_default_session.xlsx',
      );
      renderPanel({ companies: [{ company_name: 'Tata' }, { company_name: 'Tata Motors' }] });

      const tata = await within(rowFor('Tata')).findByRole('button', { name: /Download Excel/ });
      expect(tata).toHaveAttribute('title', 'Download contacts_session-1-Tata.xlsx');
      expect(within(rowFor('Tata Motors')).getByRole('button', { name: /Download Excel/ })).toHaveAttribute(
        'title', 'Download contacts_Tata_Motors_session-1-TataMotors.xlsx',
      );
    });

    test('Tata shows no download when only Tata Motors has a report', async () => {
      mockReports('contacts_Tata_Motors_session-1-TataMotors.xlsx', 'contacts_Tata_Motors_default_session.xlsx');
      renderPanel({ companies: [{ company_name: 'Tata' }, { company_name: 'Tata Motors' }] });

      expect(await within(rowFor('Tata Motors')).findByRole('button', { name: /Download Excel/ })).toBeInTheDocument();
      expect(within(rowFor('Tata')).queryByRole('button', { name: /Download Excel/ })).not.toBeInTheDocument();
    });

    test('subgraph files of companies sharing their first 15 letters stay apart', async () => {
      mockReports(
        'contacts_Larsen_and_Toubro_Infotech_session-1-LarsenandToubro.xlsx',
        'contacts_Larsen_and_Toubro_session-1-LarsenandToubro.xlsx',
      );
      renderPanel({
        companies: [{ company_name: 'Larsen and Toubro' }, { company_name: 'Larsen and Toubro Infotech' }],
      });

      const lt = await within(rowFor('Larsen and Toubro')).findByRole('button', { name: /Download Excel/ });
      expect(lt).toHaveAttribute('title', 'Download contacts_Larsen_and_Toubro_session-1-LarsenandToubro.xlsx');
      expect(within(rowFor('Larsen and Toubro Infotech')).getByRole('button', { name: /Download Excel/ })).toHaveAttribute(
        'title', 'Download contacts_Larsen_and_Toubro_Infotech_session-1-LarsenandToubro.xlsx',
      );
    });

    test('short names such as ACT or CON do not match other companies files', async () => {
      mockReports(
        'contacts_Contact_Systems_default_session.xlsx',
        'contacts_REACT_default_session.xlsx',
        'contacts_session-1-Economics.xlsx',
        'contacts_ACTION_default_session.xlsx',
        'contacts_Acton_session-9-CONSOL.xlsx',
      );
      renderPanel({
        companies: [{ company_name: 'ACT', ticker: 'ACT' }, { company_name: 'CON', ticker: 'CON' }],
      });

      await screen.findByText('(5 Excel reports available)');
      expect(screen.queryByRole('button', { name: /Download Excel/ })).not.toBeInTheDocument();
    });

    test('a short name still matches its own report', async () => {
      mockReports('contacts_Contact_Systems_default_session.xlsx', 'contacts_ACT_default_session.xlsx');
      renderPanel({ companies: [{ company_name: 'ACT' }] });

      const button = await screen.findByRole('button', { name: /Download Excel/ });
      expect(button).toHaveAttribute('title', 'Download contacts_ACT_default_session.xlsx');
    });

    test('a ticker is not a filename shape: it never selects a report', async () => {
      mockReports('contacts_Zeta_default_session.xlsx');
      renderPanel({ companies: [{ company_name: 'Other Co', ticker: 'ZETA' }] });

      await screen.findByText('(1 Excel report available)');
      expect(screen.queryByRole('button', { name: /Download Excel/ })).not.toBeInTheDocument();
    });

    test('names made only of punctuation fall back to the Company placeholder', async () => {
      mockReports('contacts_Company_default_session.xlsx');
      renderPanel({ companies: [{ company_name: '***' }] });

      expect(await screen.findByRole('button', { name: /Download Excel/ })).toBeInTheDocument();
    });
  });
});
