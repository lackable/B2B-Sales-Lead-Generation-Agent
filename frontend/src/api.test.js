import { afterEach, describe, expect, test, vi } from 'vitest';

afterEach(() => {
  vi.unstubAllEnvs();
  vi.resetModules();
});

async function loadApi() {
  vi.resetModules();
  return (await import('./api')).default;
}

describe('API base URL', () => {
  test('comes from VITE_API_BASE_URL when it is set', async () => {
    vi.stubEnv('VITE_API_BASE_URL', 'https://api.example.test');

    expect(await loadApi()).toBe('https://api.example.test');
  });

  test('falls back to the local backend when it is unset or blank', async () => {
    vi.stubEnv('VITE_API_BASE_URL', '');

    expect(await loadApi()).toBe('http://localhost:8000');
  });
});
