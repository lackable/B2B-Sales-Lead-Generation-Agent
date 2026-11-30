import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, describe, expect, test, vi } from 'vitest';
import App from './App';
import { jsonResponse, routeFetch } from './test/fakes';

const SAM = { id: 2, username: 'sam', role: 'user', must_change_password: false };
const ROOT = { id: 1, username: 'root', role: 'admin', must_change_password: false };

function mockBackend({ needsSetup = false, me = SAM, extra = {} } = {}) {
  const fetchMock = routeFetch({
    'GET /auth/setup-status': jsonResponse({ needs_setup: needsSetup }),
    'GET /auth/me': me ? jsonResponse(me) : jsonResponse({ detail: 'Not authenticated' }, { status: 401 }),
    'GET /admin/users': jsonResponse({ users: [] }),
    ...extra,
  });
  vi.stubGlobal('fetch', fetchMock);
  return fetchMock;
}

function openAt(path) {
  window.history.pushState({}, '', path);
  return render(<App />);
}

beforeEach(() => {
  window.history.pushState({}, '', '/');
});

describe('public routes', () => {
  test('a first run lands on the setup screen from any address', async () => {
    mockBackend({ needsSetup: true });
    openAt('/');

    expect(await screen.findByText('Create the administrator')).toBeInTheDocument();
    expect(window.location.pathname).toBe('/setup');
  });

  test('without a session the dashboard redirects to sign-in', async () => {
    mockBackend({ me: null });
    openAt('/');

    expect(await screen.findByText('Sign in', { selector: '.auth-card-title' })).toBeInTheDocument();
    expect(window.location.pathname).toBe('/login');
  });

  test('the password reset screen is reachable without a session', async () => {
    mockBackend({ me: null });
    openAt('/reset-password');

    expect(await screen.findByText('Reset your password')).toBeInTheDocument();
  });

  test('signing in from the login screen opens the dashboard', async () => {
    const user = userEvent.setup();
    const fetchMock = mockBackend({ me: null, extra: { 'POST /auth/login': jsonResponse(SAM) } });
    openAt('/login');

    await user.type(await screen.findByLabelText(/^Username/), 'sam');
    await user.type(screen.getByLabelText(/^Password/), 'a-long-password-1');
    await user.click(screen.getByRole('button', { name: 'Sign in' }));

    expect(await screen.findByRole('heading', { name: 'Shortlister Agent' })).toBeInTheDocument();
    expect(JSON.parse(fetchMock.calls.find((call) => call.path === '/auth/login').init.body)).toEqual({
      username: 'sam', password: 'a-long-password-1',
    });
  });
});

describe('protected routes', () => {
  test('a signed-in user sees the dashboard with their name in the header', async () => {
    mockBackend();
    openAt('/');

    expect(await screen.findByRole('heading', { name: 'Shortlister Agent' })).toBeInTheDocument();
    expect(screen.getByText('sam')).toBeInTheDocument();
    expect(screen.queryByRole('link', { name: 'Admin' })).not.toBeInTheDocument();
  });

  test('unknown addresses fall back to the dashboard', async () => {
    mockBackend();
    openAt('/does/not/exist');

    expect(await screen.findByRole('heading', { name: 'Shortlister Agent' })).toBeInTheDocument();
    expect(window.location.pathname).toBe('/');
  });

  test('the account page is available to every signed-in user', async () => {
    mockBackend();
    openAt('/account');

    expect(await screen.findByText('Your account')).toBeInTheDocument();
  });

  test('a temporary password forces the change-password screen first', async () => {
    mockBackend({ me: { ...SAM, must_change_password: true } });
    openAt('/');

    expect(await screen.findByText('Choose your own password')).toBeInTheDocument();
    expect(window.location.pathname).toBe('/change-password');
  });

  test('administrators can open user management from the header', async () => {
    const user = userEvent.setup();
    mockBackend({ me: ROOT });
    openAt('/');

    await user.click(await screen.findByRole('link', { name: 'Admin' }));

    expect(await screen.findByRole('heading', { name: 'Create user' })).toBeInTheDocument();
    expect(window.location.pathname).toBe('/admin/users');
  });

  test('regular users are bounced from the admin area back to the dashboard', async () => {
    mockBackend();
    openAt('/admin/users');

    expect(await screen.findByRole('heading', { name: 'Shortlister Agent' })).toBeInTheDocument();
    await waitFor(() => expect(window.location.pathname).toBe('/'));
  });

  test('logging out returns to the sign-in screen', async () => {
    const user = userEvent.setup();
    mockBackend({ extra: { 'POST /auth/logout': jsonResponse({}) } });
    openAt('/');

    await user.click(await screen.findByRole('button', { name: 'Logout' }));

    expect(await screen.findByText('Sign in', { selector: '.auth-card-title' })).toBeInTheDocument();
  });
});
