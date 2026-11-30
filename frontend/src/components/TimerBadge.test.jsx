import { act, render, screen } from '@testing-library/react';
import { beforeEach, describe, expect, test, vi } from 'vitest';
import TimerBadge, { formatTime } from './TimerBadge';

beforeEach(() => {
  vi.useFakeTimers();
  vi.setSystemTime(new Date('2026-01-01T00:00:00Z'));
});

describe('formatTime', () => {
  test.each([
    [0, '00:00'],
    [9, '00:09'],
    [65, '01:05'],
    [600, '10:00'],
    [3725, '62:05'],
  ])('%i seconds is %s', (seconds, text) => {
    expect(formatTime(seconds)).toBe(text);
  });
});

describe('TimerBadge', () => {
  test('renders nothing while idle', () => {
    const { container } = render(<TimerBadge status="idle" />);

    expect(container).toBeEmptyDOMElement();
  });

  test('counts up every second while running', () => {
    render(<TimerBadge status="running" />);
    expect(screen.getByText('00:00')).toBeInTheDocument();
    expect(screen.getByTitle('Execution in progress')).toHaveClass('timer-badge--running');

    act(() => vi.advanceTimersByTime(65_000));

    expect(screen.getByText('01:05')).toBeInTheDocument();
  });

  test('freezes the final time when the run finishes', () => {
    const { rerender } = render(<TimerBadge status="running" />);
    act(() => vi.advanceTimersByTime(12_000));

    rerender(<TimerBadge status="done" />);
    act(() => vi.advanceTimersByTime(30_000));

    expect(screen.getByText('00:12')).toBeInTheDocument();
    expect(screen.getByTitle('Total execution time')).toHaveClass('timer-badge--stopped');
  });

  test('going back to idle clears the badge, and a new run starts from zero', () => {
    const { rerender, container } = render(<TimerBadge status="running" />);
    act(() => vi.advanceTimersByTime(5_000));

    rerender(<TimerBadge status="idle" />);
    expect(container).toBeEmptyDOMElement();

    rerender(<TimerBadge status="running" />);
    act(() => vi.advanceTimersByTime(2_000));
    expect(screen.getByText('00:02')).toBeInTheDocument();
  });

  test('shows an optional label and merges style overrides', () => {
    render(<TimerBadge status="running" label="Elapsed:" style={{ fontSize: '20px' }} />);

    expect(screen.getByText('Elapsed:')).toBeInTheDocument();
    expect(screen.getByTitle('Execution in progress')).toHaveStyle({ fontSize: '20px' });
  });

  test('stops its interval on unmount', () => {
    const { unmount } = render(<TimerBadge status="running" />);

    unmount();

    expect(vi.getTimerCount()).toBe(0);
  });
});
