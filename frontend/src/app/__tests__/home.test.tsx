import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen } from '@/test/utils';
import Dashboard from '../page';
import { makePortfolio, makePosition } from '@/components/dashboard/__tests__/pulse-fixtures';

const mockUsePortfolio = vi.fn();
const mockUseMarketOverview = vi.fn();
const mockUseAllWatchlistItems = vi.fn();
vi.mock('@/lib/hooks/useTrade', () => ({ usePortfolio: () => mockUsePortfolio() }));
vi.mock('@/lib/hooks/useMarket', () => ({ useMarketOverview: () => mockUseMarketOverview() }));
vi.mock('@/lib/hooks/useWatchlist', () => ({
  useAllWatchlistItems: () => mockUseAllWatchlistItems(),
  useAllWatchlistMovers: () => ({ data: undefined, isLoading: false, error: null }),
}));

// The blocks below the pulse check keep their content; only their place matters here.
vi.mock('@/components/dashboard/NeedsAttention', () => ({
  NeedsAttention: () => <h2>Needs Attention</h2>,
}));
vi.mock('@/components/dashboard/TradeReadiness', () => ({
  TradeReadiness: () => <h2>Trade Readiness</h2>,
}));
vi.mock('@/components/dashboard/CatalystExposure', () => ({
  CatalystExposure: () => <h2>Catalyst Exposure</h2>,
}));
vi.mock('@/components/dashboard/UpcomingEvents', () => ({
  UpcomingEvents: () => <h2>Upcoming Events</h2>,
}));
vi.mock('@/components/dashboard/NotificationsFeed', () => ({
  NotificationsFeed: () => <h2>Notifications</h2>,
}));

const REST = [
  'Needs Attention',
  'Trade Readiness',
  'Catalyst Exposure',
  'Upcoming Events',
  'Notifications',
];

function blocks() {
  render(<Dashboard />);
  return screen.getAllByRole('heading', { level: 2 }).map((h) => h.textContent);
}

describe('home page order', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    mockUsePortfolio.mockReturnValue({ data: makePortfolio([makePosition('AAA', '100')]), error: null });
    mockUseMarketOverview.mockReturnValue({
      data: { indices: [], gainers: [], losers: [] },
      isLoading: false,
      error: null,
    });
    mockUseAllWatchlistItems.mockReturnValue({
      items: [],
      listCount: 0,
      pendingCount: 0,
      failedCount: 0,
      isLoading: false,
      isError: false,
    });
  });

  it('leads with positions, then the market, then highlights, then the rest', () => {
    expect(blocks()).toEqual([
      'Your positions',
      'Market Snapshot',
      'Watchlist highlights',
      ...REST,
    ]);
  });

  it('leads with the market when there are no positions', () => {
    mockUsePortfolio.mockReturnValue({ data: makePortfolio([]), error: null });

    expect(blocks()).toEqual(['Market Snapshot', 'Watchlist highlights', ...REST]);
  });

  it.each([
    ['loading', { data: undefined, error: null }, 'Loading your positions…'],
    ['failed', { data: undefined, error: new Error('boom') }, 'Could not load your positions.'],
  ])('keeps the place of a %s portfolio and still shows the others', (_state, result, text) => {
    mockUsePortfolio.mockReturnValue(result);

    expect(blocks()).toEqual([
      'Your positions',
      'Market Snapshot',
      'Watchlist highlights',
      ...REST,
    ]);
    expect(screen.getByText(text)).toBeInTheDocument();
  });

  it('keeps every block when the market and the watchlists fail', () => {
    mockUseMarketOverview.mockReturnValue({
      data: undefined,
      isLoading: false,
      error: new Error('boom'),
    });
    mockUseAllWatchlistItems.mockReturnValue({
      items: [],
      listCount: 0,
      pendingCount: 0,
      failedCount: 0,
      isLoading: false,
      isError: true,
    });

    expect(blocks()).toEqual([
      'Your positions',
      'Market Snapshot',
      'Watchlist highlights',
      ...REST,
    ]);
    expect(screen.getByText('$12,345.60')).toBeInTheDocument();
  });
});
