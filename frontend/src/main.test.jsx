import { screen } from '@testing-library/react';
import { afterEach, expect, test, vi } from 'vitest';
import { jsonResponse, routeFetch } from './test/fakes';

afterEach(() => {
  document.body.innerHTML = '';
  window.history.pushState({}, '', '/');
});

test('the entry point mounts the app into #root', async () => {
  document.body.innerHTML = '<div id="root"></div>';
  vi.stubGlobal('fetch', routeFetch({
    'GET /auth/setup-status': jsonResponse({ needs_setup: false }),
    'GET /auth/me': jsonResponse({ detail: 'Not authenticated' }, { status: 401 }),
  }));

  await import('./main.jsx');

  expect(await screen.findByText('Sign in', { selector: '.auth-card-title' })).toBeInTheDocument();
});
