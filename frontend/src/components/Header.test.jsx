import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import { beforeEach, describe, expect, test, vi } from 'vitest';
import Header from './Header';

const auth = { user: null, signOut: vi.fn() };

vi.mock('../auth/AuthContext', () => ({ useAuth: () => auth }));

function renderHeader(props = {}) {
  const onReset = vi.fn();
  render(
    <MemoryRouter>
      <Header shortlisterStatus="idle" linkedinStatus="idle" onReset={onReset} {...props} />
    </MemoryRouter>,
  );
  return { onReset };
}

function step(name) {
  return screen.getByText(name).closest('.step');
}

beforeEach(() => {
  auth.user = null;
  auth.signOut = vi.fn();
});

describe('pipeline progress', () => {
  test('marks idle steps as neither active nor done', () => {
    renderHeader();

    expect(step('Shortlister')).not.toHaveClass('step--active');
    expect(step('Shortlister')).not.toHaveClass('step--done');
    expect(step('LinkedIn Finder')).not.toHaveClass('step--active');
    expect(step('LinkedIn Finder')).not.toHaveClass('step--done');
  });

  test('highlights the running step and the finished step', () => {
    renderHeader({ shortlisterStatus: 'done', linkedinStatus: 'running' });

    expect(step('Shortlister')).toHaveClass('step--done');
    expect(step('LinkedIn Finder')).toHaveClass('step--active');
  });

  test('an errored step is not shown as done', () => {
    renderHeader({ shortlisterStatus: 'error' });

    expect(step('Shortlister')).not.toHaveClass('step--done');
    expect(step('Shortlister')).not.toHaveClass('step--active');
  });
});

test('Reset All calls onReset', async () => {
  const { onReset } = renderHeader();

  await userEvent.click(screen.getByRole('button', { name: 'Reset All' }));

  expect(onReset).toHaveBeenCalledTimes(1);
});

describe('account menu', () => {
  test('is hidden without a signed-in user', () => {
    renderHeader();

    expect(screen.queryByRole('button', { name: 'Logout' })).not.toBeInTheDocument();
    expect(screen.queryByRole('link', { name: 'Account' })).not.toBeInTheDocument();
  });

  test('a regular user sees their name, the account link and logout but no admin link', async () => {
    auth.user = { username: 'sam', role: 'user' };
    renderHeader();

    expect(screen.getByText('sam')).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'Account' })).toHaveAttribute('href', '/account');
    expect(screen.queryByRole('link', { name: 'Admin' })).not.toBeInTheDocument();

    await userEvent.click(screen.getByRole('button', { name: 'Logout' }));
    expect(auth.signOut).toHaveBeenCalledTimes(1);
  });

  test('an administrator also gets the admin link', () => {
    auth.user = { username: 'root', role: 'admin' };
    renderHeader();

    expect(screen.getByRole('link', { name: 'Admin' })).toHaveAttribute('href', '/admin/users');
  });
});
