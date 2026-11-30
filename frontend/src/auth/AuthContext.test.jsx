import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, test, vi } from 'vitest';
import { apiFetch } from '../lib/http';
import { jsonResponse, routeFetch } from '../test/fakes';
import { AuthProvider, useAuth } from './AuthContext';

const SAM = { id: 1, username: 'sam', role: 'user' };

function Probe() {
  const auth = useAuth();
  const outcome = (promise) => promise.then(
    () => { document.title = 'ok'; },
    (error) => { document.title = `failed: ${error.message}`; },
  );
  return (
    <div>
      <span data-testid="state">
        {auth.loading ? 'loading' : auth.user ? `user:${auth.user.username}` : 'anonymous'}
        {auth.needsSetup ? ' needs-setup' : ''}
        {auth.expired ? ' expired' : ''}
      </span>
      <button onClick={() => outcome(auth.signIn('sam', 'pw'))}>sign in</button>
      <button onClick={() => auth.signOut()}>sign out</button>
      <button onClick={() => outcome(auth.completeSetup('root', 'pw'))}>setup</button>
      <button onClick={() => apiFetch('/protected')}>call protected</button>
    </div>
  );
}

function renderProvider(routes) {
  const fetchMock = routeFetch({
    'GET /auth/setup-status': jsonResponse({ needs_setup: false }),
    'GET /auth/me': jsonResponse(SAM),
    ...routes,
  });
  vi.stubGlobal('fetch', fetchMock);
  render(<AuthProvider><Probe /></AuthProvider>);
  return fetchMock;
}

const state = () => screen.getByTestId('state').textContent;

describe('session bootstrap', () => {
  test('starts loading, then exposes the signed-in user', async () => {
    renderProvider({});
    expect(state()).toBe('loading');

    await waitFor(() => expect(state()).toBe('user:sam'));
  });

  test('a fresh install reports that setup is needed and never asks who is signed in', async () => {
    const fetchMock = renderProvider({ 'GET /auth/setup-status': jsonResponse({ needs_setup: true }) });

    await waitFor(() => expect(state()).toBe('anonymous needs-setup'));
    expect(fetchMock.calls.map((call) => call.path)).toEqual(['/auth/setup-status']);
  });

  test('no valid session leaves the visitor anonymous', async () => {
    renderProvider({ 'GET /auth/me': jsonResponse({ detail: 'Not authenticated' }, { status: 401 }) });

    await waitFor(() => expect(state()).toBe('anonymous'));
  });
});

describe('actions', () => {
  test('signIn stores the authenticated user', async () => {
    const user = userEvent.setup();
    renderProvider({
      'GET /auth/me': jsonResponse({}, { status: 401 }),
      'POST /auth/login': jsonResponse(SAM),
    });
    await waitFor(() => expect(state()).toBe('anonymous'));

    await user.click(screen.getByText('sign in'));

    await waitFor(() => expect(state()).toBe('user:sam'));
  });

  test('a rejected signIn surfaces the error and stays anonymous', async () => {
    const user = userEvent.setup();
    renderProvider({
      'GET /auth/me': jsonResponse({}, { status: 401 }),
      'POST /auth/login': jsonResponse({ detail: 'Invalid username or password' }, { status: 401 }),
    });
    await waitFor(() => expect(state()).toBe('anonymous'));

    await user.click(screen.getByText('sign in'));

    await waitFor(() => expect(document.title).toBe('failed: Invalid username or password'));
    expect(state()).toBe('anonymous');
  });

  test('signOut clears the user', async () => {
    const user = userEvent.setup();
    const fetchMock = renderProvider({ 'POST /auth/logout': jsonResponse({}) });
    await waitFor(() => expect(state()).toBe('user:sam'));

    await user.click(screen.getByText('sign out'));

    await waitFor(() => expect(state()).toBe('anonymous'));
    expect(fetchMock.calls.at(-1)).toMatchObject({ method: 'POST', path: '/auth/logout' });
  });

  test('signOut still clears the user when the server call fails', async () => {
    const user = userEvent.setup();
    renderProvider({ 'POST /auth/logout': new Error('offline') });
    await waitFor(() => expect(state()).toBe('user:sam'));

    await user.click(screen.getByText('sign out'));

    await waitFor(() => expect(state()).toBe('anonymous'));
  });

  test('completeSetup signs in the first administrator', async () => {
    const user = userEvent.setup();
    renderProvider({
      'GET /auth/setup-status': jsonResponse({ needs_setup: true }),
      'POST /auth/setup': jsonResponse({ user: { id: 1, username: 'root', role: 'admin' }, recovery_code: 'AAAA' }),
    });
    await waitFor(() => expect(state()).toBe('anonymous needs-setup'));

    await user.click(screen.getByText('setup'));

    await waitFor(() => expect(state()).toBe('user:root'));
  });
});

test('a 401 from any guarded call drops the session and flags it as expired', async () => {
  const user = userEvent.setup();
  renderProvider({ 'GET /protected': jsonResponse({}, { status: 401 }) });
  await waitFor(() => expect(state()).toBe('user:sam'));

  await user.click(screen.getByText('call protected'));

  await waitFor(() => expect(state()).toBe('anonymous expired'));
});

test('useAuth outside a provider explains the mistake', () => {
  vi.spyOn(console, 'error').mockImplementation(() => {});

  expect(() => render(<Probe />)).toThrow('useAuth must be used inside an AuthProvider');
});
