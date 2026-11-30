import '@testing-library/jest-dom/vitest';
import { cleanup } from '@testing-library/react';
import { afterEach, beforeEach, vi } from 'vitest';
import { FakeEventSource, FakeWebSocket } from './fakes';

beforeEach(() => {
  FakeEventSource.reset();
  FakeWebSocket.reset();
  vi.stubGlobal('EventSource', FakeEventSource);
  vi.stubGlobal('WebSocket', FakeWebSocket);
  // Anything a test did not mock fails loudly instead of hitting the network.
  vi.stubGlobal('fetch', vi.fn(async (url) => {
    throw new Error(`unmocked fetch: ${url}`);
  }));
  Element.prototype.scrollIntoView = vi.fn();
});

afterEach(() => {
  cleanup();
  vi.useRealTimers();
  vi.unstubAllGlobals();
});
