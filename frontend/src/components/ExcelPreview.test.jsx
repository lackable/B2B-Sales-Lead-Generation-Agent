import { render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, test, vi } from 'vitest';
import ExcelPreview from './ExcelPreview';

const FULL = {
  company_name: 'Acme Corp',
  ticker: 'ACME',
  industry: 'Tools',
  revenue: '2,500,000,000',
  net_income: '1500000',
  employees: '1200',
  website: 'https://acme.test',
  linkedin_url: 'https://www.linkedin.com/company/acme',
  linkedin_confirmed: 'Verified',
};

function rowOf(name) {
  return screen.getByText(name).closest('tr');
}

describe('empty input', () => {
  test.each([[undefined], [null], [[]]])('renders nothing for %j', (companies) => {
    const { container } = render(<ExcelPreview companies={companies} onDownload={vi.fn()} />);

    expect(container).toBeEmptyDOMElement();
  });
});

describe('results table', () => {
  test('summarises the shortlist and calls onDownload', async () => {
    const onDownload = vi.fn();
    render(<ExcelPreview companies={[FULL, { company_name: 'Beta' }]} onDownload={onDownload} />);

    expect(screen.getByText(/Shortlist:/)).toHaveTextContent('Shortlist: 2 companies verified');
    await userEvent.click(screen.getByRole('button', { name: /Download Consolidated Excel Report/ }));
    expect(onDownload).toHaveBeenCalledTimes(1);
  });

  test('uses the singular for a single company', () => {
    render(<ExcelPreview companies={[FULL]} onDownload={vi.fn()} />);

    expect(screen.getByText(/Shortlist:/)).toHaveTextContent('Shortlist: 1 company verified');
  });

  test('shows every field of a complete company with abbreviated money values', () => {
    render(<ExcelPreview companies={[FULL]} onDownload={vi.fn()} />);

    const row = within(rowOf('Acme Corp'));
    expect(row.getByText('1')).toBeInTheDocument();
    expect(row.getByText('ACME')).toBeInTheDocument();
    expect(row.getByText('Tools')).toBeInTheDocument();
    expect(row.getByText('2.50B')).toBeInTheDocument();
    expect(row.getByText('1.50M')).toBeInTheDocument();
    expect(row.getByText('1200')).toBeInTheDocument();
    expect(row.getByRole('link', { name: 'https://acme.test' })).toHaveAttribute('href', 'https://acme.test');
    expect(row.getByRole('link', { name: 'View Profile' })).toHaveAttribute(
      'href', 'https://www.linkedin.com/company/acme',
    );
    expect(row.getByText('Verified')).toHaveClass('badge--success');
  });

  test('missing values become dashes and placeholders', () => {
    render(<ExcelPreview companies={[{ company_name: '' }]} onDownload={vi.fn()} />);

    const row = screen.getAllByRole('row')[1];
    expect(within(row).getAllByText('—').length).toBeGreaterThanOrEqual(6);
    expect(within(row).getAllByText('Not available')).toHaveLength(2);
    expect(within(row).getByText('Unknown')).toHaveClass('badge--muted');
  });

  test.each([
    ['999', '999'],
    ['1500', '1.5K'],
    ['2500000', '2.50M'],
    ['-3000000000', '-3.00B'],
    ['12.5', '12.5'],
    ['n/a', 'n/a'],
    ['None', '—'],
    ['nan', '—'],
    ['', '—'],
  ])('formats revenue %j as %s', (value, expected) => {
    render(<ExcelPreview companies={[{ company_name: 'Co', revenue: value }]} onDownload={vi.fn()} />);

    const revenueCell = screen.getAllByRole('row')[1].querySelectorAll('td')[4];
    expect(revenueCell).toHaveTextContent(expected);
  });

  test('long websites are shortened in the label but not in the link', () => {
    const website = `https://${'a'.repeat(50)}.test`;
    render(<ExcelPreview companies={[{ company_name: 'Co', website }]} onDownload={vi.fn()} />);

    const link = screen.getByRole('link', { name: /^https:\/\/a+…$/ });
    expect(link.textContent).toHaveLength(36);
    expect(link).toHaveAttribute('href', website);
    expect(link).toHaveAttribute('title', website);
  });

  test.each([
    ['None', 'Unknown', 'badge--muted'],
    ['nan', 'Unknown', 'badge--muted'],
    ['Verified', 'Verified', 'badge--success'],
    ['Not found', 'Not found', 'badge--warning'],
  ])('LinkedIn status %j renders as %s', (value, label, cls) => {
    render(<ExcelPreview companies={[{ company_name: 'Co', linkedin_confirmed: value }]} onDownload={vi.fn()} />);

    expect(screen.getByText(label, { selector: '.badge' })).toHaveClass(cls);
  });
});
