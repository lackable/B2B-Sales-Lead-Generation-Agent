import { act, render, screen } from '@testing-library/react';
import { describe, expect, test, vi } from 'vitest';
import { FakeEventSource } from '../test/fakes';
import LogStream from './LogStream';

const URL_ = 'http://api.test/shortlister/stream';

function renderStream(props = {}) {
  const onDone = vi.fn();
  const view = render(<LogStream url={URL_} active onDone={onDone} label="Run Log" {...props} />);
  return { onDone, ...view };
}

describe('connection', () => {
  test('opens the stream with credentials and starts in the connecting state', () => {
    renderStream();

    expect(FakeEventSource.instances).toHaveLength(1);
    expect(FakeEventSource.last.url).toBe(URL_);
    expect(FakeEventSource.last.withCredentials).toBe(true);
    expect(screen.getByText('Connecting')).toBeInTheDocument();
    expect(screen.getByText('Waiting for output...')).toBeInTheDocument();
  });

  test('does not connect while inactive', () => {
    renderStream({ active: false });

    expect(FakeEventSource.instances).toHaveLength(0);
  });

  test('closes the stream on unmount', () => {
    const { unmount } = renderStream();
    const source = FakeEventSource.last;

    unmount();

    expect(source.closeCount).toBeGreaterThan(0);
  });

  test('reconnects with a fresh log when the url changes', () => {
    const { rerender, onDone } = renderStream();
    act(() => FakeEventSource.last.emit('log', 'old line'));

    rerender(<LogStream url={`${URL_}?x=1`} active onDone={onDone} label="Run Log" />);

    expect(FakeEventSource.instances).toHaveLength(2);
    expect(FakeEventSource.instances[0].closeCount).toBeGreaterThan(0);
    expect(screen.queryByText('old line')).not.toBeInTheDocument();
    expect(screen.getByText('Waiting for output...')).toBeInTheDocument();
  });
});

describe('log lines', () => {
  test('renders lines in order, switches to running and scrolls to the bottom', () => {
    renderStream();

    act(() => {
      FakeEventSource.last.emit('log', 'first');
      FakeEventSource.last.emit('log', 'second');
    });

    const log = screen.getByRole('log', { name: 'Run Log' });
    expect(log.textContent).toBe('firstsecond');
    expect(screen.getByText('Running')).toBeInTheDocument();
    expect(Element.prototype.scrollIntoView).toHaveBeenCalled();
  });

  test('classifies separator and company lines and keeps blank lines visible', () => {
    renderStream();

    act(() => {
      FakeEventSource.last.emit('log', '─'.repeat(12));
      FakeEventSource.last.emit('log', '  Processing: Acme');
      FakeEventSource.last.emit('log', '');
      FakeEventSource.last.emit('log', 'plain');
    });

    expect(screen.getByText('─'.repeat(12))).toHaveClass('log-line--separator');
    expect(screen.getByText(/Processing: Acme/)).toHaveClass('log-line--company');
    expect(screen.getByText('plain')).toHaveClass('log-line');
    expect(screen.getByText('plain')).not.toHaveClass('log-line--separator');
    expect(screen.getByRole('log').children[2].textContent).toBe(' ');
  });

  test('ignores keepalive pings', () => {
    renderStream();

    act(() => FakeEventSource.last.emit('ping', ''));

    expect(screen.getByText('Connecting')).toBeInTheDocument();
    expect(screen.getByText('Waiting for output...')).toBeInTheDocument();
  });
});

describe('completion', () => {
  test('a done event closes the stream, shows Completed and reports done', () => {
    const { onDone } = renderStream();
    const source = FakeEventSource.last;

    act(() => source.emit('done', 'done'));

    expect(screen.getByText('Completed')).toBeInTheDocument();
    expect(source.closeCount).toBeGreaterThan(0);
    expect(onDone).toHaveBeenCalledWith('done');
  });

  test('a done event carrying anything else is reported as an error', () => {
    const { onDone } = renderStream();

    act(() => FakeEventSource.last.emit('done', 'error'));

    expect(screen.getByText('Error')).toBeInTheDocument();
    expect(onDone).toHaveBeenCalledWith('error');
  });

  test('works without an onDone callback', () => {
    renderStream({ onDone: undefined });

    act(() => FakeEventSource.last.emit('done', 'done'));

    expect(screen.getByText('Completed')).toBeInTheDocument();
  });
});

describe('stream failure', () => {
  test('closes the stream, shows Error and tells the parent so the next run can reopen the log', () => {
    const { onDone } = renderStream();
    const source = FakeEventSource.last;
    act(() => source.emit('log', 'partial output'));

    act(() => source.fail());

    expect(source.closeCount).toBeGreaterThan(0);
    expect(screen.getByText('Error')).toBeInTheDocument();
    expect(onDone).toHaveBeenCalledTimes(1);
    expect(onDone).toHaveBeenCalledWith('error');
  });

  test('a stream the browser already gave up on is reported the same way', () => {
    const { onDone } = renderStream();

    act(() => FakeEventSource.last.fail({ closed: true }));

    expect(screen.getByText('Error')).toBeInTheDocument();
    expect(onDone).toHaveBeenCalledWith('error');
  });

  test('does not reconnect on its own, which would replay the whole server buffer', () => {
    renderStream();

    act(() => FakeEventSource.last.fail());

    expect(FakeEventSource.instances).toHaveLength(1);
  });
});
