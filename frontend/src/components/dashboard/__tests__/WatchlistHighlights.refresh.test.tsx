import { describe, it, expect, vi, beforeEach } from 'vitest';
import { QueryClientProvider, type QueryClient } from '@tanstack/react-query';
import { act, createTestQueryClient, render, screen } from '@/test/utils';
import type { Watchlist, WatchlistSummary } from '@/lib/api/types';
import { WatchlistHighlights } from '../WatchlistHighlights';
import { makeEntry } from './pulse-fixtures';

// The real hook over a mocked client: what the block says depends on what the
// query still holds after a refresh fails.
vi.mock('@/lib/api/client', () => ({
  api: {
    getWatchlists: vi.fn(),
    getWatchlist: vi.fn(),
  },
}));

import { api } from '@/lib/api/client';

const mockedApi = vi.mocked(api);
const LISTS = ['watchlists'];
const coreList: WatchlistSummary = {
  id: 1,
  name: 'Core holdings',
  description: null,
  is_default: false,
  item_count: 1,
  created_at: '2026-01-01T00:00:00Z',
  updated_at: '2026-01-01T00:00:00Z',
};

function renderBlock() {
  const queryClient = createTestQueryClient();
  render(
    <QueryClientProvider client={queryClient}>
      <WatchlistHighlights />
    </QueryClientProvider>
  );
  return queryClient;
}

/** Refetch the lists with an error, and wait until the block has seen it. */
async function failRefresh(queryClient: QueryClient) {
  mockedApi.getWatchlists.mockRejectedValue(new Error('boom'));
  await act(async () => {
    await queryClient.refetchQueries({ queryKey: LISTS });
    // Query notifies its observers in a zero timeout queued before this one.
    await new Promise((resolve) => setTimeout(resolve, 0));
  });
}

describe('WatchlistHighlights after a failed refresh of the lists', () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it('says it could not load, not that there are no watchlists', async () => {
    mockedApi.getWatchlists.mockResolvedValue([]);
    const queryClient = renderBlock();
    expect(await screen.findByText(/once you create a watchlist/)).toBeInTheDocument();

    await failRefresh(queryClient);

    expect(queryClient.getQueryState(LISTS)).toMatchObject({ status: 'error', data: [] });
    expect(screen.getByRole('status')).toHaveTextContent('Could not load your watchlists.');
  });

  it('keeps the rows of the lists it already knows', async () => {
    const list: Watchlist = { ...coreList, items: [makeEntry('AAA', '1.00')] };
    mockedApi.getWatchlists.mockResolvedValue([coreList]);
    mockedApi.getWatchlist.mockResolvedValue(list);
    const queryClient = renderBlock();
    expect(await screen.findByText('AAA')).toBeInTheDocument();

    await failRefresh(queryClient);

    expect(queryClient.getQueryState(LISTS)).toMatchObject({ status: 'error', data: [coreList] });
    expect(screen.getByText('AAA')).toBeInTheDocument();
    expect(screen.queryByText('Could not load your watchlists.')).not.toBeInTheDocument();
  });
});
