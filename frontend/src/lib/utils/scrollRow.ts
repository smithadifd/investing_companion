import type { FocusEvent } from 'react';

/** What the focus ring takes beside a control: 2px of distance and 2px of line. */
const RING = 4;

/**
 * The `onFocus` of a row of buttons that scrolls sideways: brings the button that
 * the keyboard reached wholly into view, its ring included. The browser alone does
 * not scroll when a pixel of the button is in view already.
 *
 * A click with the mouse is no `:focus-visible`, so the row stays under the pointer.
 * `scrollLeft` moves this row at once: no animation, and the page stays where it is.
 */
export function showFocusedInRow(event: FocusEvent<HTMLElement>): void {
  const row = event.currentTarget;
  if (!event.target.matches(':focus-visible')) return;

  const view = row.getBoundingClientRect();
  const button = event.target.getBoundingClientRect();
  const left = button.left - RING - view.left;
  const right = button.right + RING - view.right;
  if (left < 0) {
    row.scrollLeft += Math.floor(left);
  } else if (right > 0) {
    row.scrollLeft += Math.ceil(right);
  }
}
