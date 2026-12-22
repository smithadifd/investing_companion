import type { SymbolWatchlistItem, WatchlistItem } from '@/lib/api/types';

export function makeItem(overrides: Partial<WatchlistItem> = {}): WatchlistItem {
  return {
    id: 7,
    watchlist_id: 3,
    equity_id: 11,
    notes: 'Watch the Q3 guide.',
    target_price: '260',
    thesis:
      'Services keep growing faster than hardware, which holds margins up while unit sales stay flat.',
    track_calendar: false,
    entry_zones: [
      { tier: 'Starter', low: '215', high: '230' },
      { tier: 'Add', low: null, high: '200' },
    ],
    zone_statuses: [
      { tier: 'Starter', low: '215', high: '230', status: 'in_zone', distance_percent: null },
      { tier: 'Add', low: null, high: '200', status: 'above', distance_percent: '-9.50' },
    ],
    catalyst_tags: [],
    added_at: '2026-12-01T00:00:00Z',
    equity: { id: 11, symbol: 'AAPL', name: 'Apple Inc.', exchange: 'NASDAQ', sector: null },
    quote: null,
    ...overrides,
  };
}

export function makeSymbolItem(
  overrides: Partial<SymbolWatchlistItem> = {}
): SymbolWatchlistItem {
  return { ...makeItem(), watchlist_name: 'Tech Giants', ...overrides };
}
