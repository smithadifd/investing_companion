import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, within } from '@/test/utils';
import { PortfolioPulse } from '../PortfolioPulse';
import { makePortfolio, makePosition } from './pulse-fixtures';

const mockUsePortfolio = vi.fn();
vi.mock('@/lib/hooks/useTrade', () => ({
  usePortfolio: () => mockUsePortfolio(),
}));

function renderWith(data: ReturnType<typeof makePortfolio> | undefined, error: Error | null = null) {
  mockUsePortfolio.mockReturnValue({ data, error });
  return render(<PortfolioPulse />);
}

function rowSymbols() {
  return within(screen.getByRole('list', { name: 'Largest positions' }))
    .getAllByRole('link')
    .map((link) => link.getAttribute('href'));
}

describe('PortfolioPulse', () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it('shows the value, today and a label that says cash is not in it', () => {
    renderWith(makePortfolio([makePosition('AAA', '100')]));

    expect(screen.getByText('$12,345.60')).toBeInTheDocument();
    expect(screen.getByText('+$120.50').textContent).toBe('▲ +$120.50');
    expect(screen.getByText(/Value of open positions, cash\s+not included/)).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'View trades' })).toHaveAttribute('href', '/trades');
    expect(screen.queryByText(/not priced|delayed|no day change/i)).not.toBeInTheDocument();
  });

  it('gives a falling day a minus sign and a down glyph', () => {
    renderWith(makePortfolio([makePosition('AAA', '100')], { day_change: '-45.25' }));

    expect(screen.getByText('-$45.25').textContent).toBe('▼ -$45.25');
  });

  it('gives a flat day no direction', () => {
    renderWith(makePortfolio([makePosition('AAA', '100')], { day_change: '0' }));

    expect(screen.getByText('$0.00').textContent).toBe('$0.00');
  });

  it('lists the five largest open positions by size, unpriced last', () => {
    renderWith(
      makePortfolio([
        makePosition('NONE', null),
        makePosition('TINY', '1'),
        makePosition('MID', '300'),
        makePosition('SHORT', '-900', { quantity: '-3' }),
        makePosition('SOLD', null, { quantity: '0.0000' }),
        makePosition('BIG', '1000'),
        makePosition('LOW', '200'),
      ])
    );

    expect(rowSymbols()).toEqual([
      '/equity/BIG',
      '/equity/SHORT',
      '/equity/MID',
      '/equity/LOW',
      '/equity/TINY',
    ]);
  });

  it('leaves a closed position out even when there is room for it', () => {
    renderWith(
      makePortfolio([
        makePosition('HELD', '100'),
        makePosition('SOLD', null, { quantity: '0.0000' }),
      ])
    );

    expect(rowSymbols()).toEqual(['/equity/HELD']);
  });

  it('says how many positions have no price and never shows them as zero', () => {
    renderWith(
      makePortfolio([
        makePosition('AAA', '100'),
        makePosition('BBB', null),
        makePosition('CCC', null),
      ])
    );

    expect(screen.getByText('2 not priced')).toBeInTheDocument();
    expect(screen.getByText(/Value of priced positions only/)).toBeInTheDocument();
    expect(screen.getAllByText('Not priced')).toHaveLength(2);
    expect(screen.queryByText(/\$0\.00/)).not.toBeInTheDocument();
  });

  it('shows no total when no position has a price', () => {
    renderWith(
      makePortfolio([makePosition('AAA', null)], { current_value: null, day_change: null })
    );

    expect(screen.getByText('No prices for your positions right now.')).toBeInTheDocument();
    expect(screen.getByText('1 not priced')).toBeInTheDocument();
    expect(screen.queryByText(/\$/)).not.toBeInTheDocument();
  });

  it('marks delayed prices in the summary and on the row', () => {
    renderWith(
      makePortfolio([makePosition('AAA', '100', { quote_stale: true }), makePosition('BBB', '50')])
    );

    expect(screen.getByText('1 delayed price')).toBeInTheDocument();
    expect(screen.getAllByText('Delayed price')).toHaveLength(1);
  });

  it('says when a priced position has no day change', () => {
    renderWith(
      makePortfolio([makePosition('AAA', '100', { day_change: null, day_change_percent: null })], {
        day_change: null,
      })
    );

    expect(screen.getByText(/1 with no day change/)).toBeInTheDocument();
    expect(screen.getAllByText('No day change')).toHaveLength(2);
  });

  it('renders nothing once loaded with no open position', () => {
    const { container } = renderWith(makePortfolio([makePosition('SOLD', null, { quantity: '0' })]));

    expect(container).toBeEmptyDOMElement();
  });

  it('keeps its place and says so while loading', () => {
    renderWith(undefined);

    expect(screen.getByRole('heading', { name: 'Your positions' })).toBeInTheDocument();
    expect(screen.getByText('Loading your positions…')).toBeInTheDocument();
  });

  it('keeps its place and says so when the request fails', () => {
    renderWith(undefined, new Error('boom'));

    expect(screen.getByRole('heading', { name: 'Your positions' })).toBeInTheDocument();
    expect(screen.getByText('Could not load your positions.')).toBeInTheDocument();
  });

  it('does not read a failed refresh of an empty portfolio as no positions', () => {
    renderWith(makePortfolio([]), new Error('boom'));

    expect(screen.getByText('Could not load your positions.')).toBeInTheDocument();
  });

  it('keeps the last figures after a failed refresh and says they are old', () => {
    renderWith(makePortfolio([makePosition('AAA', '100')]), new Error('boom'));

    expect(screen.getByText('$12,345.60')).toBeInTheDocument();
    expect(screen.getByText(/Could not refresh/)).toBeInTheDocument();
  });
});
