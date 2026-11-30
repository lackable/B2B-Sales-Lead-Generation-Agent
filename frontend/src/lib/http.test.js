import { afterEach, beforeEach, describe, expect, test, vi } from 'vitest';
import API from '../api';
import { jsonResponse } from '../test/fakes';
import { ApiError, apiFetch, apiJson, setUnauthorizedHandler } from './http';

let fetchMock;

beforeEach(() => {
  fetchMock = vi.fn(async () => jsonResponse({ ok: true }));
  vi.stubGlobal('fetch', fetchMock);
});

afterEach(() => {
  setUnauthorizedHandler(null);
});

describe('apiFetch', () => {
  test('prefixes the API base and always sends the session cookie', async () => {
    await apiFetch('/health');

    expect(fetchMock).toHaveBeenCalledWith(`${API}/health`, { credentials: 'include', headers: {} });
  });

  test('serializes json bodies and sets the content type', async () => {
    await apiFetch('/things', { method: 'POST', json: { a: 1 }, headers: { 'X-Test': 'yes' } });

    const [, init] = fetchMock.mock.calls[0];
    expect(init.method).toBe('POST');
    expect(init.body).toBe('{"a":1}');
    expect(init.headers).toEqual({ 'X-Test': 'yes', 'Content-Type': 'application/json' });
    expect(init.credentials).toBe('include');
  });

  test('a falsy json value such as 0 is still sent', async () => {
    await apiFetch('/things', { method: 'POST', json: 0 });

    expect(fetchMock.mock.calls[0][1].body).toBe('0');
  });

  test('passes other fetch options through and does not leak its own', async () => {
    const signal = new AbortController().signal;

    await apiFetch('/things', { signal, skipAuthRedirect: true });

    const [, init] = fetchMock.mock.calls[0];
    expect(init.signal).toBe(signal);
    expect(init).not.toHaveProperty('skipAuthRedirect');
    expect(init).not.toHaveProperty('json');
  });

  test('returns the raw response, including error statuses', async () => {
    const response = jsonResponse({ detail: 'nope' }, { status: 409 });
    fetchMock.mockResolvedValue(response);

    await expect(apiFetch('/things')).resolves.toBe(response);
  });

  test('a 401 is reported to the registered unauthorized handler', async () => {
    const handler = vi.fn();
    setUnauthorizedHandler(handler);
    fetchMock.mockResolvedValue(jsonResponse({}, { status: 401 }));

    await apiFetch('/things');

    expect(handler).toHaveBeenCalledTimes(1);
  });

  test('skipAuthRedirect keeps public calls from triggering the handler', async () => {
    const handler = vi.fn();
    setUnauthorizedHandler(handler);
    fetchMock.mockResolvedValue(jsonResponse({}, { status: 401 }));

    await apiFetch('/auth/login', { skipAuthRedirect: true });

    expect(handler).not.toHaveBeenCalled();
  });

  test('other error statuses do not look like an expired session', async () => {
    const handler = vi.fn();
    setUnauthorizedHandler(handler);
    for (const status of [403, 404, 409, 500]) {
      fetchMock.mockResolvedValue(jsonResponse({}, { status }));
      await apiFetch('/things');
    }

    expect(handler).not.toHaveBeenCalled();
  });

  test('a 401 without a registered handler is harmless', async () => {
    fetchMock.mockResolvedValue(jsonResponse({}, { status: 401 }));

    await expect(apiFetch('/things')).resolves.toMatchObject({ status: 401 });
  });

  test('network failures propagate to the caller', async () => {
    fetchMock.mockRejectedValue(new TypeError('Failed to fetch'));

    await expect(apiFetch('/things')).rejects.toThrow('Failed to fetch');
  });
});

describe('apiJson', () => {
  test('returns the parsed body on success', async () => {
    fetchMock.mockResolvedValue(jsonResponse({ users: [1, 2] }));

    await expect(apiJson('/admin/users')).resolves.toEqual({ users: [1, 2] });
  });

  test('throws an ApiError with the status and the backend detail message', async () => {
    fetchMock.mockResolvedValue(jsonResponse({ detail: 'Wrong password' }, { status: 403 }));

    const error = await apiJson('/auth/login').catch((e) => e);

    expect(error).toBeInstanceOf(ApiError);
    expect(error).toBeInstanceOf(Error);
    expect(error.name).toBe('ApiError');
    expect(error.message).toBe('Wrong password');
    expect(error.status).toBe(403);
  });

  test('falls back to the HTTP status when the body has no detail or is not JSON', async () => {
    fetchMock.mockResolvedValueOnce(jsonResponse({}, { status: 500 }));
    await expect(apiJson('/a')).rejects.toMatchObject({ message: 'HTTP 500', status: 500 });

    fetchMock.mockResolvedValueOnce(jsonResponse(undefined, { status: 502 }));
    await expect(apiJson('/b')).rejects.toMatchObject({ message: 'HTTP 502', status: 502 });
  });

  test('a successful response without a body resolves to an empty object', async () => {
    fetchMock.mockResolvedValue(jsonResponse(undefined, { status: 200 }));

    await expect(apiJson('/empty')).resolves.toEqual({});
  });

  test('forwards options to apiFetch', async () => {
    await apiJson('/things', { method: 'PATCH', json: { x: 1 } });

    const [url, init] = fetchMock.mock.calls[0];
    expect(url).toBe(`${API}/things`);
    expect(init.method).toBe('PATCH');
    expect(init.body).toBe('{"x":1}');
  });
});
