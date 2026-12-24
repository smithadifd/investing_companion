import { describe, it, expect, vi } from 'vitest';
import { act, render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import {
  buttonAt,
  layOutRow,
  leaveWindow,
  returnToWindow,
  showsWhole,
} from '../../test/scrollRow';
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

  it('are wholly in view, ring included, when the keyboard reaches them', async () => {
    render(<RatiosPage />);
    const row = screen
      .getByRole('button', { name: 'All' })
      .closest<HTMLElement>('.overflow-x-auto')!;
    const chips = within(row).getAllByRole('button');
    // The widths Chrome gives on a page 414px wide.
    layOutRow(row, 390, [42, 101, 66, 66, 70, 76]);
    expect(chips).toHaveLength(6);
    expect(showsWhole(row, chips[5])).toBe(false);

    const user = userEvent.setup();
    act(() => chips[0].focus());
    for (const item of chips.slice(1)) {
      await user.tab();
      expect(item).toHaveFocus();
      expect(showsWhole(row, item), item.textContent ?? '').toBe(true);
    }
    for (const item of chips.toReversed().slice(1)) {
      await user.tab({ shift: true });
      expect(item).toHaveFocus();
      expect(showsWhole(row, item), item.textContent ?? '').toBe(true);
    }
  });

  it.each([
    ['released', '{Tab}'],
    ['never released in the page', '{Tab>}'],
  ])('stay under the pointer when a click returns to the window, the Tab key %s', async (_, tab) => {
    render(<RatiosPage />);
    const row = screen
      .getByRole('button', { name: 'All' })
      .closest<HTMLElement>('.overflow-x-auto')!;
    const chips = within(row).getAllByRole('button');
    layOutRow(row, 336, [42, 101, 66, 66, 70, 76]);
    const user = userEvent.setup();
    for (let i = 0; i < 20 && document.activeElement !== chips[0]; i++) await user.keyboard(tab);
    expect(chips[0]).toHaveFocus();

    // Scrolled to the end, with the pointer on the last button but one.
    row.scrollLeft = 133;
    const box = chips[4].getBoundingClientRect();
    const pointer = box.left + box.width / 2;
    leaveWindow();
    returnToWindow(chips[0]);
    expect(chips[0].matches(':focus-visible')).toBe(true);
    await user.click(buttonAt(row, pointer));

    const selected = chips.filter((item) => item.classList.contains('bg-blue-600'));
    expect(selected.map((item) => item.textContent)).toEqual([chips[4].textContent]);
    expect(row.scrollLeft).toBe(133);
  });
});
