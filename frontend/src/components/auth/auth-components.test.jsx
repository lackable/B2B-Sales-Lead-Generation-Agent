import { act, render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, test, vi } from 'vitest';
import AuthCard from './AuthCard';
import RecoveryCodeDialog from './RecoveryCodeDialog';

describe('AuthCard', () => {
  test('renders title, subtitle, children and footer', () => {
    render(
      <AuthCard title="Sign in" subtitle="Welcome back" footer={<a href="/x">Forgot?</a>}>
        <p>form goes here</p>
      </AuthCard>,
    );

    expect(screen.getByText('Sign in')).toBeInTheDocument();
    expect(screen.getByText('Welcome back')).toBeInTheDocument();
    expect(screen.getByText('form goes here')).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'Forgot?' })).toBeInTheDocument();
  });

  test('omits the subtitle and footer when not given', () => {
    const { container } = render(<AuthCard title="Only title">body</AuthCard>);

    expect(container.querySelector('.auth-card-subtitle')).toBeNull();
    expect(container.querySelector('.auth-card-footer')).toBeNull();
  });
});

describe('RecoveryCodeDialog', () => {
  const SECRETS = [
    { label: 'Recovery code', value: 'AAAA-BBBB' },
    { label: 'Temporary password', value: 'hunter2-hunter2' },
  ];

  function renderDialog(props = {}) {
    const onContinue = vi.fn();
    render(
      <RecoveryCodeDialog
        title="Save these"
        description="Shown once."
        secrets={SECRETS}
        onContinue={onContinue}
        {...props}
      />,
    );
    return { onContinue };
  }

  test('shows every secret and keeps Continue disabled until acknowledged', async () => {
    const user = userEvent.setup();
    const { onContinue } = renderDialog();

    expect(screen.getByRole('dialog', { name: 'Save these' })).toBeInTheDocument();
    expect(screen.getByText('AAAA-BBBB')).toBeInTheDocument();
    expect(screen.getByText('hunter2-hunter2')).toBeInTheDocument();

    const next = screen.getByRole('button', { name: 'Continue' });
    expect(next).toBeDisabled();

    await user.click(screen.getByRole('checkbox', { name: /I have saved this information/ }));
    expect(next).toBeEnabled();

    await user.click(next);
    expect(onContinue).toHaveBeenCalledTimes(1);
  });

  test('un-ticking the acknowledgement disables Continue again', async () => {
    const user = userEvent.setup();
    renderDialog();
    const box = screen.getByRole('checkbox');

    await user.click(box);
    await user.click(box);

    expect(screen.getByRole('button', { name: 'Continue' })).toBeDisabled();
  });

  test('uses a custom continue label and default heading', () => {
    renderDialog({ title: undefined, continueLabel: 'Go on' });

    expect(screen.getByRole('button', { name: 'Go on' })).toBeInTheDocument();
    expect(screen.getByText('Save these values now')).toBeInTheDocument();
    expect(screen.getByRole('dialog', { name: 'One-time credentials' })).toBeInTheDocument();
  });

  test('copy puts the secret on the clipboard and briefly confirms it', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime });
    const writeText = vi.spyOn(navigator.clipboard, 'writeText');
    renderDialog();

    await user.click(screen.getAllByRole('button', { name: 'Copy' })[1]);

    expect(writeText).toHaveBeenCalledWith('hunter2-hunter2');
    expect(await screen.findByRole('button', { name: '✓ Copied' })).toBeInTheDocument();
    expect(screen.getAllByRole('button', { name: 'Copy' })).toHaveLength(1);

    await act(() => vi.advanceTimersByTimeAsync(2100));
    expect(screen.queryByRole('button', { name: '✓ Copied' })).not.toBeInTheDocument();
  });

  test('a blocked clipboard does not break the dialog', async () => {
    const user = userEvent.setup();
    vi.spyOn(navigator.clipboard, 'writeText').mockRejectedValue(new Error('denied'));
    renderDialog();

    await user.click(screen.getAllByRole('button', { name: 'Copy' })[0]);

    expect(screen.queryByRole('button', { name: '✓ Copied' })).not.toBeInTheDocument();
    expect(screen.getByText('AAAA-BBBB')).toBeInTheDocument();
  });

  test('download saves all secrets to a text file', async () => {
    let savedBlob;
    URL.createObjectURL = vi.fn((blob) => {
      savedBlob = blob;
      return 'blob:creds';
    });
    URL.revokeObjectURL = vi.fn();
    const clicks = [];
    vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(function click() {
      clicks.push(this.download);
    });
    const user = userEvent.setup();
    renderDialog();

    await user.click(screen.getByRole('button', { name: 'Download .txt' }));

    expect(clicks).toEqual(['agent-pipeline-credentials.txt']);
    expect(URL.revokeObjectURL).toHaveBeenCalledWith('blob:creds');
    const text = await savedBlob.text();
    expect(text).toContain('Recovery code: AAAA-BBBB');
    expect(text).toContain('Temporary password: hunter2-hunter2');
  });
});
