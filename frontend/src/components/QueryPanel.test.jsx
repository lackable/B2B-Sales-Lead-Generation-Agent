import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, test, vi } from 'vitest';
import QueryPanel from './QueryPanel';

function renderPanel(props = {}) {
  const onSubmit = vi.fn();
  render(<QueryPanel onSubmit={onSubmit} disabled={false} status="idle" {...props} />);
  return { onSubmit, input: screen.getByLabelText('Company profile query') };
}

describe('submitting', () => {
  test('the run button stays disabled until the query has non-blank text', async () => {
    const user = userEvent.setup();
    const { input } = renderPanel();
    const button = screen.getByRole('button', { name: 'Run Shortlister' });
    expect(button).toBeDisabled();

    await user.type(input, '   ');
    expect(button).toBeDisabled();

    await user.type(input, 'Gold miners');
    expect(button).toBeEnabled();
  });

  test('submits the trimmed query', async () => {
    const user = userEvent.setup();
    const { onSubmit, input } = renderPanel();

    await user.type(input, '  Gold miners in Karnataka  ');
    await user.click(screen.getByRole('button', { name: 'Run Shortlister' }));

    expect(onSubmit).toHaveBeenCalledWith('Gold miners in Karnataka');
  });

  test('a blank query is never submitted, even through the form', async () => {
    const user = userEvent.setup();
    const { onSubmit, input } = renderPanel();

    await user.type(input, '   {Control>}{Enter}{/Control}');
    input.form.requestSubmit();

    expect(onSubmit).not.toHaveBeenCalled();
  });
});

describe('status display', () => {
  test('idle shows no status pill and the usual hint', () => {
    renderPanel();

    expect(screen.queryByText('Idle')).not.toBeInTheDocument();
    expect(screen.getByText(/will screen, research, and verify/)).toBeInTheDocument();
  });

  test('running locks the input, relabels the button and warns not to navigate away', () => {
    const { input } = renderPanel({ status: 'running', disabled: true });

    expect(input).toBeDisabled();
    expect(screen.getByRole('button', { name: 'Running...' })).toBeDisabled();
    expect(screen.getByText('Pipeline is running. Do not navigate away.')).toBeInTheDocument();
    expect(screen.getByText('Running', { selector: '.status-pill' })).toHaveClass('status-pill--running');
  });

  test.each([
    ['done', 'Completed'],
    ['error', 'Error'],
  ])('%s shows the %s pill', (status, label) => {
    renderPanel({ status });

    expect(screen.getByText(label, { selector: '.status-pill' })).toHaveClass(`status-pill--${status}`);
  });
});
