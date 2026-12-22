import type {
  PortfolioSummary,
  PositionSummary,
  Quote,
  WatchlistItem,
  ZoneStatusValue,
} from '@/lib/api/types';

export function makeQuote(symbol: string, percent: string, overrides: Partial<Quote> = {}): Quote {
  return {
    symbol,
    price: '50.00',
    change: percent,
    change_percent: percent,
    open: '50',
    high: '50',
    low: '50',
    previous_close: '50',
    volume: 1000,
    market_cap: null,
    timestamp: '2026-01-05T15:00:00Z',
    stale: false,
    ...overrides,
  };
}

let nextId = 1;

/** A watchlist entry whose zones have the given statuses, as the backend sends them. */
export function makeEntry(
  symbol: string,
  percent: string | null,
  zones: ZoneStatusValue[] = [],
  quote: Partial<Quote> = {}
): WatchlistItem {
  const id = nextId++;
  return {
    id,
    watchlist_id: 1,
    equity_id: id,
    notes: null,
    target_price: null,
    thesis: null,
    track_calendar: false,
    entry_zones: [],
    zone_statuses: zones.map((status) => ({
      tier: 'Starter',
      low: '40',
      high: '55',
      status,
      distance_percent: null,
    })),
    catalyst_tags: [],
    added_at: '2026-01-01T00:00:00Z',
    equity: { id, symbol, name: `${symbol} Example Co`, exchange: null, sector: null },
    quote: percent === null ? null : makeQuote(symbol, percent, quote),
  };
}

export function makePosition(
  symbol: string,
  value: string | null,
  overrides: Partial<PositionSummary> = {}
): PositionSummary {
  const id = nextId++;
  return {
    equity_id: id,
    equity: { id, symbol, name: `${symbol} Example Co`, exchange: null, sector: null },
    account_id: null,
    account: null,
    quantity: '10',
    avg_cost_basis: '10',
    total_cost: '100',
    current_price: value,
    current_value: value,
    unrealized_pnl: null,
    unrealized_pnl_percent: null,
    day_change: value === null ? null : '5.00',
    day_change_percent: value === null ? null : '1.00',
    quote_stale: value === null ? null : false,
    realized_pnl: '0',
    first_trade_at: '2026-01-01T00:00:00Z',
    last_trade_at: '2026-01-01T00:00:00Z',
    ...overrides,
  };
}

export function makePortfolio(
  positions: PositionSummary[],
  overrides: Partial<PortfolioSummary> = {}
): PortfolioSummary {
  const open = positions.filter((p) => Number(p.quantity) !== 0);
  return {
    total_invested: '1000',
    current_value: '12345.60',
    total_unrealized_pnl: '0',
    total_realized_pnl: '0',
    day_change: '120.50',
    unpriced_count: open.filter((p) => p.current_value === null).length,
    positions,
    position_count: open.length,
    total_trades: positions.length,
    ...overrides,
  };
}
