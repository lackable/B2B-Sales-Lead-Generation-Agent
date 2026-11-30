import { render, screen } from '@testing-library/react';
import { MemoryRouter, Route, Routes, useLocation } from 'react-router-dom';
import { beforeEach, describe, expect, test, vi } from 'vitest';
import RequireAdmin from './RequireAdmin';
import RequireAuth from './RequireAuth';

const auth = { user: null, needsSetup: false, loading: false };

vi.mock('./AuthContext', () => ({ useAuth: () => auth }));

function Where() {
  const location = useLocation();
  return <span data-testid="where">{location.pathname}{location.state?.from ? ` from=${location.state.from}` : ''}</span>;
}

function renderAt(path) {
  render(
    <MemoryRouter initialEntries={[path]}>
      <Routes>
        <Route path="/setup" element={<Where />} />
        <Route path="/login" element={<Where />} />
        <Route element={<RequireAuth />}>
          <Route path="/" element={<span>dashboard</span>} />
          <Route path="/change-password" element={<span>change password</span>} />
          <Route element={<RequireAdmin />}>
            <Route path="/admin/users" element={<span>user admin</span>} />
          </Route>
        </Route>
      </Routes>
    </MemoryRouter>,
  );
}

beforeEach(() => {
  Object.assign(auth, { user: null, needsSetup: false, loading: false });
});

describe('RequireAuth', () => {
  test('waits while the session is being checked', () => {
    auth.loading = true;
    renderAt('/');

    expect(screen.getByText('Checking your session…')).toBeInTheDocument();
  });

  test('sends a fresh install to setup', () => {
    auth.needsSetup = true;
    renderAt('/');

    expect(screen.getByTestId('where')).toHaveTextContent('/setup');
  });

  test('sends an anonymous visitor to login and remembers where they were going', () => {
    renderAt('/admin/users');

    expect(screen.getByTestId('where')).toHaveTextContent('/login from=/admin/users');
  });

  test('lets a signed-in user through', () => {
    auth.user = { username: 'sam', role: 'user' };
    renderAt('/');

    expect(screen.getByText('dashboard')).toBeInTheDocument();
  });

  test('a temporary password must be replaced before anything else is reachable', () => {
    auth.user = { username: 'sam', role: 'user', must_change_password: true };
    renderAt('/');

    expect(screen.getByText('change password')).toBeInTheDocument();
  });

  test('the change-password page itself stays reachable with a temporary password', () => {
    auth.user = { username: 'sam', role: 'user', must_change_password: true };
    renderAt('/change-password');

    expect(screen.getByText('change password')).toBeInTheDocument();
  });
});

describe('RequireAdmin', () => {
  test('lets administrators in', () => {
    auth.user = { username: 'root', role: 'admin' };
    renderAt('/admin/users');

    expect(screen.getByText('user admin')).toBeInTheDocument();
  });

  test('sends everyone else back to the dashboard', () => {
    auth.user = { username: 'sam', role: 'user' };
    renderAt('/admin/users');

    expect(screen.getByText('dashboard')).toBeInTheDocument();
    expect(screen.queryByText('user admin')).not.toBeInTheDocument();
  });
});
