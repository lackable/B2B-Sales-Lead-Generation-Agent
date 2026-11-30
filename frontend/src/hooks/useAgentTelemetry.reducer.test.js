import { describe, expect, test } from 'vitest';
import {
  createInitialTelemetryState,
  reduceStructuredEvent,
  telemetryReducer,
} from './useAgentTelemetry.js';

let sequence = 0;

function event(eventType, { company = null, branch = null, executionId = null, data = {}, runId = 'run-1', ...rest } = {}) {
  sequence += 1;
  return {
    event_id: `ev-${sequence}`,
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

const reduce = (events, state = createInitialTelemetryState()) => events.reduce(reduceStructuredEvent, state);

const lane = (company, executionId = `${company}-root`) => ({
  company, branch: 'company_research', executionId,
  data: { company, branch: 'company_research', execution_id: executionId },
});

describe('run lifecycle', () => {
  test('pipeline_start opens a running run with the user query', () => {
    const state = reduce([event('pipeline_start', { data: { user_query: 'Find leaders' } })]);

    expect(state.run).toMatchObject({ id: 'run-1', status: 'running', query: 'Find leaders', error: null });
  });

  test('an event arriving before pipeline_start still opens a run', () => {
    const state = reduce([event('progress', { company: 'Acme', data: { message: 'hi' } })]);

    expect(state.run.status).toBe('running');
    expect(state.companies.Acme.lastMessage).toBe('hi');
  });

  test('a pipeline_start with a new run id starts over and drops the previous run', () => {
    let state = reduce([
      event('pipeline_start', { runId: 'run-1' }),
      event('subagent_start', { ...lane('Old'), runId: 'run-1' }),
    ]);

    state = reduce([event('pipeline_start', { runId: 'run-2', data: { user_query: 'new' } })], state);

    expect(state.run).toMatchObject({ id: 'run-2', query: 'new' });
    expect(state.companies).toEqual({});
    expect(state.events).toHaveLength(1);
  });

  test('pipeline_error marks the run as failed and records the message', () => {
    const state = reduce([
      event('pipeline_start'),
      event('pipeline_error', { data: { error: 'Boom' } }),
    ]);

    expect(state.run).toMatchObject({ status: 'error', error: 'Boom' });
    expect(state.run.endedAt).toBeTruthy();
  });

  test('pipeline_end completes the run and keeps the end metrics', () => {
    const state = reduce([
      event('pipeline_start'),
      event('pipeline_end', { data: { company_count: 3 } }),
    ]);

    expect(state.run.status).toBe('done');
    expect(state.run.metrics.company_count).toBe(3);
    expect(state.run.metrics.telemetry_integrity.isValid).toBe(true);
  });
});

describe('top-level phases', () => {
  test('node_enter and node_exit drive a phase and use the reported duration', () => {
    const state = reduce([
      event('pipeline_start'),
      event('node_enter', { data: { node_name: 'cleaner' } }),
      event('node_exit', { data: { node_name: 'cleaner', duration_ms: 1234, output_summary: '12 kept' } }),
    ]);

    const phase = state.phases.find((p) => p.id === 'cleaner');
    expect(phase).toMatchObject({ status: 'done', durationMs: 1234, summary: '12 kept' });
    expect(state.phases.find((p) => p.id === 'screener_fetch').status).toBe('pending');
  });

  test('without a reported duration it is derived from the timestamps', () => {
    const state = reduce([
      event('pipeline_start'),
      event('node_enter', { data: { node_name: 'cleaner' }, timestamp: '2026-08-05T00:00:00Z' }),
      event('node_exit', { data: { node_name: 'cleaner' }, timestamp: '2026-08-05T00:00:07Z' }),
    ]);

    expect(state.phases.find((p) => p.id === 'cleaner').durationMs).toBe(7000);
  });

  test('a node of another component is not mistaken for a pipeline phase', () => {
    const state = reduce([
      event('pipeline_start'),
      event('node_enter', { component: 'graph.linkedin_finder', data: { node_name: 'cleaner' } }),
    ]);

    expect(state.phases.every((p) => p.status === 'pending')).toBe(true);
  });
});

describe('company lanes', () => {
  test('subagent_start creates a running lane with its root execution', () => {
    const state = reduce([event('pipeline_start'), event('subagent_start', lane('Acme'))]);

    expect(state.companies.Acme).toMatchObject({
      status: 'running', rootExecutionId: 'Acme-root', currentBranch: 'company_research', eventCount: 1,
    });
    expect(state.companies.Acme.lastMessage).toBe('Started company_research');
  });

  test('the company can come from the event data alone', () => {
    const state = reduce([
      event('pipeline_start'),
      event('progress', { data: { company_name: 'Acme', message: 'working' } }),
    ]);

    expect(state.companies.Acme.lastMessage).toBe('working');
  });

  test('a child sub-agent ending does not finish the company, the root ending does', () => {
    let state = reduce([
      event('pipeline_start'),
      event('subagent_start', lane('Acme')),
      event('subagent_start', { company: 'Acme', branch: 'linkedin_contact_finder', executionId: 'child', data: { branch: 'linkedin_contact_finder' } }),
      event('subagent_end', { company: 'Acme', branch: 'linkedin_contact_finder', executionId: 'child', data: { status: 'completed' } }),
    ]);
    expect(state.companies.Acme.status).toBe('running');
    expect(state.companies.Acme.currentExecutionId).toBe('Acme-root');

    state = reduce([event('subagent_end', { ...lane('Acme'), data: { status: 'completed' } })], state);
    expect(state.companies.Acme).toMatchObject({ status: 'done', rootTerminalReceived: true, currentNode: null });
  });

  test('a failed root marks the lane as errored with the message', () => {
    const state = reduce([
      event('pipeline_start'),
      event('subagent_start', lane('Acme')),
      event('subagent_end', { ...lane('Acme'), data: { status: 'failed', error: 'Scrape blocked' } }),
    ]);

    expect(state.companies.Acme).toMatchObject({ status: 'error', error: 'Scrape blocked' });
  });

  test('subagent_error records the failure on the execution without ending the lane', () => {
    const state = reduce([
      event('pipeline_start'),
      event('subagent_start', lane('Acme')),
      event('subagent_error', { ...lane('Acme'), data: { error: 'timeout' } }),
    ]);

    expect(state.companies.Acme.error).toBe('timeout');
    expect(state.companies.Acme.executions['Acme-root']).toMatchObject({ status: 'error', error: 'timeout' });
    expect(state.companies.Acme.status).toBe('running');
  });

  test('node enter and exit track the current node and keep only the latest fifty', () => {
    let state = reduce([event('pipeline_start'), event('subagent_start', lane('Acme'))]);
    state = reduce([event('node_enter', { ...lane('Acme'), data: { node_name: 'research_loop' } })], state);
    expect(state.companies.Acme.currentNode).toBe('research_loop');

    state = reduce([event('node_exit', { ...lane('Acme'), data: { node_name: 'research_loop', duration_ms: 50 } })], state);
    expect(state.companies.Acme.currentNode).toBeNull();
    expect(state.companies.Acme.nodes[0]).toMatchObject({ status: 'done', durationMs: 50 });

    const many = Array.from({ length: 60 }, (_, i) => event('node_enter', { ...lane('Acme'), data: { node_name: `n${i}` } }));
    state = reduce(many, state);
    expect(state.companies.Acme.nodes).toHaveLength(50);
    expect(state.companies.Acme.nodes.at(-1).name).toBe('n59');
  });

  test('node_enter falls back to the langgraph metadata name', () => {
    const state = reduce([
      event('pipeline_start'),
      event('node_enter', { ...lane('Acme'), data: { metadata: { langgraph_node: 'from_meta' } } }),
    ]);

    expect(state.companies.Acme.currentNode).toBe('from_meta');
  });

  test('a node_exit for a node that never started changes nothing but the message', () => {
    const state = reduce([event('pipeline_start'), event('node_exit', { ...lane('Acme'), data: { node_name: 'ghost' } })]);

    expect(state.companies.Acme.nodes).toEqual([]);
    expect(state.companies.Acme.lastMessage).toBe('Completed ghost');
  });
});

describe('tools and LLM calls', () => {
  test('tool_start and tool_end are paired by callback_run_id', () => {
    let state = reduce([
      event('pipeline_start'),
      event('tool_start', { ...lane('Acme'), data: { tool_name: 'serp', callback_run_id: 'cb-1' } }),
      event('tool_start', { ...lane('Acme'), data: { tool_name: 'scrape', callback_run_id: 'cb-2' } }),
    ]);
    expect(state.companies.Acme.activeTools).toEqual({ 'cb-1': 'serp', 'cb-2': 'scrape' });
    expect(state.companies.Acme.toolCount).toBe(2);

    state = reduce([event('tool_end', { ...lane('Acme'), data: { callback_run_id: 'cb-1' } })], state);

    expect(state.companies.Acme.activeTools).toEqual({ 'cb-2': 'scrape' });
    expect(state.companies.Acme.lastMessage).toBe('Tool completed');
  });

  test('a tool_start without an id still registers and an unpaired tool_end is harmless', () => {
    let state = reduce([event('pipeline_start'), event('tool_start', { ...lane('Acme'), data: { tool_name: 'serp' } })]);
    expect(Object.values(state.companies.Acme.activeTools)).toEqual(['serp']);

    state = reduce([event('tool_end', { ...lane('Acme'), data: {} })], state);
    expect(Object.values(state.companies.Acme.activeTools)).toEqual(['serp']);
  });

  test('tool_error records the failure and releases the tool', () => {
    const state = reduce([
      event('pipeline_start'),
      event('tool_start', { ...lane('Acme'), data: { tool_name: 'serp', callback_run_id: 'cb-1' } }),
      event('tool_error', { ...lane('Acme'), data: { callback_run_id: 'cb-1', error: 'quota' } }),
    ]);

    expect(state.companies.Acme.activeTools).toEqual({});
    expect(state.companies.Acme.error).toBe('quota');
    expect(state.companies.Acme.lastMessage).toBe('quota');
  });

  test('llm_start counts reasoning calls', () => {
    const state = reduce([
      event('pipeline_start'),
      event('llm_start', lane('Acme')),
      event('llm_start', lane('Acme')),
    ]);

    expect(state.companies.Acme.llmCount).toBe(2);
    expect(state.companies.Acme.lastMessage).toBe('Reasoning with LLM');
  });

  test('any *_error event stores its message on the lane', () => {
    const state = reduce([event('pipeline_start'), event('llm_error', { ...lane('Acme'), data: { error: 'rate limited' } })]);

    expect(state.companies.Acme.error).toBe('rate limited');
  });
});

describe('contacts', () => {
  const contact = (extra = {}) => event('contact_found', {
    ...lane('Acme'),
    data: { person_name: 'Ada Lovelace', role: 'CTO', linkedin_url: 'https://li.test/ada', ...extra },
  });

  test('contact_found adds a contact once, even when repeated', () => {
    const state = reduce([event('pipeline_start'), contact(), contact()]);

    expect(state.companies.Acme.contacts).toEqual([
      { key: 'https://li.test/ada', name: 'Ada Lovelace', role: 'CTO', url: 'https://li.test/ada' },
    ]);
    expect(state.companies.Acme.lastMessage).toBe('Found Ada Lovelace');
  });

  test('a contact without a profile URL is keyed by name and role', () => {
    const state = reduce([event('pipeline_start'), contact({ linkedin_url: '', person_name: 'Grace', role: 'VP' }), contact({ linkedin_url: '', person_name: 'Grace', role: 'VP' })]);

    expect(state.companies.Acme.contacts).toHaveLength(1);
    expect(state.companies.Acme.contacts[0].key).toBe('Grace:VP');
  });

  test('a snapshot for a lane without a known root execution adopts it', () => {
    const state = reduce([
      event('pipeline_start'),
      event('company_contacts_snapshot', {
        company: 'Acme', branch: 'company_research', executionId: 'adopted',
        data: { contacts: [{ name: 'Ada', position: 'CTO' }] },
      }),
    ]);

    expect(state.companies.Acme.rootExecutionId).toBe('adopted');
    expect(state.companies.Acme.contacts).toMatchObject([{ name: 'Ada', role: 'CTO' }]);
    expect(state.companies.Acme.snapshotCount).toBe(1);
  });

  test('a snapshot keeps the profile URL of a contact found earlier and tolerates unnamed entries', () => {
    const state = reduce([
      event('pipeline_start'),
      event('subagent_start', lane('Acme')),
      contact(),
      event('company_contacts_snapshot', {
        ...lane('Acme'),
        data: { contact_count: 2, contacts: [{ name: 'ada lovelace', role: 'cto' }, {}] },
      }),
    ]);

    const contacts = state.companies.Acme.contacts;
    expect(contacts[0].url).toBe('https://li.test/ada');
    expect(contacts[1].name).toBe('Unknown contact');
    expect(state.companies.Acme.snapshotCount).toBe(2);
  });

  test('a snapshot from a non-root execution is ignored', () => {
    const state = reduce([
      event('pipeline_start'),
      event('subagent_start', lane('Acme')),
      event('company_contacts_snapshot', { company: 'Acme', branch: 'x', executionId: 'other', data: { contacts: [{ name: 'Ada' }] } }),
    ]);

    expect(state.companies.Acme.contacts).toEqual([]);
    expect(state.companies.Acme.snapshotReceivedAt).toBeNull();
  });
});

describe('event log', () => {
  test('keeps only the latest 400 events and 80 per company', () => {
    const state = reduce([
      event('pipeline_start'),
      ...Array.from({ length: 450 }, () => event('progress', { company: 'Acme', data: { message: 'tick' } })),
    ]);

    expect(state.events).toHaveLength(400);
    expect(state.companies.Acme.events).toHaveLength(80);
    expect(state.companies.Acme.eventCount).toBe(450);
  });

  test('events carry normalised fields for the inspector', () => {
    const state = reduce([
      event('pipeline_start'),
      event('progress', { ...lane('Acme'), level: 'WARNING', data: { message: 'm' } }),
    ]);

    expect(state.events.at(-1)).toMatchObject({
      eventType: 'progress', level: 'WARNING', company: 'Acme', branch: 'company_research',
      executionId: 'Acme-root', data: { message: 'm' },
    });
  });

  test('an event with no company and no phase meaning is only logged', () => {
    const state = reduce([event('pipeline_start'), event('progress', { data: { message: 'global' } })]);

    expect(state.companies).toEqual({});
    expect(state.events).toHaveLength(2);
  });
});

describe('telemetryReducer', () => {
  const base = () => createInitialTelemetryState();

  test('connection updates only the connection status', () => {
    expect(telemetryReducer(base(), { type: 'connection', status: 'connected' }).connection).toBe('connected');
  });

  test('local_start opens a pending run with the typed query and keeps the connection', () => {
    const state = telemetryReducer({ ...base(), connection: 'connected' }, {
      type: 'local_start', query: 'Find leaders', timestamp: '2026-08-05T00:00:00Z',
    });

    expect(state.run).toMatchObject({ id: 'pending', status: 'running', query: 'Find leaders', startedAt: '2026-08-05T00:00:00Z' });
    expect(state.connection).toBe('connected');
  });

  test('start_error marks the run as failed, even when no run exists', () => {
    const withRun = telemetryReducer(
      telemetryReducer(base(), { type: 'local_start', query: 'q' }),
      { type: 'start_error', error: 'HTTP 500' },
    );
    expect(withRun.run).toMatchObject({ status: 'error', error: 'HTTP 500', query: 'q' });

    const noRun = telemetryReducer(base(), { type: 'start_error', error: 'x' });
    expect(noRun.run).toMatchObject({ status: 'error', error: 'x' });
  });

  test('control messages start and finish runs', () => {
    let state = telemetryReducer(telemetryReducer(base(), { type: 'local_start', query: 'q' }), {
      type: 'message', message: { type: 'control', control: 'run_started', run_id: 'r-9', timestamp: '2026-08-05T00:00:00Z' },
    });
    expect(state.run).toMatchObject({ id: 'r-9', status: 'running', query: 'q' });

    state = telemetryReducer(state, { type: 'message', message: { type: 'control', control: 'run_completed', timestamp: 't1' } });
    expect(state.run).toMatchObject({ status: 'done', endedAt: 't1' });

    state = telemetryReducer(state, { type: 'message', message: { type: 'control', control: 'run_failed', timestamp: 't2', error: 'bad' } });
    expect(state.run).toMatchObject({ status: 'error', error: 'bad' });
  });

  test('a completion control message without any run is ignored', () => {
    const state = telemetryReducer(base(), { type: 'message', message: { type: 'control', control: 'run_completed' } });

    expect(state.run).toBeNull();
  });

  test('event messages are reduced and unknown messages are ignored', () => {
    const afterEvent = telemetryReducer(base(), {
      type: 'message', message: { type: 'event', event: event('pipeline_start', { data: { user_query: 'q' } }) },
    });
    expect(afterEvent.run.query).toBe('q');

    const unchanged = telemetryReducer(afterEvent, { type: 'message', message: { type: 'heartbeat' } });
    expect(unchanged).toBe(afterEvent);
  });

  test('reset clears the run but keeps the connection', () => {
    let state = telemetryReducer({ ...base(), connection: 'connected' }, { type: 'local_start', query: 'q' });

    state = telemetryReducer(state, { type: 'reset' });

    expect(state.run).toBeNull();
    expect(state.connection).toBe('connected');
  });

  test('unknown actions return the same state', () => {
    const state = base();

    expect(telemetryReducer(state, { type: 'nope' })).toBe(state);
  });
});
