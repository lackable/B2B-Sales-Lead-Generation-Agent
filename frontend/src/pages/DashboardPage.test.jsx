import { act, render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import { afterEach, beforeEach, describe, expect, test, vi } from 'vitest';
import API from '../api';
import { FakeEventSource, FakeWebSocket, jsonResponse, routeFetch } from '../test/fakes';
import DashboardPage from './DashboardPage';

vi.mock('../auth/AuthContext', () => ({
  useAuth: () => ({ user: { username: 'sam', role: 'user' }, signOut: vi.fn() }),
}));

const COMPANY = {
  company_name: 'Acme Corp',
  ticker: 'ACME',
  industry: 'Tools',
  revenue: '2500000000',
  website: 'https://acme.test',
  linkedin_url: 'https://www.linkedin.com/company/acme',
  linkedin_confirmed: 'Verified',
};

const RESET_BLOCKED = 'A run is in progress. Wait for it to finish before resetting.';

let routes;
let fetchMock;

function useRoutes(overrides = {}) {
  // Like the backend: a pipeline reports "idle" until its run has been started.
  let shortlisterStarted = false;
  let linkedinStarted = false;
  routes = {
    'POST /shortlister/run': () => {
      shortlisterStarted = true;
      return jsonResponse({ status: 'started' });
    },
    'GET /shortlister/status': () => jsonResponse({ status: shortlisterStarted ? 'running' : 'idle' }),
    'POST /linkedin/run': () => {
      linkedinStarted = true;
      return jsonResponse({ status: 'started' });
    },
    'GET /linkedin/status': () => jsonResponse({ status: linkedinStarted ? 'running' : 'idle' }),
    'GET /linkedin/files': jsonResponse({ files: [] }),
    'GET /linkedin/decision-makers': jsonResponse({ decision_makers: [] }),
    'POST /reset': jsonResponse({ status: 'reset' }),
    ...overrides,
  };
  fetchMock = routeFetch(routes);
  vi.stubGlobal('fetch', fetchMock);
}

function renderDashboard() {
  return render(
    <MemoryRouter>
      <DashboardPage />
    </MemoryRouter>,
  );
}

function userWithTimers() {
  return userEvent.setup({ advanceTimers: vi.advanceTimersByTime });
}

async function startShortlister(user, query = 'Find tool makers') {
  await user.type(screen.getByLabelText('Company profile query'), query);
  await user.click(screen.getByRole('button', { name: 'Run Shortlister' }));
}

function calls(method, path) {
  return fetchMock.calls.filter((call) => call.method === method && call.path === path);
}

beforeEach(() => {
  vi.useFakeTimers({ shouldAdvanceTime: true });
  useRoutes();
});

afterEach(() => {
  vi.useRealTimers();
});

describe('initial view', () => {
  test('shows only the shortlister phase and the live-visualizer connection', () => {
    renderDashboard();

    expect(screen.getByRole('heading', { name: 'Shortlister Agent' })).toBeInTheDocument();
    expect(screen.queryByRole('heading', { name: 'LinkedIn Finder Agent' })).not.toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Run Shortlister' })).toBeDisabled();
    expect(FakeWebSocket.last.url).toBe(`${API.replace(/^http/, 'ws')}/ws/visualizer`);
  });
});

describe('shortlister run', () => {
  test('starting a run posts the query, opens the log stream and locks the form', async () => {
    const user = userWithTimers();
    renderDashboard();

    await startShortlister(user, 'Find tool makers');

    await waitFor(() => expect(FakeEventSource.last?.url).toBe(`${API}/shortlister/stream`));
    expect(JSON.parse(calls('POST', '/shortlister/run')[0].init.body)).toEqual({ query: 'Find tool makers' });
    expect(screen.getByLabelText('Company profile query')).toBeDisabled();
    expect(screen.getByText('Shortlister Execution Log')).toBeInTheDocument();
    expect(screen.getAllByText('Running').length).toBeGreaterThan(0);
  });

  test('polling a finished run shows the results, the download banner and the LinkedIn phase', async () => {
    routes['GET /shortlister/status'] = jsonResponse({ status: 'done', companies: [COMPANY] });
    const user = userWithTimers();
    renderDashboard();
    await startShortlister(user);

    await act(() => vi.advanceTimersByTimeAsync(2100));

    expect(await screen.findByText(/Parallel Pipeline Execution Complete/)).toBeInTheDocument();
    const preview = screen.getByText(/Shortlist:/).closest('.panel');
    expect(within(preview).getByText('Acme Corp')).toBeInTheDocument();
    expect(within(preview).getByText('2.50B')).toBeInTheDocument();
    expect(screen.getByRole('heading', { name: 'LinkedIn Finder Agent' })).toBeInTheDocument();
  });

  test('the download buttons open the consolidated report', async () => {
    routes['GET /shortlister/status'] = jsonResponse({ status: 'done', companies: [COMPANY] });
    const open = vi.spyOn(window, 'open').mockReturnValue(null);
    const user = userWithTimers();
    renderDashboard();
    await startShortlister(user);
    await act(() => vi.advanceTimersByTimeAsync(2100));

    await user.click(await screen.findByRole('button', { name: /Download Consolidated Excel Report/ }));
    await user.click(screen.getByRole('button', { name: /Download Consolidated Excel \(\.xlsx\)/ }));

    expect(open).toHaveBeenCalledTimes(2);
    expect(open).toHaveBeenCalledWith(`${API}/shortlister/download`, '_blank');
  });

  test('a failed run is reported with the backend error and flagged to the visualizer', async () => {
    routes['GET /shortlister/status'] = jsonResponse({ status: 'error', error: 'Pipeline exploded' });
    const user = userWithTimers();
    renderDashboard();
    await startShortlister(user);

    await act(() => vi.advanceTimersByTimeAsync(2100));

    expect(await screen.findByRole('alert')).toHaveTextContent('Pipeline exploded');
  });

  test('a rejected start request shows the server message and leaves the form usable', async () => {
    routes['POST /shortlister/run'] = jsonResponse({ detail: 'Already running' }, { status: 409 });
    const user = userWithTimers();
    renderDashboard();

    await startShortlister(user);

    expect(await screen.findByRole('alert')).toHaveTextContent('Already running');
    expect(FakeEventSource.instances).toHaveLength(0);
    expect(screen.getByLabelText('Company profile query')).toBeEnabled();
  });

  test('a start failure without a JSON body falls back to the HTTP status', async () => {
    routes['POST /shortlister/run'] = jsonResponse(undefined, { status: 500 });
    const user = userWithTimers();
    renderDashboard();

    await startShortlister(user);

    expect(await screen.findByRole('alert')).toHaveTextContent('HTTP 500');
  });

  test('a network failure on start is reported', async () => {
    routes['POST /shortlister/run'] = new Error('Failed to fetch');
    const user = userWithTimers();
    renderDashboard();

    await startShortlister(user);

    expect(await screen.findByRole('alert')).toHaveTextContent('Failed to fetch');
  });

  test('keeps polling through a network hiccup and through non-OK answers', async () => {
    routes['GET /shortlister/status'] = [
      new Error('offline'),
      jsonResponse({}, { status: 500 }),
      jsonResponse({ status: 'done', companies: [COMPANY] }),
    ];
    const user = userWithTimers();
    renderDashboard();
    await startShortlister(user);

    await act(() => vi.advanceTimersByTimeAsync(6100));

    expect(await screen.findByText(/Parallel Pipeline Execution Complete/)).toBeInTheDocument();
    expect(calls('GET', '/shortlister/status').length).toBeGreaterThanOrEqual(3);
  });

  test('a stream failure keeps the log and its Error label on screen while the run continues', async () => {
    const user = userWithTimers();
    renderDashboard();
    await startShortlister(user, 'first');
    await waitFor(() => expect(FakeEventSource.instances).toHaveLength(1));
    act(() => FakeEventSource.last.emit('log', 'Processing: Acme Corp'));

    act(() => FakeEventSource.last.fail());

    const console = screen.getByText('Shortlister Execution Log').closest('.log-stream-wrapper');
    expect(within(console).getByText('Processing: Acme Corp')).toBeInTheDocument();
    expect(within(console).getByText('Error')).toBeInTheDocument();
    expect(FakeEventSource.instances).toHaveLength(1);
  });

  test('the next run after a stream failure opens a fresh stream with a fresh console', async () => {
    const user = userWithTimers();
    renderDashboard();
    await startShortlister(user, 'first');
    await waitFor(() => expect(FakeEventSource.instances).toHaveLength(1));
    act(() => FakeEventSource.last.emit('log', 'Processing: Acme Corp'));
    act(() => FakeEventSource.last.fail());

    // The run itself finished while the stream was down; start another one.
    routes['GET /shortlister/status'] = jsonResponse({ status: 'done', companies: [COMPANY] });
    await act(() => vi.advanceTimersByTimeAsync(2100));
    await screen.findByText(/Parallel Pipeline Execution Complete/);
    await user.clear(screen.getByLabelText('Company profile query'));
    await user.type(screen.getByLabelText('Company profile query'), 'second');
    await user.click(screen.getByRole('button', { name: 'Run Shortlister' }));

    await waitFor(() => expect(FakeEventSource.instances).toHaveLength(2));
    const console = screen.getByText('Shortlister Execution Log').closest('.log-stream-wrapper');
    expect(within(console).queryByText('Processing: Acme Corp')).not.toBeInTheDocument();
    expect(within(console).queryByText('Error')).not.toBeInTheDocument();
  });

  test('a finished stream hides the log console', async () => {
    const user = userWithTimers();
    renderDashboard();
    await startShortlister(user);
    await waitFor(() => expect(FakeEventSource.instances).toHaveLength(1));

    act(() => FakeEventSource.last.emit('done', 'done'));

    expect(screen.queryByText('Shortlister Execution Log')).not.toBeInTheDocument();
  });
});

describe('linkedin finder run', () => {
  async function reachLinkedinPhase(user) {
    routes['GET /shortlister/status'] = jsonResponse({ status: 'done', companies: [COMPANY] });
    renderDashboard();
    await startShortlister(user);
    await act(() => vi.advanceTimersByTimeAsync(2100));
    await screen.findByRole('heading', { name: 'LinkedIn Finder Agent' });
  }

  test('posts the selected companies with the concurrency limit and opens its log', async () => {
    const user = userWithTimers();
    await reachLinkedinPhase(user);

    await user.click(screen.getByRole('button', { name: 'Run LinkedIn Finder' }));

    await waitFor(() => expect(calls('POST', '/linkedin/run')).toHaveLength(1));
    expect(JSON.parse(calls('POST', '/linkedin/run')[0].init.body)).toEqual({
      companies: [{ company_name: 'Acme Corp', linkedin_url: COMPANY.linkedin_url, website: COMPANY.website }],
      concurrency: 10,
    });
    await waitFor(() => expect(FakeEventSource.instances.some((es) => es.url === `${API}/linkedin/stream`)).toBe(true));
    expect(screen.getByText('LinkedIn Finder Execution Log')).toBeInTheDocument();
  });

  test('shows the active company and progress while running, then the saved-location notice', async () => {
    const user = userWithTimers();
    await reachLinkedinPhase(user);
    routes['GET /linkedin/status'] = [
      jsonResponse({ status: 'running', current_company: 'Acme Corp', completed_count: 1, total_count: 3 }),
      jsonResponse({ status: 'done', completed_count: 3, total_count: 3 }),
    ];
    await user.click(screen.getByRole('button', { name: 'Run LinkedIn Finder' }));

    await act(() => vi.advanceTimersByTimeAsync(2100));
    expect(await screen.findByText(/1\/3 completed/)).toBeInTheDocument();
    expect(screen.getByText('Acme Corp', { selector: 'strong' })).toBeInTheDocument();

    await act(() => vi.advanceTimersByTimeAsync(2100));
    const notice = await screen.findByText(/LinkedIn Finder completed/);
    expect(notice).toHaveTextContent('var/runs/linkedin/');
    expect(notice.textContent).not.toContain('Linkedin Finder Agent/output');
    expect(screen.queryByText(/completed\)/)).not.toBeInTheDocument();
  });

  test('a LinkedIn stream failure keeps the log on screen and the next run opens a new stream', async () => {
    const user = userWithTimers();
    await reachLinkedinPhase(user);
    await user.click(screen.getByRole('button', { name: 'Run LinkedIn Finder' }));
    const linkedinStreams = () => FakeEventSource.instances.filter((es) => es.url === `${API}/linkedin/stream`);
    await waitFor(() => expect(linkedinStreams()).toHaveLength(1));
    act(() => linkedinStreams()[0].emit('log', 'Searching Acme Corp'));

    act(() => linkedinStreams()[0].fail());

    const console = screen.getByText('LinkedIn Finder Execution Log').closest('.log-stream-wrapper');
    expect(within(console).getByText('Searching Acme Corp')).toBeInTheDocument();
    expect(within(console).getByText('Error')).toBeInTheDocument();

    routes['GET /linkedin/status'] = jsonResponse({ status: 'done' });
    await act(() => vi.advanceTimersByTimeAsync(2100));
    await screen.findByText(/LinkedIn Finder completed/);
    await user.click(screen.getByRole('button', { name: 'Run LinkedIn Finder' }));

    await waitFor(() => expect(linkedinStreams()).toHaveLength(2));
  });

  test('a failed LinkedIn run surfaces the backend error', async () => {
    const user = userWithTimers();
    await reachLinkedinPhase(user);
    routes['GET /linkedin/status'] = jsonResponse({ status: 'error', error: 'Hunter quota exhausted' });
    await user.click(screen.getByRole('button', { name: 'Run LinkedIn Finder' }));

    await act(() => vi.advanceTimersByTimeAsync(2100));

    expect(await screen.findByText('Hunter quota exhausted')).toBeInTheDocument();
  });

  test('a rejected LinkedIn start is shown as an error', async () => {
    const user = userWithTimers();
    await reachLinkedinPhase(user);
    routes['POST /linkedin/run'] = jsonResponse({ detail: 'No companies selected' }, { status: 400 });

    await user.click(screen.getByRole('button', { name: 'Run LinkedIn Finder' }));

    expect(await screen.findByText('No companies selected')).toBeInTheDocument();
  });

  test('a LinkedIn start without a JSON body falls back to the HTTP status', async () => {
    const user = userWithTimers();
    await reachLinkedinPhase(user);
    routes['POST /linkedin/run'] = jsonResponse(undefined, { status: 502 });

    await user.click(screen.getByRole('button', { name: 'Run LinkedIn Finder' }));

    expect(await screen.findByText('HTTP 502')).toBeInTheDocument();
  });

  test('keeps polling the LinkedIn status through a network error', async () => {
    const user = userWithTimers();
    await reachLinkedinPhase(user);
    routes['GET /linkedin/status'] = [new Error('offline'), jsonResponse({}, { status: 500 }), jsonResponse({ status: 'done' })];
    await user.click(screen.getByRole('button', { name: 'Run LinkedIn Finder' }));

    await act(() => vi.advanceTimersByTimeAsync(6100));

    expect(await screen.findByText(/LinkedIn Finder completed/)).toBeInTheDocument();
  });
});

describe('reset', () => {
  async function finishShortlister(user) {
    routes['GET /shortlister/status'] = jsonResponse({ status: 'done', companies: [COMPANY] });
    await startShortlister(user);
    await act(() => vi.advanceTimersByTimeAsync(2100));
    await screen.findByText(/Parallel Pipeline Execution Complete/);
  }

  test('a successful reset clears results, errors and returns the form to idle', async () => {
    const user = userWithTimers();
    renderDashboard();
    await finishShortlister(user);

    await user.click(screen.getByRole('button', { name: 'Reset All' }));

    await waitFor(() => expect(screen.queryByText(/Parallel Pipeline Execution Complete/)).not.toBeInTheDocument());
    expect(calls('POST', '/reset')).toHaveLength(1);
    expect(screen.queryByRole('heading', { name: 'LinkedIn Finder Agent' })).not.toBeInTheDocument();
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
  });

  test('while a run is active the 409 message is shown and nothing local is cleared', async () => {
    routes['POST /reset'] = jsonResponse({ detail: RESET_BLOCKED }, { status: 409 });
    const user = userWithTimers();
    renderDashboard();
    await startShortlister(user);
    await waitFor(() => expect(FakeEventSource.instances).toHaveLength(1));

    await user.click(screen.getByRole('button', { name: 'Reset All' }));

    expect(await screen.findByRole('alert')).toHaveTextContent(RESET_BLOCKED);
    expect(screen.getByLabelText('Company profile query')).toBeDisabled();
    expect(screen.getByLabelText('Company profile query')).toHaveValue('Find tool makers');
    expect(screen.getByText('Shortlister Execution Log')).toBeInTheDocument();
  });

  test('a blocked reset keeps finished results on screen', async () => {
    const user = userWithTimers();
    renderDashboard();
    await finishShortlister(user);
    routes['POST /reset'] = jsonResponse({ detail: RESET_BLOCKED }, { status: 409 });

    await user.click(screen.getByRole('button', { name: 'Reset All' }));

    expect(await screen.findByText(RESET_BLOCKED)).toBeInTheDocument();
    expect(screen.getByText(/Parallel Pipeline Execution Complete/)).toBeInTheDocument();
    expect(screen.getByRole('heading', { name: 'LinkedIn Finder Agent' })).toBeInTheDocument();
  });

  test('a 409 without a body still explains why nothing was reset', async () => {
    routes['POST /reset'] = jsonResponse(undefined, { status: 409 });
    const user = userWithTimers();
    renderDashboard();

    await user.click(screen.getByRole('button', { name: 'Reset All' }));

    expect(await screen.findByRole('alert')).toHaveTextContent(RESET_BLOCKED);
  });

  test('the blocked-reset message goes away after the next successful reset', async () => {
    routes['POST /reset'] = [jsonResponse({ detail: RESET_BLOCKED }, { status: 409 }), jsonResponse({})];
    const user = userWithTimers();
    renderDashboard();
    await user.click(screen.getByRole('button', { name: 'Reset All' }));
    await screen.findByText(RESET_BLOCKED);

    await user.click(screen.getByRole('button', { name: 'Reset All' }));

    await waitFor(() => expect(screen.queryByText(RESET_BLOCKED)).not.toBeInTheDocument());
  });

  test('the blocked-reset message goes away once nothing is running any more', async () => {
    routes['POST /reset'] = jsonResponse({ detail: RESET_BLOCKED }, { status: 409 });
    routes['GET /shortlister/status'] = jsonResponse({ status: 'done', companies: [COMPANY] });
    const user = userWithTimers();
    renderDashboard();
    await startShortlister(user);
    await user.click(screen.getByRole('button', { name: 'Reset All' }));
    await screen.findByText(RESET_BLOCKED);

    await act(() => vi.advanceTimersByTimeAsync(2100));

    await waitFor(() => expect(screen.queryByText(RESET_BLOCKED)).not.toBeInTheDocument());
  });

  test('an unreachable backend still resets the screen as before', async () => {
    routes['POST /reset'] = new Error('offline');
    const user = userWithTimers();
    renderDashboard();
    await finishShortlister(user);

    await user.click(screen.getByRole('button', { name: 'Reset All' }));

    await waitFor(() => expect(screen.queryByText(/Parallel Pipeline Execution Complete/)).not.toBeInTheDocument());
  });
});

describe('tabs', () => {
  test('the visualizer tab shows the idle placeholder and the pipeline tab brings the form back', async () => {
    const user = userWithTimers();
    renderDashboard();

    await user.click(screen.getByRole('button', { name: /Live Visualizer/ }));
    expect(screen.getByText('Waiting for a Shortlister run')).toBeInTheDocument();
    expect(screen.queryByLabelText('Company profile query')).not.toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: 'Pipeline' }));
    expect(screen.getByLabelText('Company profile query')).toBeInTheDocument();
  });

  test('a run started from the form is visible in the visualizer and marks the tab live', async () => {
    const user = userWithTimers();
    renderDashboard();
    await startShortlister(user, 'Find tool makers');

    const tab = screen.getByRole('button', { name: /Live Visualizer/ });
    await waitFor(() => expect(tab.querySelector('.view-tab-live')).not.toBeNull());
    await user.click(tab);

    expect(screen.getByText('Find tool makers')).toBeInTheDocument();
    expect(screen.getByText('Agent execution in progress')).toBeInTheDocument();
  });
});
