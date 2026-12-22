import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, within } from '@/test/utils';
import { WatchlistThesisPanel } from '../WatchlistThesisPanel';
import { makeSymbolItem } from '@/components/watchlist/__tests__/fixtures';
import type { Lesson, SymbolWatchlistItem } from '@/lib/api/types';

interface QueryState<T> {
  data: T | undefined;
  isLoading: boolean;
  error: Error | null;
}

let itemsState: QueryState<SymbolWatchlistItem[]>;
let lessonsState: QueryState<Lesson[]>;
const itemsCalls: string[] = [];
const lessonsCalls: Array<{ symbol?: string }> = [];

vi.mock('@/lib/hooks/useWatchlist', () => ({
  useSymbolWatchlistItems: (symbol: string) => {
    itemsCalls.push(symbol);
    return itemsState;
  },
}));
vi.mock('@/lib/hooks/useLessons', () => ({
  useLessons: (params: { symbol?: string }) => {
    lessonsCalls.push(params);
    return lessonsState;
  },
}));

const lesson: Lesson = {
  id: 1,
  trade_id: 9,
  equity_id: 11,
  symbol: 'AAPL',
  thesis_outcome: 'partial',
  lesson: 'Thesis right, exit too early.',
  tags: ['entry-zone'],
  created_at: '2026-11-02T00:00:00Z',
  updated_at: '2026-11-02T00:00:00Z',
};

describe('WatchlistThesisPanel', () => {
  beforeEach(() => {
    itemsCalls.length = 0;
    lessonsCalls.length = 0;
    itemsState = { data: [], isLoading: false, error: null };
    lessonsState = { data: [], isLoading: false, error: null };
  });

  it('shows thesis, zones, target and lessons for every watchlist holding the symbol', () => {
    itemsState.data = [
      makeSymbolItem(),
      makeSymbolItem({
        id: 8,
        watchlist_id: 4,
        watchlist_name: 'Long term',
        thesis: 'Buyback yield plus a growing dividend.',
        target_price: '300',
        notes: null,
        entry_zones: [],
        zone_statuses: [],
      }),
    ];
    lessonsState.data = [lesson];

    render(<WatchlistThesisPanel symbol="AAPL" />);

    expect(itemsCalls).toContain('AAPL');
    expect(lessonsCalls).toContainEqual({ symbol: 'AAPL' });

    const [first, second] = screen.getAllByTestId('thesis-panel-item');
    expect(within(first).getByRole('link', { name: 'Tech Giants' })).toHaveAttribute(
      'href',
      '/watchlists/3'
    );
    expect(
      within(first).getByText(/^Services keep growing faster than hardware/)
    ).toBeInTheDocument();
    expect(within(first).getByText('In zone')).toBeInTheDocument();
    expect(within(first).getByText('Above zone')).toBeInTheDocument();
    expect(within(first).getByText('$260.00')).toBeInTheDocument();

    expect(within(second).getByRole('link', { name: 'Long term' })).toHaveAttribute(
      'href',
      '/watchlists/4'
    );
    expect(within(second).getByText('Buyback yield plus a growing dividend.')).toBeInTheDocument();
    expect(within(second).getByText('$300.00')).toBeInTheDocument();
    expect(
      within(second).getByText(
        "No entry zones set. Add it from the edit button on AAPL's row in Long term."
      )
    ).toBeInTheDocument();

    const lessonRow = screen.getByTestId('thesis-panel-lesson');
    expect(within(lessonRow).getByText('Thesis right, exit too early.')).toBeInTheDocument();
    expect(within(lessonRow).getByText('Partially')).toBeInTheDocument();
    expect(within(lessonRow).getByText('entry-zone')).toBeInTheDocument();
  });

  it('without data, says what is missing and where to add it', () => {
    render(<WatchlistThesisPanel symbol="AAPL" />);

    expect(screen.queryAllByTestId('thesis-panel-item')).toHaveLength(0);
    expect(
      screen.getByText(/AAPL is not on any of your watchlists, so it has no thesis or entry zones yet\./)
    ).toHaveTextContent(/Add it with Add to Watchlist above/);
    expect(
      screen.getByText(/No lessons recorded for AAPL yet\./)
    ).toHaveTextContent(/from the Trades page/);
    expect(screen.queryAllByTestId('thesis-panel-lesson')).toHaveLength(0);
  });

  it('reports a failed load instead of an empty state', () => {
    itemsState = { data: undefined, isLoading: false, error: new Error('boom') };
    lessonsState = { data: undefined, isLoading: false, error: new Error('boom') };

    render(<WatchlistThesisPanel symbol="AAPL" />);

    expect(screen.getByText(/Could not load the watchlist items for AAPL/)).toBeInTheDocument();
    expect(screen.getByText(/Could not load the lessons for AAPL/)).toBeInTheDocument();
    expect(screen.queryByText(/is not on any of your watchlists/)).toBeNull();
  });
});
