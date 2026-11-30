import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { beforeEach, describe, expect, test, vi } from 'vitest';
import { jsonResponse, routeFetch } from '../test/fakes';
import AccountPage from './AccountPage';
import ChangePasswordPage from './ChangePasswordPage';
import LoginPage from './LoginPage';
import ResetPasswordPage from './ResetPasswordPage';
import SetupPage from './SetupPage';
import UsersPage from './admin/UsersPage';

// Happy-path coverage only; the auth session owns the detailed behaviour of these screens.
const auth = {};

vi.mock('../auth/AuthContext', () => ({ useAuth: () => auth }));

function reset(overrides = {}) {
  for (const key of Object.keys(auth)) delete auth[key];
  Object.assign(auth, {
    user: null, needsSetup: false, loading: false, expired: false,
    signIn: vi.fn().mockResolvedValue({}), signOut: vi.fn(), completeSetup: vi.fn(), setUser: vi.fn(),
  }, overrides);
}

function renderPage(element, path = '/page') {
  return render(
    <MemoryRouter initialEntries={[path]}>
      <Routes>
        <Route path="/page" element={element} />
        <Route path="/" element={<span>dashboard</span>} />
        <Route path="/login" element={<span>login screen</span>} />
        <Route path="/setup" element={<span>setup screen</span>} />
        <Route path="/account" element={<span>account screen</span>} />
      </Routes>
    </MemoryRouter>,
  );
}

// A label that wraps its input (and a hint) can match twice; take the distinct element.
const field = (label) => [...new Set(screen.getAllByLabelText(new RegExp(`^${label}`)))][0];

beforeEach(() => reset());

describe('LoginPage', () => {
  test('signs in with the trimmed username', async () => {
    const user = userEvent.setup();
    renderPage(<LoginPage />);
    const submit = screen.getByRole('button', { name: 'Sign in' });
    expect(submit).toBeDisabled();

    await user.type(field('Username'), '  sam ');
    await user.type(field('Password'), 'correct horse');
    await user.click(submit);

    expect(auth.signIn).toHaveBeenCalledWith('sam', 'correct horse');
  });

  test('shows the server message when sign-in fails', async () => {
    auth.signIn.mockRejectedValue(new Error('Invalid username or password'));
    const user = userEvent.setup();
    renderPage(<LoginPage />);

    await user.type(field('Username'), 'sam');
    await user.type(field('Password'), 'nope');
    await user.click(screen.getByRole('button', { name: 'Sign in' }));

    expect(await screen.findByRole('alert')).toHaveTextContent('Invalid username or password');
  });

  test('says when the session expired and links to password recovery', () => {
    reset({ expired: true });
    renderPage(<LoginPage />);

    expect(screen.getByRole('status')).toHaveTextContent('Your session expired');
    expect(screen.getByRole('link', { name: 'Forgot your password?' })).toHaveAttribute('href', '/reset-password');
  });

  test('a first run goes to setup', () => {
    reset({ needsSetup: true });
    renderPage(<LoginPage />);

    expect(screen.getByText('setup screen')).toBeInTheDocument();
  });
});

describe('SetupPage', () => {
  test('creates the administrator and shows the recovery code once', async () => {
    reset({
      needsSetup: true,
      completeSetup: vi.fn().mockResolvedValue({ user: { username: 'root' }, recovery_code: 'AAAA-BBBB' }),
    });
    const user = userEvent.setup();
    renderPage(<SetupPage />);

    await user.type(field('Username'), 'root');
    await user.type(field('Password'), 'a-long-password-1');
    await user.type(field('Confirm password'), 'a-long-password-1');
    await user.click(screen.getByRole('button', { name: 'Create administrator' }));

    expect(auth.completeSetup).toHaveBeenCalledWith('root', 'a-long-password-1');
    expect(await screen.findByText('AAAA-BBBB')).toBeInTheDocument();

    await user.click(screen.getByRole('checkbox'));
    await user.click(screen.getByRole('button', { name: 'Continue to the dashboard' }));
    expect(await screen.findByText('dashboard')).toBeInTheDocument();
  });

  test('mismatched passwords never reach the server', async () => {
    reset({ needsSetup: true });
    const user = userEvent.setup();
    renderPage(<SetupPage />);

    await user.type(field('Username'), 'root');
    await user.type(field('Password'), 'a-long-password-1');
    await user.type(field('Confirm password'), 'different-password');
    await user.click(screen.getByRole('button', { name: 'Create administrator' }));

    expect(screen.getByRole('alert')).toHaveTextContent('The two passwords do not match.');
    expect(auth.completeSetup).not.toHaveBeenCalled();
  });

  test('an already configured install goes to login', () => {
    renderPage(<SetupPage />);

    expect(screen.getByText('login screen')).toBeInTheDocument();
  });
});

describe('ResetPasswordPage', () => {
  test('resets with the recovery code and shows the replacement code', async () => {
    const fetchMock = routeFetch({ 'POST /auth/password/reset': jsonResponse({ recovery_code: 'NEW-CODE' }) });
    vi.stubGlobal('fetch', fetchMock);
    const user = userEvent.setup();
    renderPage(<ResetPasswordPage />);

    await user.type(field('Username'), ' sam ');
    await user.type(field('Recovery code'), 'k7q2-9xmp');
    await user.type(field('New password'), 'a-long-password-1');
    await user.type(field('Confirm new password'), 'a-long-password-1');
    await user.click(screen.getByRole('button', { name: 'Reset password' }));

    expect(JSON.parse(fetchMock.calls[0].init.body)).toEqual({
      username: 'sam', recovery_code: 'K7Q2-9XMP', new_password: 'a-long-password-1',
    });
    expect(await screen.findByText('NEW-CODE')).toBeInTheDocument();

    await user.click(screen.getByRole('checkbox'));
    await user.click(screen.getByRole('button', { name: 'Go to sign in' }));
    expect(await screen.findByText('login screen')).toBeInTheDocument();
  });

  test('shows the server error for a wrong code', async () => {
    vi.stubGlobal('fetch', routeFetch({
      'POST /auth/password/reset': jsonResponse({ detail: 'Invalid recovery code' }, { status: 400 }),
    }));
    const user = userEvent.setup();
    renderPage(<ResetPasswordPage />);

    await user.type(field('Username'), 'sam');
    await user.type(field('Recovery code'), 'bad');
    await user.type(field('New password'), 'a-long-password-1');
    await user.type(field('Confirm new password'), 'a-long-password-1');
    await user.click(screen.getByRole('button', { name: 'Reset password' }));

    expect(await screen.findByRole('alert')).toHaveTextContent('Invalid recovery code');
  });
});

describe('ChangePasswordPage', () => {
  async function fillAndSubmit(user) {
    await user.type(field('Current password'), 'old-password-12');
    await user.type(field('New password'), 'new-password-123');
    await user.type(field('Confirm new password'), 'new-password-123');
    await user.click(screen.getByRole('button', { name: 'Change password' }));
  }

  test('a voluntary change updates the user and returns to the account page', async () => {
    reset({ user: { username: 'sam', role: 'user' } });
    const changed = { username: 'sam', role: 'user' };
    const fetchMock = routeFetch({ 'POST /auth/password/change': jsonResponse({ user: changed }) });
    vi.stubGlobal('fetch', fetchMock);
    const user = userEvent.setup();
    renderPage(<ChangePasswordPage />);

    await fillAndSubmit(user);

    expect(JSON.parse(fetchMock.calls[0].init.body)).toEqual({
      current_password: 'old-password-12', new_password: 'new-password-123',
    });
    expect(auth.setUser).toHaveBeenCalledWith(changed);
    expect(await screen.findByText('account screen')).toBeInTheDocument();
  });

  test('a forced change explains why and shows the new recovery code', async () => {
    reset({ user: { username: 'sam', role: 'user', must_change_password: true } });
    vi.stubGlobal('fetch', routeFetch({
      'POST /auth/password/change': jsonResponse({ user: { username: 'sam' }, recovery_code: 'FRESH-CODE' }),
    }));
    const user = userEvent.setup();
    renderPage(<ChangePasswordPage />);
    expect(screen.getByRole('status')).toHaveTextContent('temporary password');

    await fillAndSubmit(user);

    expect(await screen.findByText('FRESH-CODE')).toBeInTheDocument();
  });

  test('mismatched confirmation is rejected locally', async () => {
    reset({ user: { username: 'sam', role: 'user' } });
    const user = userEvent.setup();
    renderPage(<ChangePasswordPage />);

    await user.type(field('Current password'), 'old-password-12');
    await user.type(field('New password'), 'new-password-123');
    await user.type(field('Confirm new password'), 'something-else-12');
    await user.click(screen.getByRole('button', { name: 'Change password' }));

    expect(screen.getByRole('alert')).toHaveTextContent('The two passwords do not match.');
  });
});

describe('AccountPage', () => {
  test('shows the account facts and rotates the recovery code', async () => {
    reset({ user: { username: 'sam', role: 'user', last_login_at: null } });
    const fetchMock = routeFetch({ 'POST /auth/recovery-code/regenerate': jsonResponse({ recovery_code: 'ROTATED' }) });
    vi.stubGlobal('fetch', fetchMock);
    const user = userEvent.setup();
    renderPage(<AccountPage />);

    expect(screen.getByText('This is your first session')).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'Change password' })).toHaveAttribute('href', '/change-password');

    await user.type(field('Password'), 'my-password-12');
    await user.click(screen.getByRole('button', { name: 'Generate a new code' }));

    expect(JSON.parse(fetchMock.calls[0].init.body)).toEqual({ password: 'my-password-12' });
    expect(await screen.findByText('ROTATED')).toBeInTheDocument();

    await user.click(screen.getByRole('checkbox'));
    await user.click(screen.getByRole('button', { name: 'Done' }));
    expect(await screen.findByText('Your account')).toBeInTheDocument();
  });

  test('sign out calls the auth context', async () => {
    reset({ user: { username: 'sam', role: 'user' } });
    renderPage(<AccountPage />);

    await userEvent.click(screen.getByRole('button', { name: 'Sign out' }));

    expect(auth.signOut).toHaveBeenCalled();
  });
});

describe('UsersPage', () => {
  const USERS = [
    { id: 1, username: 'root', role: 'admin', is_active: true, must_change_password: false, last_login_at: null },
    { id: 2, username: 'sam', role: 'user', is_active: true, must_change_password: true, last_login_at: null },
  ];

  test('lists users, creates one and shows the one-time credentials', async () => {
    reset({ user: { id: 1, username: 'root', role: 'admin' } });
    const fetchMock = routeFetch({
      'GET /admin/users': jsonResponse({ users: USERS }),
      'POST /admin/users': jsonResponse({
        user: { username: 'jane' }, temporary_password: 'TEMP-PW', recovery_code: 'REC-CODE',
      }),
    });
    vi.stubGlobal('fetch', fetchMock);
    const user = userEvent.setup();
    renderPage(<UsersPage />);

    const samRow = (await screen.findByText('sam')).closest('tr');
    expect(within(samRow).getByText('Temporary')).toBeInTheDocument();
    expect(within(screen.getAllByRole('row')[1]).getByText('you')).toBeInTheDocument();

    await user.type(screen.getByPlaceholderText('jane.doe'), 'jane');
    await user.click(screen.getByRole('button', { name: 'Create user' }));

    expect(await screen.findByText('TEMP-PW')).toBeInTheDocument();
    expect(screen.getByText('REC-CODE')).toBeInTheDocument();
    const create = fetchMock.calls.find((call) => call.method === 'POST');
    expect(JSON.parse(create.init.body)).toEqual({ username: 'jane', role: 'user' });
  });

  test('disables another account and revokes sessions', async () => {
    reset({ user: { id: 1, username: 'root', role: 'admin' } });
    const fetchMock = routeFetch({
      'GET /admin/users': jsonResponse({ users: USERS }),
      'PATCH /admin/users/2': jsonResponse({}),
      'POST /admin/users/2/revoke-sessions': jsonResponse({}),
    });
    vi.stubGlobal('fetch', fetchMock);
    const user = userEvent.setup();
    renderPage(<UsersPage />);
    const samRow = (await screen.findByText('sam')).closest('tr');

    await user.click(within(samRow).getByRole('button', { name: 'Disable' }));
    await waitFor(() => expect(fetchMock.calls.some((call) => call.method === 'PATCH')).toBe(true));
    expect(JSON.parse(fetchMock.calls.find((call) => call.method === 'PATCH').init.body)).toEqual({ is_active: false });

    await user.click(within((await screen.findByText('sam')).closest('tr')).getByRole('button', { name: 'Revoke sessions' }));
    await waitFor(() => expect(fetchMock.calls.some((call) => call.path.endsWith('/revoke-sessions'))).toBe(true));
  });

  test('shows an empty state', async () => {
    reset({ user: { id: 1, username: 'root', role: 'admin' } });
    vi.stubGlobal('fetch', routeFetch({ 'GET /admin/users': jsonResponse({ users: [] }) }));
    renderPage(<UsersPage />);

    expect(await screen.findByText('No users yet.')).toBeInTheDocument();
  });
});
