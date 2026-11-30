import { act, render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, describe, expect, test, vi } from 'vitest';
import { jsonResponse, routeFetch } from '../test/fakes';
import DecisionMakersPanel from './DecisionMakersPanel';

const ADA = {
  id: 'dm-1', name: 'Ada Lovelace', position: 'CTO', company_name: 'Acme Corp',
  company_website: 'https://www.acme.test/about', linkedin_url: 'https://linkedin.com/in/ada',
};
const GRACE = {
  id: 'dm-2', name: 'Grace Hopper', position: 'VP Engineering', company_name: 'Beta Ltd',
  company_website: '', linkedin_url: 'https://linkedin.com/in/grace',
};
const ALAN = {
  id: 'dm-3', name: 'Alan Turing', position: 'Chief Scientist', company_name: 'Beta Ltd',
  company_website: 'beta.test', linkedin_url: '',
};

let routes;
let fetchMock;

function setup(dms = [ADA, GRACE, ALAN], overrides = {}) {
  routes = {
    'GET /linkedin/decision-makers': jsonResponse({ decision_makers: dms }),
    'POST /hunter/find-email': jsonResponse({ data: { email: 'ada@acme.test', score: 91 } }),
    'POST /hunter/store-email': jsonResponse({ ok: true }),
    'POST /hunter/smart-enrich': jsonResponse({}),
    ...overrides,
  };
  fetchMock = routeFetch(routes);
  vi.stubGlobal('fetch', fetchMock);
}

function renderPanel(props = {}) {
  return render(<DecisionMakersPanel linkedinStatus="idle" {...props} />);
}

function posts(path) {
  return fetchMock.calls.filter((call) => call.method === 'POST' && call.path === path);
}

const bodyOf = (call) => JSON.parse(call.init.body);
const rowOf = (name) => screen.getByText(name).closest('tr');

beforeEach(() => {
  setup();
});

describe('loading the list', () => {
  test('shows the decision makers, the count and the company domains', async () => {
    renderPanel();

    expect(await screen.findByText('Ada Lovelace')).toBeInTheDocument();
    expect(screen.getByText('3 DMs Found')).toBeInTheDocument();
    expect(screen.getByRole('link', { name: /acme\.test ↗/ })).toHaveAttribute('href', 'https://www.acme.test/about');
    expect(screen.getByRole('link', { name: /^beta\.test ↗/ })).toBeInTheDocument();
    expect(within(rowOf('Ada Lovelace')).getByRole('link', { name: /Profile/ })).toHaveAttribute(
      'href', ADA.linkedin_url,
    );
    expect(within(rowOf('Alan Turing')).getByText('N/A')).toBeInTheDocument();
    expect(within(rowOf('Alan Turing')).getByText('No LinkedIn URL')).toBeInTheDocument();
  });

  test('shows the empty state and hides the action buttons when there is nobody yet', async () => {
    setup([]);
    renderPanel();

    expect(await screen.findByText('No decision makers extracted yet.')).toBeInTheDocument();
    expect(screen.getByText('0 DMs Found')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /Find All Emails/ })).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /Smart Email Enrichment/ })).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /Export to Excel/ })).not.toBeInTheDocument();
  });

  test('singular label for exactly one decision maker', async () => {
    setup([ADA]);
    renderPanel();

    expect(await screen.findByText('1 DM Found')).toBeInTheDocument();
  });

  test('Refresh reloads the list', async () => {
    const user = userEvent.setup();
    renderPanel();
    await screen.findByText('Ada Lovelace');
    routes['GET /linkedin/decision-makers'] = jsonResponse({ decision_makers: [ADA, GRACE, ALAN, { ...ALAN, id: 'dm-4', name: 'Edsger Dijkstra' }] });

    await user.click(screen.getByRole('button', { name: /Refresh List/ }));

    expect(await screen.findByText('Edsger Dijkstra')).toBeInTheDocument();
  });

  test('reloads when the LinkedIn run status changes', async () => {
    const { rerender } = renderPanel({ linkedinStatus: 'running' });
    await screen.findByText('Ada Lovelace');
    const before = fetchMock.calls.length;

    rerender(<DecisionMakersPanel linkedinStatus="done" />);

    await waitFor(() => expect(fetchMock.calls.length).toBe(before + 1));
  });

  test('a failed load leaves the empty state instead of crashing', async () => {
    setup([], { 'GET /linkedin/decision-makers': new Error('offline') });
    renderPanel();

    expect(await screen.findByText('No decision makers extracted yet.')).toBeInTheDocument();
  });

  test('a non-OK answer keeps whatever was shown before', async () => {
    setup([], { 'GET /linkedin/decision-makers': jsonResponse({}, { status: 500 }) });
    renderPanel();

    expect(await screen.findByText('No decision makers extracted yet.')).toBeInTheDocument();
  });

  test('tolerates a response without the decision_makers field', async () => {
    setup([], { 'GET /linkedin/decision-makers': jsonResponse({}) });
    renderPanel();

    expect(await screen.findByText('0 DMs Found')).toBeInTheDocument();
  });
});

describe('filtering', () => {
  test('filters by name, position or company and reports the match count', async () => {
    const user = userEvent.setup();
    renderPanel();
    await screen.findByText('Ada Lovelace');
    const filter = screen.getByPlaceholderText(/Filter by Name, Position, or Company/);

    await user.type(filter, 'beta');
    expect(screen.queryByText('Ada Lovelace')).not.toBeInTheDocument();
    expect(screen.getByText('Grace Hopper')).toBeInTheDocument();
    expect(screen.getByText('Alan Turing')).toBeInTheDocument();
    expect(screen.getByText('Showing 2 of 3')).toBeInTheDocument();

    await user.clear(filter);
    await user.type(filter, 'cto');
    expect(screen.getByText('Ada Lovelace')).toBeInTheDocument();
    expect(screen.queryByText('Grace Hopper')).not.toBeInTheDocument();
  });

  test('says so when nothing matches', async () => {
    const user = userEvent.setup();
    renderPanel();
    await screen.findByText('Ada Lovelace');

    await user.type(screen.getByPlaceholderText(/Filter by/), 'zzz');

    expect(screen.getByText(/No decision makers match search query "zzz"/)).toBeInTheDocument();
  });
});

describe('finding one email', () => {
  test('posts the contact with the bare domain and shows the email, score and a store call', async () => {
    const user = userEvent.setup();
    renderPanel();
    await screen.findByText('Ada Lovelace');

    await user.click(within(rowOf('Ada Lovelace')).getByRole('button', { name: /Find Email/ }));

    expect(await screen.findByText('ada@acme.test')).toBeInTheDocument();
    expect(bodyOf(posts('/hunter/find-email')[0])).toEqual({
      linkedin_url: ADA.linkedin_url,
      full_name: 'Ada Lovelace',
      company: 'Acme Corp',
      domain: 'acme.test',
    });
    expect(screen.getByText('91% score')).toBeInTheDocument();
    await waitFor(() => expect(posts('/hunter/store-email')).toHaveLength(1));
    expect(bodyOf(posts('/hunter/store-email')[0])).toEqual({
      company_name: 'Acme Corp', dm_name: 'Ada Lovelace', email: 'ada@acme.test',
    });
  });

  test('derives the domain from a bare host and sends an empty one when there is no website', async () => {
    setup([GRACE, { ...ALAN, linkedin_url: 'https://linkedin.com/in/alan' }]);
    const user = userEvent.setup();
    renderPanel();
    await screen.findByText('Grace Hopper');

    await user.click(within(rowOf('Grace Hopper')).getByRole('button', { name: /Find Email/ }));
    await user.click(within(rowOf('Alan Turing')).getByRole('button', { name: /Find Email/ }));

    await waitFor(() => expect(posts('/hunter/find-email')).toHaveLength(2));
    expect(bodyOf(posts('/hunter/find-email')[0]).domain).toBe('');
    expect(bodyOf(posts('/hunter/find-email')[1]).domain).toBe('beta.test');
  });

  test.each([
    [95, 'background: rgb(220, 252, 231)'],
    [50, 'background: rgb(254, 249, 195)'],
    [10, 'background: rgb(254, 226, 226)'],
  ])('colours a score of %i by confidence band', async (score, style) => {
    routes['POST /hunter/find-email'] = jsonResponse({ data: { email: 'ada@acme.test', score } });
    const user = userEvent.setup();
    renderPanel();
    await screen.findByText('Ada Lovelace');

    await user.click(within(rowOf('Ada Lovelace')).getByRole('button', { name: /Find Email/ }));

    expect((await screen.findByText(`${score}% score`)).getAttribute('style')).toContain(style);
  });

  test('copy puts the email on the clipboard and briefly confirms it', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime });
    const writeText = vi.spyOn(navigator.clipboard, 'writeText');
    renderPanel();
    await screen.findByText('Ada Lovelace');
    await user.click(within(rowOf('Ada Lovelace')).getByRole('button', { name: /Find Email/ }));

    await user.click(await screen.findByRole('button', { name: /Copy/ }));

    expect(writeText).toHaveBeenCalledWith('ada@acme.test');
    expect(screen.getByRole('button', { name: '✓ Copied' })).toBeInTheDocument();
    await act(() => vi.advanceTimersByTimeAsync(2100));
    expect(screen.getByRole('button', { name: /📋 Copy/ })).toBeInTheDocument();
  });

  test('a result without an email offers a retry that asks again', async () => {
    routes['POST /hunter/find-email'] = [
      jsonResponse({ data: { email: null } }),
      jsonResponse({ data: { email: 'ada@acme.test' } }),
    ];
    const user = userEvent.setup();
    renderPanel();
    await screen.findByText('Ada Lovelace');
    await user.click(within(rowOf('Ada Lovelace')).getByRole('button', { name: /Find Email/ }));

    expect(await screen.findByText('No email address found')).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: 'Retry' }));

    expect(await screen.findByText('ada@acme.test')).toBeInTheDocument();
    expect(posts('/hunter/find-email')).toHaveLength(2);
    expect(posts('/hunter/store-email')).toHaveLength(1);
  });

  test('shows the server error, shortened with the full text in the tooltip, and can retry', async () => {
    const long = 'Hunter says the monthly credit allowance has been used up completely';
    routes['POST /hunter/find-email'] = [jsonResponse({ detail: long }, { status: 502 }), jsonResponse({ data: { email: 'ada@acme.test' } })];
    const user = userEvent.setup();
    renderPanel();
    await screen.findByText('Ada Lovelace');
    await user.click(within(rowOf('Ada Lovelace')).getByRole('button', { name: /Find Email/ }));

    const message = await screen.findByTitle(long);
    expect(message.textContent).toBe(`⚠️ ${long.slice(0, 35)}…`);
    expect(posts('/hunter/store-email')).toHaveLength(0);

    await user.click(screen.getByRole('button', { name: 'Retry' }));
    expect(await screen.findByText('ada@acme.test')).toBeInTheDocument();
  });

  test('reads a Hunter-style errors array and falls back to a generic message', async () => {
    routes['POST /hunter/find-email'] = [
      jsonResponse({ errors: [{ details: 'Rate limited' }] }, { status: 429 }),
      jsonResponse({}, { status: 500 }),
    ];
    const user = userEvent.setup();
    renderPanel();
    await screen.findByText('Ada Lovelace');
    await user.click(within(rowOf('Ada Lovelace')).getByRole('button', { name: /Find Email/ }));
    expect(await screen.findByText(/Rate limited/)).toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: 'Retry' }));
    expect(await screen.findByText(/Failed to find email/)).toBeInTheDocument();
  });

  test('a network error is shown on the row', async () => {
    routes['POST /hunter/find-email'] = new Error('Failed to fetch');
    const user = userEvent.setup();
    renderPanel();
    await screen.findByText('Ada Lovelace');

    await user.click(within(rowOf('Ada Lovelace')).getByRole('button', { name: /Find Email/ }));

    expect(await screen.findByText(/Failed to fetch/)).toBeInTheDocument();
  });

  test('a failing store-email call does not disturb the shown result', async () => {
    routes['POST /hunter/store-email'] = new Error('offline');
    const user = userEvent.setup();
    renderPanel();
    await screen.findByText('Ada Lovelace');

    await user.click(within(rowOf('Ada Lovelace')).getByRole('button', { name: /Find Email/ }));

    expect(await screen.findByText('ada@acme.test')).toBeInTheDocument();
    await waitFor(() => expect(posts('/hunter/store-email')).toHaveLength(1));
  });
});

describe('find all emails', () => {
  test('asks for every contact that has a LinkedIn URL, one after another', async () => {
    routes['POST /hunter/find-email'] = (init) => {
      const { full_name: name } = JSON.parse(init.body);
      return jsonResponse({ data: { email: `${name.split(' ')[0].toLowerCase()}@x.test` } });
    };
    const user = userEvent.setup();
    renderPanel();
    await screen.findByText('Ada Lovelace');

    await user.click(screen.getByRole('button', { name: /Find All Emails/ }));

    expect(await screen.findByText('grace@x.test')).toBeInTheDocument();
    expect(screen.getByText('ada@x.test')).toBeInTheDocument();
    expect(posts('/hunter/find-email').map((call) => bodyOf(call).full_name)).toEqual(['Ada Lovelace', 'Grace Hopper']);
    expect(screen.getByRole('button', { name: /Find All Emails/ })).toBeEnabled();
  });

  test('does not ask again for contacts that already have an email', async () => {
    const user = userEvent.setup();
    renderPanel();
    await screen.findByText('Ada Lovelace');
    await user.click(within(rowOf('Ada Lovelace')).getByRole('button', { name: /Find Email/ }));
    await screen.findByText('ada@acme.test');

    await user.click(screen.getByRole('button', { name: /Find All Emails/ }));

    await waitFor(() => expect(posts('/hunter/find-email')).toHaveLength(2));
    expect(posts('/hunter/find-email').map((call) => bodyOf(call).full_name)).toEqual(['Ada Lovelace', 'Grace Hopper']);
  });

  test('respects the current filter', async () => {
    const user = userEvent.setup();
    renderPanel();
    await screen.findByText('Ada Lovelace');
    await user.type(screen.getByPlaceholderText(/Filter by/), 'grace');

    await user.click(screen.getByRole('button', { name: /Find All Emails/ }));

    await waitFor(() => expect(posts('/hunter/find-email')).toHaveLength(1));
    expect(bodyOf(posts('/hunter/find-email')[0]).full_name).toBe('Grace Hopper');
  });
});

describe('smart enrichment', () => {
  const enrichedResponse = {
    enriched: [{ id: 'dm-2', raw: { data: { email: 'grace@beta.test', score: 80 } } }],
    no_indexed_dm_ids: ['dm-1'],
    total_emails_found: 1,
    skipped_companies: ['Acme Corp'],
    stopped_at_cap_companies: ['Beta Ltd'],
  };

  test('sends every contact, pins enriched ones first and summarises the outcome', async () => {
    routes['POST /hunter/smart-enrich'] = jsonResponse(enrichedResponse);
    const user = userEvent.setup();
    renderPanel();
    await screen.findByText('Ada Lovelace');

    await user.click(screen.getByRole('button', { name: /Smart Email Enrichment/ }));

    expect(await screen.findByText('grace@beta.test')).toBeInTheDocument();
    expect(bodyOf(posts('/hunter/smart-enrich')[0]).decision_makers).toEqual([
      { id: 'dm-1', name: 'Ada Lovelace', linkedin_url: ADA.linkedin_url, company_name: 'Acme Corp', company_website: ADA.company_website, position: 'CTO' },
      { id: 'dm-2', name: 'Grace Hopper', linkedin_url: GRACE.linkedin_url, company_name: 'Beta Ltd', company_website: '', position: 'VP Engineering' },
      { id: 'dm-3', name: 'Alan Turing', linkedin_url: '', company_name: 'Beta Ltd', company_website: 'beta.test', position: 'Chief Scientist' },
    ]);
    expect(screen.getByText(/1 email found/)).toHaveTextContent(
      '✅ 1 email found · ⛔ 1 company(s) had no indexed emails · 🎯 Capped at 3 for: Beta Ltd',
    );
    const names = screen.getAllByRole('row').slice(1).map((row) => row.querySelectorAll('td')[1].textContent);
    expect(names).toEqual(['Grace Hopper', 'Ada Lovelace', 'Alan Turing']);
    expect(within(rowOf('Grace Hopper')).getByText('⭐ SMART FIND')).toBeInTheDocument();
    expect(within(rowOf('Ada Lovelace')).getByText(/No emails indexed for this domain/)).toBeInTheDocument();
    await waitFor(() => expect(posts('/hunter/store-email')).toHaveLength(1));
    expect(bodyOf(posts('/hunter/store-email')[0])).toEqual({
      company_name: 'Beta Ltd', dm_name: 'Grace Hopper', email: 'grace@beta.test',
    });
  });

  test('says when nothing was found', async () => {
    routes['POST /hunter/smart-enrich'] = jsonResponse({});
    const user = userEvent.setup();
    renderPanel();
    await screen.findByText('Ada Lovelace');

    await user.click(screen.getByRole('button', { name: /Smart Email Enrichment/ }));

    expect(await screen.findByText('No emails found.')).toBeInTheDocument();
  });

  test('names companies whose email count could not be checked instead of saying nothing was found', async () => {
    routes['POST /hunter/smart-enrich'] = jsonResponse({ unchecked_companies: ['Acme Corp', 'Beta Ltd'] });
    const user = userEvent.setup();
    renderPanel();
    await screen.findByText('Ada Lovelace');

    await user.click(screen.getByRole('button', { name: /Smart Email Enrichment/ }));

    expect(await screen.findByText('❔ Could not check: Acme Corp, Beta Ltd')).toBeInTheDocument();
    expect(screen.queryByText('No emails found.')).not.toBeInTheDocument();
  });

  test('adds the unchecked companies to the rest of the summary', async () => {
    routes['POST /hunter/smart-enrich'] = jsonResponse({ total_emails_found: 1, unchecked_companies: ['Acme Corp'] });
    const user = userEvent.setup();
    renderPanel();
    await screen.findByText('Ada Lovelace');

    await user.click(screen.getByRole('button', { name: /Smart Email Enrichment/ }));

    expect(await screen.findByText(/1 email found/)).toHaveTextContent('✅ 1 email found · ❔ Could not check: Acme Corp');
  });

  test('pluralises the found count', async () => {
    routes['POST /hunter/smart-enrich'] = jsonResponse({ total_emails_found: 3 });
    const user = userEvent.setup();
    renderPanel();
    await screen.findByText('Ada Lovelace');

    await user.click(screen.getByRole('button', { name: /Smart Email Enrichment/ }));

    expect(await screen.findByText('✅ 3 emails found')).toBeInTheDocument();
  });

  test('shows a progress banner and locks the buttons while it runs', async () => {
    let finish;
    routes['POST /hunter/smart-enrich'] = () => new Promise((resolve) => { finish = () => resolve(jsonResponse({})); });
    const user = userEvent.setup();
    renderPanel();
    await screen.findByText('Ada Lovelace');

    await user.click(screen.getByRole('button', { name: /Smart Email Enrichment/ }));

    expect(await screen.findByText(/Checking email counts per company/)).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /Running Smart Enrichment/ })).toBeDisabled();
    expect(screen.getByRole('button', { name: /Find All Emails/ })).toBeDisabled();

    await act(async () => finish());
    expect(await screen.findByText('No emails found.')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /Smart Email Enrichment/ })).toBeEnabled();
  });

  test('shows the server error message', async () => {
    routes['POST /hunter/smart-enrich'] = jsonResponse({ detail: 'Hunter API key missing' }, { status: 503 });
    const user = userEvent.setup();
    renderPanel();
    await screen.findByText('Ada Lovelace');

    await user.click(screen.getByRole('button', { name: /Smart Email Enrichment/ }));

    expect(await screen.findByText('⚠️ Smart enrichment error: Hunter API key missing')).toBeInTheDocument();
  });

  test('falls back to Unknown error without a detail', async () => {
    routes['POST /hunter/smart-enrich'] = jsonResponse({}, { status: 500 });
    const user = userEvent.setup();
    renderPanel();
    await screen.findByText('Ada Lovelace');

    await user.click(screen.getByRole('button', { name: /Smart Email Enrichment/ }));

    expect(await screen.findByText('⚠️ Smart enrichment error: Unknown error')).toBeInTheDocument();
  });

  test('shows a network error', async () => {
    routes['POST /hunter/smart-enrich'] = new Error('Failed to fetch');
    const user = userEvent.setup();
    renderPanel();
    await screen.findByText('Ada Lovelace');

    await user.click(screen.getByRole('button', { name: /Smart Email Enrichment/ }));

    expect(await screen.findByText('⚠️ Network error: Failed to fetch')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /Smart Email Enrichment/ })).toBeEnabled();
  });
});

describe('export button', () => {
  test('appears once decision makers are loaded', async () => {
    renderPanel();

    expect(await screen.findByRole('button', { name: /Export to Excel/ })).toBeInTheDocument();
  });
});
