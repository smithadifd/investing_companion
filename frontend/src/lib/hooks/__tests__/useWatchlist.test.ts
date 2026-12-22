import { describe, it, expect, vi, beforeEach } from 'vitest';
import { renderHook, waitFor } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { createElement, type ReactNode } from 'react';
import {
  useUpdateWatchlist,
  useDeleteWatchlist,
  useImportWatchlist,
} from '../useWatchlist';
import type { Watchlist, WatchlistImport } from '../../api/types';

vi.mock('../../api/client', () => ({
  api: {
    updateWatchlist: vi.fn(),
    deleteWatchlist: vi.fn(),
    importWatchlist: vi.fn(),
  },
}));

import { api } from '../../api/client';

const mockedApi = vi.mocked(api);
const mockWatchlist: Watchlist = {
  id: 1,
  name: 'Core holdings',
  description: null,
  is_default: false,
  items: [],
  created_at: '2026-01-01T00:00:00Z',
  updated_at: '2026-01-01T00:00:00Z',
};

function createWrapper() {
  const queryClient = new QueryClient({
    defaultOptions: {
      queries: { retry: false, gcTime: Infinity },
      mutations: { retry: false },
    },
  });
  // A list mutation can affect more than the symbol currently on screen.
  queryClient.setQueryData(['watchlist-items-by-symbol', 'AAPL'], []);
  queryClient.setQueryData(['watchlist-items-by-symbol', 'MSFT'], []);
  vi.spyOn(queryClient, 'invalidateQueries');

  function Wrapper({ children }: { children: ReactNode }) {
    return createElement(QueryClientProvider, { client: queryClient }, children);
  }

  return { queryClient, wrapper: Wrapper };
}

function expectSymbolItemsInvalidated(queryClient: QueryClient) {
  expect(queryClient.invalidateQueries).toHaveBeenCalledWith({
    queryKey: ['watchlist-items-by-symbol'],
  });
  for (const symbol of ['AAPL', 'MSFT']) {
    expect(
      queryClient.getQueryState(['watchlist-items-by-symbol', symbol])?.isInvalidated
    ).toBe(true);
  }
}

describe('watchlist mutations refresh per-symbol items', () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it('invalidates per-symbol items after updating a watchlist', async () => {
    mockedApi.updateWatchlist.mockResolvedValue(mockWatchlist);
    const context = createWrapper();
    const { result } = renderHook(() => useUpdateWatchlist(), context);

    result.current.mutate({ id: 1, data: { name: 'Core holdings' } });
    await waitFor(() => expect(result.current.isSuccess).toBe(true));

    expect(mockedApi.updateWatchlist).toHaveBeenCalledWith(1, { name: 'Core holdings' });
    expectSymbolItemsInvalidated(context.queryClient);
  });

  it('invalidates per-symbol items after deleting a watchlist', async () => {
    mockedApi.deleteWatchlist.mockResolvedValue(undefined);
    const context = createWrapper();
    const { result } = renderHook(() => useDeleteWatchlist(), context);

    result.current.mutate(1);
    await waitFor(() => expect(result.current.isSuccess).toBe(true));

    expect(mockedApi.deleteWatchlist).toHaveBeenCalledWith(1);
    expectSymbolItemsInvalidated(context.queryClient);
  });

  it('invalidates per-symbol items after importing a watchlist', async () => {
    const data: WatchlistImport = {
      name: 'Core holdings',
      items: [{ symbol: 'AAPL', thesis: 'Services growth supports margins.' }],
    };
    mockedApi.importWatchlist.mockResolvedValue(mockWatchlist);
    const context = createWrapper();
    const { result } = renderHook(() => useImportWatchlist(), context);

    result.current.mutate(data);
    await waitFor(() => expect(result.current.isSuccess).toBe(true));

    expect(mockedApi.importWatchlist).toHaveBeenCalledWith(data);
    expectSymbolItemsInvalidated(context.queryClient);
  });
});
