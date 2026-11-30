import { act, render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, describe, expect, test, vi } from 'vitest';
import { createInitialTelemetryState, reduceStructuredEvent } from '../hooks/useAgentTelemetry';
import AgentRunVisualizer, { AgentRunVisualizerDemo } from './AgentRunVisualizer';

let sequence = 0;

function event(eventType, { company = null, branch = null, executionId = null, data = {}, runId = 'run-1', ...rest } = {}) {
  sequence += 1;
  return {
    event_id: `e-${sequence}`,
    sequence,
    timestamp: `2026-08-05T00:00:${String(sequence % 60).padStart(2, '0')}Z`,
    run_id: runId,
    parent_run_id: null,
    agent: 'shortlister',
    component: 'graph.shortlister',
    event_type: eventType,
    company,
    branch,
    execution_id: executionId,
    data,
    ...rest,
  };
}

function reduce(events) {
  return events.reduce(reduceStructuredEvent, createInitialTelemetryState());
}

const rootEvents = (company, executionId) => [
  event('subagent_start', { company, branch: 'company_research', executionId, data: { company, branch: 'company_research', execution_id: executionId } }),
];

describe('without a run', () => {
  test('shows the waiting placeholder, the connection and an event count of zero', () => {
    render(<AgentRunVisualizer telemetry={{ ...createInitialTelemetryState(), connection: 'connected' }} />);

    expect(screen.getByText('Waiting for a Shortlister run')).toBeInTheDocument();
    expect(screen.getByText('connected')).toHaveClass('live-connection', 'connected');
    expect(screen.getByRole('button', { name: '0 events' })).toBeInTheDocument();
  });

  test('copes with no telemetry at all', () => {
    render(<AgentRunVisualizer />);

    expect(screen.getByText('Waiting for a Shortlister run')).toBeInTheDocument();
    expect(screen.getByText('connecting')).toBeInTheDocument();
  });
});

describe('live run', () => {
  test('shows the run header, query and one row per pipeline phase', () => {
    const state = reduce([
      event('pipeline_start', { data: { user_query: 'Find robotics leaders' } }),
      event('node_enter', { data: { node_name: 'query_formulator' } }),
      event('node_exit', { data: { node_name: 'query_formulator', duration_ms: 2500 } }),
      event('node_enter', { data: { node_name: 'screener_fetch' } }),
    ]);
    render(<AgentRunVisualizer telemetry={state} />);

    expect(screen.getByText('RUN run-1')).toBeInTheDocument();
    expect(screen.getByText('Agent execution in progress')).toBeInTheDocument();
    expect(screen.getByText('Find robotics leaders')).toBeInTheDocument();

    const phases = document.querySelectorAll('.live-phase');
    expect(phases).toHaveLength(6);
    expect(phases[0]).toHaveClass('done');
    expect(within(phases[0]).getByText('2.5s')).toBeInTheDocument();
    expect(phases[1]).toHaveClass('running');
    expect(phases[2]).toHaveClass('pending');
    expect(within(phases[2]).getByText('waiting')).toBeInTheDocument();
  });

  test('headline follows the run status', () => {
    const done = reduce([event('pipeline_start'), event('pipeline_end')]);
    const failed = reduce([event('pipeline_start'), event('pipeline_error', { data: { error: 'Graph crashed' } })]);

    const { rerender } = render(<AgentRunVisualizer telemetry={done} />);
    expect(screen.getByText('Run complete')).toBeInTheDocument();

    rerender(<AgentRunVisualizer telemetry={failed} />);
    expect(screen.getByText('Run stopped with an error')).toBeInTheDocument();
    expect(screen.getByText('Graph crashed')).toHaveClass('live-run-error');
  });

  test('company lanes show node progress, counters, tools and the latest message', () => {
    const state = reduce([
      event('pipeline_start', { data: { user_query: 'q' } }),
      ...rootEvents('Acme', 'acme-root'),
      event('node_enter', { company: 'Acme', branch: 'company_research', executionId: 'acme-root', data: { node_name: 'research_loop' } }),
      event('llm_start', { company: 'Acme', branch: 'company_research', executionId: 'acme-root' }),
      event('tool_start', { company: 'Acme', branch: 'company_research', executionId: 'acme-root', data: { tool_name: 'serp_search', callback_run_id: 'cb-1' } }),
      event('company_contacts_snapshot', {
        company: 'Acme', branch: 'company_research', executionId: 'acme-root',
        data: { contact_count: 2, contacts: [{ name: 'Ada', role: 'CTO' }, { name: 'Grace', role: 'VP' }] },
      }),
    ]);
    render(<AgentRunVisualizer telemetry={state} />);

    expect(screen.getByText('1 company sub-agents tracked')).toBeInTheDocument();
    expect(screen.getByText('1 active')).toBeInTheDocument();
    const lane = screen.getByRole('heading', { name: 'Acme' }).closest('article');
    expect(lane).toHaveClass('running');
    expect(within(lane).getByText('company research')).toBeInTheDocument();
    expect(within(lane).getByText('research_loop', { selector: 'strong' })).toBeInTheDocument();
    expect(lane.querySelector('.live-metrics').textContent).toBe('2 contacts1 tools1 LLM calls');
    expect(lane.querySelector('.live-tool-row')).toHaveTextContent('serp_search');
    expect(within(lane).getByText('Synchronized 2 contacts')).toBeInTheDocument();
  });

  test('running lanes come first and a lane error is displayed', () => {
    const state = reduce([
      event('pipeline_start'),
      ...rootEvents('Alpha', 'a-root'),
      event('subagent_end', { company: 'Alpha', branch: 'company_research', executionId: 'a-root', data: { status: 'error', error: 'Scrape blocked' } }),
      ...rootEvents('Beta', 'b-root'),
    ]);
    render(<AgentRunVisualizer telemetry={state} />);

    expect(screen.getAllByRole('heading', { level: 3 }).map((h) => h.textContent)).toEqual(['Beta', 'Alpha']);
    expect(screen.getByText('Scrape blocked')).toHaveClass('live-error');
  });

  test('a finished lane with no node history shows the placeholders', () => {
    const state = reduce([
      event('pipeline_start'),
      ...rootEvents('Alpha', 'a-root'),
      event('subagent_end', { company: 'Alpha', branch: 'company_research', executionId: 'a-root', data: { status: 'completed' } }),
    ]);
    render(<AgentRunVisualizer telemetry={state} />);

    expect(screen.getByText('Complete')).toBeInTheDocument();
    expect(screen.getByText(/Awaiting correlated node events/)).toBeInTheDocument();
  });

  test('invites the user to wait while no company lane exists yet', () => {
    render(<AgentRunVisualizer telemetry={reduce([event('pipeline_start')])} />);

    expect(screen.getByText('Company lanes will appear during phase 5')).toBeInTheDocument();
  });

  test('flags telemetry synchronisation gaps found at the end of the run', () => {
    const state = reduce([
      event('pipeline_start'),
      ...rootEvents('Alpha', 'a-root'),
      event('pipeline_end'),
    ]);
    render(<AgentRunVisualizer telemetry={state} />);

    const warning = screen.getByRole('alert');
    expect(warning).toHaveTextContent('Pipeline completed with telemetry synchronization gaps');
    expect(warning).toHaveTextContent('Missing company_research terminal event: Alpha');
    expect(warning).toHaveTextContent('Missing company contact snapshot: Alpha');
  });

  test('no warning when integrity is valid', () => {
    render(<AgentRunVisualizer telemetry={reduce([event('pipeline_start'), event('pipeline_end')])} />);

    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
  });
});

describe('event inspector', () => {
  const state = () => reduce([
    event('pipeline_start', { data: { user_query: 'q' } }),
    ...rootEvents('Acme', 'acme-root'),
    event('progress', { company: 'Acme', branch: 'company_research', executionId: 'acme-root', data: { message: 'Halfway there' } }),
  ]);

  test('the events button opens the drawer listing events, newest first', async () => {
    const user = userEvent.setup();
    render(<AgentRunVisualizer telemetry={state()} />);

    await user.click(screen.getByRole('button', { name: '3 events' }));

    const drawer = screen.getByLabelText('Structured event inspector');
    const items = within(drawer).getAllByRole('button').filter((b) => b.querySelector('em'));
    expect(items.map((b) => b.querySelector('span').textContent)).toEqual(['progress', 'subagent_start', 'pipeline_start']);
    expect(within(drawer).getByText('Select an event to inspect its redacted payload.')).toBeInTheDocument();
  });

  test('selecting an event shows its payload and the close button hides the drawer', async () => {
    const user = userEvent.setup();
    render(<AgentRunVisualizer telemetry={state()} />);
    await user.click(screen.getByRole('button', { name: '3 events' }));

    await user.click(screen.getByRole('button', { name: /progress/ }));

    expect(screen.getByText(/"message": "Halfway there"/)).toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: 'Close event inspector' }));
    expect(screen.queryByLabelText('Structured event inspector')).not.toBeInTheDocument();
  });

  test('Inspect latest event on a lane opens the drawer with that event selected', async () => {
    const user = userEvent.setup();
    render(<AgentRunVisualizer telemetry={state()} />);

    await user.click(screen.getByRole('button', { name: 'Inspect latest event' }));

    expect(screen.getByLabelText('Structured event inspector')).toBeInTheDocument();
    expect(screen.getByText(/"eventType": "progress"/)).toBeInTheDocument();
  });

  test('a lane without events cannot be inspected', () => {
    const base = reduce([event('pipeline_start'), ...rootEvents('Acme', 'acme-root')]);
    const lane = { ...base.companies.Acme, events: [] };
    render(<AgentRunVisualizer telemetry={{ ...base, companies: { Acme: lane } }} />);

    expect(screen.getByRole('button', { name: 'Inspect latest event' })).toBeDisabled();
  });
});

describe('AgentRunVisualizerDemo (scripted walkthrough)', () => {
  let pending;
  let clock;

  function frame(ms) {
    let remaining = ms;
    while (remaining > 0) {
      const step = Math.min(64, remaining);
      clock += step;
      remaining -= step;
      act(() => pending(clock));
    }
  }

  beforeEach(() => {
    clock = 0;
    pending = null;
    vi.spyOn(performance, 'now').mockReturnValue(0);
    vi.stubGlobal('requestAnimationFrame', (callback) => {
      pending = callback;
      return 1;
    });
    vi.stubGlobal('cancelAnimationFrame', vi.fn());
  });

  test('plays through every phase, finishes with a summary and can replay', async () => {
    render(<AgentRunVisualizerDemo />);

    expect(screen.getByText('You asked')).toBeInTheDocument();
    expect(screen.getByText('0:00', { exact: false })).toBeInTheDocument();

    // Scene lengths in the script: 3.2s, 5.2s, 6.2s, 3.6s, 5.2s, 27s, 4.6s. Visit the middle of each.
    const midpoints = [
      [3200 + 5200 / 2, 'PHASE 1 · LLM'],
      [3200 + 5200 + 6200 / 2, 'PHASE 2 · TRADINGVIEW'],
      [3200 + 5200 + 6200 + 3600 / 2, 'PHASE 3 · YFINANCE + FINANCEDATABASE'],
      [3200 + 5200 + 6200 + 3600 + 5200 / 2, 'PHASE 4 · CLEANING'],
      [3200 + 5200 + 6200 + 3600 + 5200 + 27000 / 2, 'PHASE 5 · PARALLEL DEEP RESEARCH'],
      [3200 + 5200 + 6200 + 3600 + 5200 + 27000 + 4600 / 2, 'PHASE 6 · EXPORT'],
    ];
    let elapsed = 0;
    for (const [at, eyebrow] of midpoints) {
      frame(at - elapsed);
      elapsed = at;
      expect(screen.getByText(eyebrow)).toBeInTheDocument();
    }

    frame(10_000);
    expect(screen.getByText('Run complete')).toBeInTheDocument();
    expect(document.querySelector('.clock')).toHaveTextContent('4:16 / 4:16 run');

    await userEvent.click(screen.getByRole('button', { name: /Watch the run again/ }));
    expect(screen.getByText('You asked')).toBeInTheDocument();
  });

  test('stops its animation loop on unmount', () => {
    const { unmount } = render(<AgentRunVisualizerDemo />);

    unmount();

    expect(cancelAnimationFrame).toHaveBeenCalled();
  });
});
