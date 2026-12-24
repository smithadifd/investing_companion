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
