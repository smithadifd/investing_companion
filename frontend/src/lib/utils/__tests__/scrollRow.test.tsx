import { describe, it, expect, vi } from 'vitest';
import { act, render, screen } from '@testing-library/react';
import { layOutRow, showsWhole } from '../../../test/scrollRow';
import { showFocusedInRow } from '../scrollRow';

// Three buttons of 100px in a row of 220px: the first two are in view, the third is not.
function renderRow() {
  render(
    <div data-testid="row" onFocus={showFocusedInRow}>
      <button>One</button>
      <button>Two</button>
      <button>Three</button>
    </div>
  );
  const row = screen.getByTestId('row');
  layOutRow(row, 220, [100, 100, 100]);
  const button = (name: string) => screen.getByRole('button', { name });
  return { row, button };
}

// jsdom calls every focused control :focus-visible, as a browser does after the Tab key.
describe('showFocusedInRow', () => {
  it('brings a button cut off on the right wholly into view', () => {
    const { row, button } = renderRow();
    row.scrollLeft = 10;
    expect(showsWhole(row, button('Three'))).toBe(false);

    act(() => button('Three').focus());
    expect(showsWhole(row, button('Three'))).toBe(true);
    // No further than needed: the end of the row.
    expect(row.scrollLeft).toBe(104);
  });

  it('brings a button cut off on the left wholly into view', () => {
    const { row, button } = renderRow();
    row.scrollLeft = 99;
    expect(showsWhole(row, button('One'))).toBe(false);

    act(() => button('One').focus());
    expect(showsWhole(row, button('One'))).toBe(true);
    expect(row.scrollLeft).toBe(0);
  });

  it('counts the ring: a button that touches the edge is moved in by its 4px', () => {
    const { row, button } = renderRow();
    row.scrollLeft = 100;
    act(() => button('Three').focus());
    expect(row.scrollLeft).toBe(104);

    row.scrollLeft = 4;
    act(() => button('One').focus());
    expect(row.scrollLeft).toBe(0);
  });

  it('leaves the row alone when the button is in view, and never moves it up or down', () => {
    const { row, button } = renderRow();
    act(() => button('Two').focus());
    expect(row.scrollLeft).toBe(0);

    act(() => button('Three').focus());
    expect(row.scrollTop).toBe(0);
    expect(document.documentElement.scrollTop).toBe(0);
  });

  it('leaves the row alone when the focus came from the mouse', () => {
    const { row, button } = renderRow();
    const three = button('Three');
    // What a browser answers after a click on a button.
    const matches = vi.spyOn(three, 'matches').mockReturnValue(false);

    act(() => three.focus());
    expect(three).toHaveFocus();
    expect(matches).toHaveBeenCalledWith(':focus-visible');
    expect(row.scrollLeft).toBe(0);
  });
});
