import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, within } from '@/test/utils';
import type { WatchlistItem } from '@/lib/api/types';
import { WatchlistHighlights } from '../WatchlistHighlights';
import { makeEntry } from './pulse-fixtures';

const mockUseAllWatchlistItems = vi.fn();
vi.mock('@/lib/hooks/useWatchlist', () => ({
  useAllWatchlistItems: () => mockUseAllWatchlistItems(),
}));

function renderWith(items: WatchlistItem[], state: Record<string, unknown> = {}) {
  mockUseAllWatchlistItems.mockReturnValue({
    items,
    listCount: 1,
    pendingCount: 0,
    failedCount: 0,
    isLoading: false,
    isError: false,
    ...state,
  });
  return render(<WatchlistHighlights />);
}

function rows() {
  return within(screen.getByRole('list', { name: 'Highlights' })).getAllByRole('link');
}

function symbols() {
  return rows().map((row) => row.getAttribute('href')?.replace('/equity/', ''));
}

describe('WatchlistHighlights', () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it('puts names in an entry zone first, then the biggest moves either way', () => {
    renderWith([
      makeEntry('UP', '4.00'),
      makeEntry('ZONESMALL', '0.50', ['in_zone']),
      makeEntry('DOWN', '-9.00', ['below']),
      makeEntry('ZONEBIG', '-2.00', ['above', 'in_zone']),
      makeEntry('NEAR', '1.00', ['approaching']),
    ]);

    expect(symbols()).toEqual(['ZONEBIG', 'ZONESMALL', 'DOWN', 'UP', 'NEAR']);
    expect(within(rows()[0]).getByText('In entry zone')).toBeInTheDocument();
    expect(within(rows()[2]).queryByText('In entry zone')).not.toBeInTheDocument();
    expect(within(rows()[2]).getByText('-9.00%').textContent).toBe('▼ -9.00%');
    expect(within(rows()[3]).getByText('+4.00%').textContent).toBe('▲ +4.00%');
  });

  it('fills up to six rows with the biggest moves', () => {
    renderWith([
      makeEntry('ZONE', '0.10', ['in_zone']),
      ...[1, 2, 3, 4, 5, 6, 7].map((n) => makeEntry(`M${n}`, `${n}`)),
    ]);

    expect(symbols()).toEqual(['ZONE', 'M7', 'M6', 'M5', 'M4', 'M3']);
  });

  it('shows every name in an entry zone, even past six, and then no movers', () => {
    renderWith([
      makeEntry('MOVER', '30.00'),
      ...[1, 2, 3, 4, 5, 6, 7, 8].map((n) => makeEntry(`Z${n}`, `${n}`, ['in_zone'])),
    ]);

    expect(symbols()).toEqual(['Z8', 'Z7', 'Z6', 'Z5', 'Z4', 'Z3', 'Z2', 'Z1']);
  });

  it('shows a symbol on two lists once, in its zone if either entry is', () => {
    renderWith([
      makeEntry('TWICE', '1.00', ['above']),
      makeEntry('OTHER', '5.00'),
      makeEntry('TWICE', '1.00', ['in_zone']),
      makeEntry('TWICE', '1.00', ['below']),
    ]);

    expect(symbols()).toEqual(['TWICE', 'OTHER']);
    expect(within(rows()[0]).getByText('In entry zone')).toBeInTheDocument();
  });

  it('shows the biggest moves when nothing has a zone', () => {
    renderWith([makeEntry('AAA', '-1.00'), makeEntry('BBB', '2.00')]);

    expect(symbols()).toEqual(['BBB', 'AAA']);
    expect(screen.queryByText('In entry zone')).not.toBeInTheDocument();
  });

  it('leaves out names without a quote or a known move, and marks delayed prices', () => {
    renderWith([
      makeEntry('NOQUOTE', null, ['unknown']),
      makeEntry('NOMOVE', '0', [], { previous_close: null }),
      makeEntry('ZONED', '0', ['in_zone'], { previous_close: null }),
      makeEntry('SLOW', '2.00', [], { stale: true }),
    ]);

    expect(symbols()).toEqual(['ZONED', 'SLOW']);
    expect(within(rows()[0]).getByText('No day change')).toBeInTheDocument();
    expect(within(rows()[1]).getByText('Delayed price')).toBeInTheDocument();
  });

  it('says what will appear when there are no watchlists', () => {
    renderWith([], { listCount: 0 });

    expect(screen.getByRole('status')).toHaveTextContent(/once you create a watchlist/);
  });

  it('says what will appear when nothing has a quote', () => {
    renderWith([makeEntry('AAA', null)]);

    expect(screen.getByRole('status')).toHaveTextContent(/once your watchlists have prices/);
  });

  it('says it is loading, and says when it failed', () => {
    const { unmount } = renderWith([], { listCount: 0, isLoading: true });
    expect(screen.getByRole('status')).toHaveTextContent('Loading your watchlists…');
    unmount();

    renderWith([], { listCount: 0, isError: true });
    expect(screen.getByRole('status')).toHaveTextContent('Could not load your watchlists.');
  });

  it('keeps the rows it has while one list loads and another fails', () => {
    renderWith([makeEntry('AAA', '1.00')], { listCount: 4, pendingCount: 1, failedCount: 2 });

    expect(symbols()).toEqual(['AAA']);
    expect(screen.getByText('Loading 1 watchlist…')).toBeInTheDocument();
    expect(screen.getByText('Could not update 2 watchlists.')).toBeInTheDocument();
  });

  it('does not call a loading list empty', () => {
    renderWith([], { listCount: 1, pendingCount: 1 });

    expect(screen.getByText('Loading 1 watchlist…')).toBeInTheDocument();
    expect(screen.queryByText(/once your watchlists have prices/)).not.toBeInTheDocument();
  });

  it('does not call a failed list empty', () => {
    renderWith([], { listCount: 1, failedCount: 1 });

    expect(screen.getByText('Could not update 1 watchlist.')).toBeInTheDocument();
    expect(screen.queryByText(/will appear here/)).not.toBeInTheDocument();
  });
});
