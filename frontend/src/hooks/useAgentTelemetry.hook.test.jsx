import { act, renderHook } from '@testing-library/react';
import { beforeEach, describe, expect, test, vi } from 'vitest';
import { FakeWebSocket } from '../test/fakes';
import useAgentTelemetry from './useAgentTelemetry';

const startEvent = (query = 'q') => ({
  type: 'event',
  event: {
    event_id: 'e1', sequence: 1, run_id: 'run-1', parent_run_id: null, agent: 'shortlister',
    component: 'graph.shortlister', event_type: 'pipeline_start', data: { user_query: query },
  },
});

beforeEach(() => {
  vi.useFakeTimers();
});

describe('connection', () => {
  test('opens /ws/visualizer, translating http to ws and https to wss', () => {
    renderHook(() => useAgentTelemetry('http://api.test:8000'));
    renderHook(() => useAgentTelemetry('https://api.test'));

    expect(FakeWebSocket.instances.map((socket) => socket.url)).toEqual([
      'ws://api.test:8000/ws/visualizer',
      'wss://api.test/ws/visualizer',
    ]);
  });

  test('reports connecting, then connected once the socket opens', () => {
    const { result } = renderHook(() => useAgentTelemetry('http://api.test'));
    expect(result.current.state.connection).toBe('connecting');

    act(() => FakeWebSocket.last.open());

    expect(result.current.state.connection).toBe('connected');
  });

  test('closes the socket on unmount without reconnecting afterwards', () => {
    const { unmount } = renderHook(() => useAgentTelemetry('http://api.test'));
    const socket = FakeWebSocket.last;

    unmount();
    socket.serverClose();
    act(() => vi.advanceTimersByTime(10_000));

    expect(socket.closeCount).toBe(1);
    expect(FakeWebSocket.instances).toHaveLength(1);
  });

  test('a socket error closes the socket', () => {
    renderHook(() => useAgentTelemetry('http://api.test'));

    act(() => FakeWebSocket.last.error());

    expect(FakeWebSocket.last.closeCount).toBe(1);
  });

  test('a dropped connection is retried with a growing delay and flagged as reconnecting', () => {
    const { result } = renderHook(() => useAgentTelemetry('http://api.test'));
    act(() => FakeWebSocket.last.open());

    act(() => FakeWebSocket.last.serverClose());
    expect(result.current.state.connection).toBe('reconnecting');
    act(() => vi.advanceTimersByTime(999));
    expect(FakeWebSocket.instances).toHaveLength(1);
    act(() => vi.advanceTimersByTime(1));
    expect(FakeWebSocket.instances).toHaveLength(2);

    // The new socket fails before opening: the next delay doubles.
    act(() => FakeWebSocket.last.serverClose());
    act(() => vi.advanceTimersByTime(1999));
    expect(FakeWebSocket.instances).toHaveLength(2);
    act(() => vi.advanceTimersByTime(1));
    expect(FakeWebSocket.instances).toHaveLength(3);
  });

  test('a successful reconnect resets the backoff', () => {
    const { result } = renderHook(() => useAgentTelemetry('http://api.test'));
    act(() => FakeWebSocket.last.serverClose());
    act(() => vi.advanceTimersByTime(1000));
    act(() => FakeWebSocket.last.open());
    expect(result.current.state.connection).toBe('connected');

    act(() => FakeWebSocket.last.serverClose());
    act(() => vi.advanceTimersByTime(1000));

    expect(FakeWebSocket.instances).toHaveLength(3);
  });

  test('the retry delay is capped at five seconds', () => {
    renderHook(() => useAgentTelemetry('http://api.test'));

    for (let attempt = 0; attempt < 8; attempt += 1) {
      act(() => FakeWebSocket.last.serverClose());
      act(() => vi.advanceTimersByTime(5000));
    }

    expect(FakeWebSocket.instances).toHaveLength(9);
  });

  test('a changed API base reconnects to the new address', () => {
    const { rerender } = renderHook(({ base }) => useAgentTelemetry(base), { initialProps: { base: 'http://a.test' } });
    const first = FakeWebSocket.last;

    rerender({ base: 'http://b.test' });

    expect(first.closeCount).toBe(1);
    expect(FakeWebSocket.last.url).toBe('ws://b.test/ws/visualizer');
  });
});

describe('messages and actions', () => {
  test('server messages update the run state and bad payloads are ignored', () => {
    const { result } = renderHook(() => useAgentTelemetry('http://api.test'));
    act(() => FakeWebSocket.last.open());

    act(() => FakeWebSocket.last.receive('not json{'));
    expect(result.current.state.run).toBeNull();

    act(() => FakeWebSocket.last.receive(startEvent('Find leaders')));

    expect(result.current.state.run).toMatchObject({ id: 'run-1', status: 'running', query: 'Find leaders' });
    expect(result.current.state.events).toHaveLength(1);
  });

  test('beginLocalRun shows a pending run straight away', () => {
    const { result } = renderHook(() => useAgentTelemetry('http://api.test'));

    act(() => result.current.beginLocalRun('Find leaders'));

    expect(result.current.state.run).toMatchObject({ id: 'pending', status: 'running', query: 'Find leaders' });
  });

  test('markStartError flags the run as failed', () => {
    const { result } = renderHook(() => useAgentTelemetry('http://api.test'));
    act(() => result.current.beginLocalRun('q'));

    act(() => result.current.markStartError('HTTP 500'));

    expect(result.current.state.run).toMatchObject({ status: 'error', error: 'HTTP 500' });
  });

  test('reset clears the run but keeps the connection status', () => {
    const { result } = renderHook(() => useAgentTelemetry('http://api.test'));
    act(() => FakeWebSocket.last.open());
    act(() => result.current.beginLocalRun('q'));

    act(() => result.current.reset());

    expect(result.current.state.run).toBeNull();
    expect(result.current.state.connection).toBe('connected');
  });

  test('the action callbacks keep a stable identity across renders', () => {
    const { result } = renderHook(() => useAgentTelemetry('http://api.test'));
    const first = { ...result.current };

    act(() => result.current.beginLocalRun('q'));

    expect(result.current.beginLocalRun).toBe(first.beginLocalRun);
    expect(result.current.markStartError).toBe(first.markStartError);
    expect(result.current.reset).toBe(first.reset);
  });
});
