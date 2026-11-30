import { afterEach, beforeEach, describe, expect, test, vi } from 'vitest';
import API from '../api';
import { setUnauthorizedHandler } from '../lib/http';
import { jsonResponse } from '../test/fakes';
import * as authApi from './authApi';

let fetchMock;

beforeEach(() => {
  fetchMock = vi.fn(async () => jsonResponse({ ok: true }));
  vi.stubGlobal('fetch', fetchMock);
});

afterEach(() => setUnauthorizedHandler(null));

function lastCall() {
  const [url, init] = fetchMock.mock.calls.at(-1);
  return {
    url: url.replace(API, ''),
    method: init.method ?? 'GET',
    body: init.body ? JSON.parse(init.body) : undefined,
  };
}

// [function, args, expected request]
const REQUESTS = [
  ['fetchSetupStatus', [], { url: '/auth/setup-status', method: 'GET' }],
  ['setupAdmin', ['root', 'pw'], { url: '/auth/setup', method: 'POST', body: { username: 'root', password: 'pw' } }],
  ['login', ['sam', 'pw'], { url: '/auth/login', method: 'POST', body: { username: 'sam', password: 'pw' } }],
  ['logout', [], { url: '/auth/logout', method: 'POST' }],
  ['fetchMe', [], { url: '/auth/me', method: 'GET' }],
  [
    'changePassword',
    ['old', 'new'],
    { url: '/auth/password/change', method: 'POST', body: { current_password: 'old', new_password: 'new' } },
  ],
  [
    'resetPassword',
    ['sam', 'CODE', 'new'],
    { url: '/auth/password/reset', method: 'POST', body: { username: 'sam', recovery_code: 'CODE', new_password: 'new' } },
  ],
  ['regenerateRecoveryCode', ['pw'], { url: '/auth/recovery-code/regenerate', method: 'POST', body: { password: 'pw' } }],
  ['listUsers', [], { url: '/admin/users', method: 'GET' }],
  ['createUser', ['jane', 'admin'], { url: '/admin/users', method: 'POST', body: { username: 'jane', role: 'admin' } }],
  ['updateUser', [7, { role: 'user' }], { url: '/admin/users/7', method: 'PATCH', body: { role: 'user' } }],
  ['revokeUserSessions', [7], { url: '/admin/users/7/revoke-sessions', method: 'POST' }],
];

describe('request shapes', () => {
  test.each(REQUESTS)('%s sends the expected request', async (name, args, expected) => {
    await authApi[name](...args);

    expect(lastCall()).toEqual({ body: undefined, ...expected });
  });
});

describe('401 handling', () => {
  // Public bootstrap/recovery calls must not be treated as an expired session.
  const PUBLIC = ['fetchSetupStatus', 'setupAdmin', 'login', 'fetchMe', 'resetPassword'];
  const GUARDED = ['logout', 'listUsers', 'createUser', 'updateUser', 'revokeUserSessions'];
  // A 401 here may just mean a wrong password, so only the rejection is pinned.
  const PASSWORD_CHECKED = ['changePassword', 'regenerateRecoveryCode'];
  const ARGS = Object.fromEntries(REQUESTS.map(([name, args]) => [name, args]));

  test.each(PUBLIC)('%s does not trigger the unauthorized handler', async (name) => {
    const handler = vi.fn();
    setUnauthorizedHandler(handler);
    fetchMock.mockResolvedValue(jsonResponse({ detail: 'no' }, { status: 401 }));

    await expect(authApi[name](...ARGS[name])).rejects.toMatchObject({ status: 401 });

    expect(handler).not.toHaveBeenCalled();
  });

  test.each(GUARDED)('%s reports a 401 to the unauthorized handler', async (name) => {
    const handler = vi.fn();
    setUnauthorizedHandler(handler);
    fetchMock.mockResolvedValue(jsonResponse({ detail: 'no' }, { status: 401 }));

    await expect(authApi[name](...ARGS[name])).rejects.toMatchObject({ status: 401 });

    expect(handler).toHaveBeenCalledTimes(1);
  });

  test.each(PASSWORD_CHECKED)('%s rejects with the 401', async (name) => {
    fetchMock.mockResolvedValue(jsonResponse({ detail: 'no' }, { status: 401 }));

    await expect(authApi[name](...ARGS[name])).rejects.toMatchObject({ status: 401 });
  });
});

test('every exported function is covered by the table above', () => {
  expect(Object.keys(authApi).sort()).toEqual(REQUESTS.map(([name]) => name).sort());
});
