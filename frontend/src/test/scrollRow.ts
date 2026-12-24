import { act } from '@testing-library/react';

const START = 12;
const PADDING = 4;
const GAP = 8;
const RING = 4;

/**
 * jsdom lays nothing out. This gives a row that scrolls sideways a width, and its
 * buttons theirs, side by side with the gap and padding of the pages; the places
 * follow the row's `scrollLeft` as in a browser.
 */
export function layOutRow(row: HTMLElement, width: number, buttonWidths: number[]): void {
  row.getBoundingClientRect = () => new DOMRect(START, 0, width, 48);
  let next = START + PADDING;
  [...row.children].forEach((button, index) => {
    const left = next;
    button.getBoundingClientRect = () =>
      new DOMRect(left - row.scrollLeft, 4, buttonWidths[index], 36);
    next += buttonWidths[index] + GAP;
  });
}

/** Whether the row shows the whole button and the ring around it. */
export function showsWhole(row: HTMLElement, button: Element): boolean {
  const view = row.getBoundingClientRect();
  const box = button.getBoundingClientRect();
  return box.left - RING >= view.left && box.right + RING <= view.right;
}

/** The button of the row at this place from the left, as a pointer would hit it. */
export function buttonAt(row: HTMLElement, x: number): HTMLElement {
  const hit = [...row.children].find((button) => {
    const box = button.getBoundingClientRect();
    return box.left <= x && x < box.right;
  });
  if (!(hit instanceof HTMLElement)) throw new Error(`no button at ${x}`);
  return hit;
}

/**
 * jsdom has no window to leave. These two send the events that Chrome sends, in its
 * order: the control loses the focus, then the window; the window gets it back, then
 * the control. In Chrome the control stays `document.activeElement` meanwhile, here not.
 */
export function leaveWindow(): void {
  act(() => {
    if (document.activeElement instanceof HTMLElement) document.activeElement.blur();
    window.dispatchEvent(new FocusEvent('blur'));
  });
}

export function returnToWindow(focused?: HTMLElement): void {
  act(() => {
    window.dispatchEvent(new FocusEvent('focus'));
    focused?.focus();
  });
}
