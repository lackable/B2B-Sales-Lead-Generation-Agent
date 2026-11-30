/**
 * Browser APIs jsdom does not provide (EventSource) or that would open real
 * sockets (WebSocket). Each fake records its instances so a test can drive the
 * "server" side: emit SSE events, deliver socket messages, drop the connection.
 */

import { createInitialTelemetryState, reduceStructuredEvent } from '../hooks/useAgentTelemetry';

export class FakeEventSource {
  static CONNECTING = 0;
  static OPEN = 1;
  static CLOSED = 2;
  static instances = [];

  constructor(url, options = {}) {
    this.url = url;
    this.withCredentials = Boolean(options.withCredentials);
    this.readyState = FakeEventSource.OPEN;
    this.onerror = null;
    this.closeCount = 0;
    this.listeners = {};
    FakeEventSource.instances.push(this);
  }

  addEventListener(type, handler) {
    (this.listeners[type] ||= []).push(handler);
  }

  close() {
    this.closeCount += 1;
    this.readyState = FakeEventSource.CLOSED;
  }

  /** Server sends a named SSE event. */
  emit(type, data = '') {
    for (const handler of this.listeners[type] || []) handler({ data });
  }

  /** Transport failure. `closed` mirrors the browser giving up for good. */
  fail({ closed = false } = {}) {
    if (closed) this.readyState = FakeEventSource.CLOSED;
    this.onerror?.(new Event('error'));
  }

  static get last() {
    return FakeEventSource.instances.at(-1);
  }

  static reset() {
    FakeEventSource.instances = [];
  }
}

export class FakeWebSocket {
  static instances = [];

  constructor(url) {
    this.url = url;
    this.closeCount = 0;
    this.onopen = null;
    this.onmessage = null;
    this.onerror = null;
    this.onclose = null;
    FakeWebSocket.instances.push(this);
  }

  close() {
    this.closeCount += 1;
  }

  open() {
    this.onopen?.();
  }

  /** Deliver a server message (objects are JSON-encoded, strings sent as-is). */
  receive(payload) {
    this.onmessage?.({ data: typeof payload === 'string' ? payload : JSON.stringify(payload) });
  }

  error() {
    this.onerror?.(new Event('error'));
  }

  serverClose() {
    this.onclose?.({ code: 1006 });
  }

  static get last() {
    return FakeWebSocket.instances.at(-1);
  }

  static reset() {
    FakeWebSocket.instances = [];
  }
}

/** A minimal fetch Response stand-in; enough for apiFetch/apiJson callers. */
export function jsonResponse(body, { status = 200, headers = {} } = {}) {
  return {
    ok: status >= 200 && status < 300,
    status,
    headers: { get: (name) => headers[name] ?? headers[name?.toLowerCase()] ?? null },
    json: async () => {
      if (body === undefined) throw new SyntaxError('no body');
      return body;
    },
    blob: async () => new Blob([typeof body === 'string' ? body : JSON.stringify(body ?? '')]),
  };
}

/**
 * Route-table fetch mock. `routes` maps "METHOD /path" (or just "/path" for any
 * method) to a response, a function (init) => response, or an array consumed in order
 * (the last entry repeats). Unknown routes reject so a missing mock is loud.
 */
export function routeFetch(routes) {
  const queues = new WeakMap();
  const calls = [];
  const impl = async (url, init = {}) => {
    const method = (init.method || 'GET').toUpperCase();
    const path = String(url).replace(/^https?:\/\/[^/]+/, '');
    calls.push({ url: String(url), path, method, init });
    const key = [`${method} ${path}`, path].find((candidate) => candidate in routes);
    if (key === undefined) throw new Error(`unmocked fetch: ${method} ${path}`);
    let handler = routes[key];
    if (Array.isArray(handler)) {
      const index = queues.get(handler) ?? 0;
      queues.set(handler, index + 1);
      handler = handler[Math.min(index, handler.length - 1)];
    }
    const result = typeof handler === 'function' ? await handler(init) : handler;
    if (result instanceof Error) throw result;
    return result;
  };
  impl.calls = calls;
  return impl;
}

let eventSequence = 0;

/** A structured telemetry event with a monotonically increasing sequence. */
export function event(eventType, { company = null, branch = null, executionId = null, data = {}, runId = 'run-1', ...rest } = {}) {
  eventSequence += 1;
  return {
    event_id: `ev-${eventSequence}`,
    sequence: eventSequence,
    timestamp: `2026-08-05T00:00:${String(eventSequence % 60).padStart(2, '0')}Z`,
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

export const reduce = (events, state = createInitialTelemetryState()) => events.reduce(reduceStructuredEvent, state);
