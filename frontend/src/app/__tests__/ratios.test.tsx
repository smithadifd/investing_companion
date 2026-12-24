import { describe, it, expect, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import RatiosPage from '../ratios/page';

vi.mock('@/lib/hooks/useRatio', () => ({
  useRatios: () => ({ data: undefined, isLoading: false }),
  useRatioQuotes: () => ({ data: undefined }),
  useToggleRatioFavorite: () => ({ mutate: vi.fn() }),
  useDeleteRatio: () => ({ mutate: vi.fn() }),
  useCreateRatio: () => ({ mutate: vi.fn() }),
  useInitializeRatios: () => ({ mutate: vi.fn() }),
}));
vi.mock('@/components/ratio/RatioChart', () => ({ RatioChart: () => null }));

describe('the category chips of the ratios page', () => {
  it('leave room for the focus ring in the row that scrolls, and none beside the page', () => {
    render(<RatiosPage />);

    const chips = screen.getByRole('button', { name: 'All' }).closest('.overflow-x-auto');
    // jsdom draws nothing: this proves the classes, not the picture.
    expect(chips).toHaveClass('px-1', 'pt-1', 'pb-2', '-mx-1', '-mt-1');
    // Drawn inside, the accent would vanish on the blue chip.
    expect(chips).not.toHaveClass('[--focus-offset:-2px]');
  });
});
