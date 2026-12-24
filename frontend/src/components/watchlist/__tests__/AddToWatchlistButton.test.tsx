import { describe, it, expect, vi } from 'vitest';
import { fireEvent, render, screen } from '@testing-library/react';
import { AddToWatchlistButton } from '../AddToWatchlistButton';

vi.mock('@/lib/hooks/useWatchlist', () => ({
  useWatchlists: () => ({ data: [{ id: 1, name: 'Growth' }], isLoading: false }),
  useAddWatchlistItem: () => ({ mutateAsync: vi.fn(), isPending: false }),
}));

describe('the list of watchlists to add to', () => {
  it('draws the focus ring inside its rows, because it cuts off what is outside', () => {
    render(<AddToWatchlistButton symbol="AAPL" />);
    fireEvent.click(screen.getByRole('button', { name: /Add to Watchlist/ }));

    const row = screen.getByRole('button', { name: 'Growth' });
    // jsdom draws nothing: this proves the class, not the picture.
    expect(row.closest('.overflow-hidden')).toHaveClass('[--focus-offset:-2px]');
  });
});
