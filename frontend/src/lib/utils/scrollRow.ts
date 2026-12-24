/** What the focus ring takes beside a control: 2px of distance and 2px of line. */
const RING = 4;

/**
 * The `ref` of a row of buttons that scrolls sideways: brings a button wholly into
 * view, its ring included, when the Tab key moves the focus to it. The browser alone
 * does not scroll when a pixel of the button is in view already.
 *
 * With any other focus the row stays where it is. `:focus-visible` cannot tell them
 * apart: it also holds when the window becomes active again and gives the focus back,
 * just before the click that activated it reaches the button under the pointer.
 *
 * A browser moves the focus while it handles the press of the key. So a press counts
 * for the next focus only, and no longer than until any other key, a key release, a
 * press of mouse or finger, or the window losing the focus.
 */
export function showFocusedInRow(row: HTMLElement | null): (() => void) | undefined {
  if (!row) return undefined;

  const listeners = new AbortController();
  const { signal } = listeners;
  // On the way down, so that no control can keep an event from these listeners.
  const first = { capture: true, signal };

  let press: KeyboardEvent | null = null;
  const forget = () => {
    press = null;
  };

  window.addEventListener(
    'keydown',
    (event) => {
      // Alt stays allowed: Safari reaches buttons with Option and Tab.
      press = event.key === 'Tab' && !event.ctrlKey && !event.metaKey ? event : null;
    },
    first
  );
  window.addEventListener(
    'focusin',
    (event) => {
      const movedByKey = press !== null && !press.defaultPrevented;
      forget();
      const target = event.target as Element;
      if (movedByKey && row.contains(target)) scrollSideways(row, target);
    },
    first
  );
  window.addEventListener('keyup', forget, first);
  window.addEventListener('pointerdown', forget, first);
  // Not on the way down: that would also hear each control that loses the focus.
  window.addEventListener('blur', forget, { signal });

  return () => listeners.abort();
}

/** `scrollLeft` moves this row at once: no animation, and the page stays where it is. */
function scrollSideways(row: HTMLElement, target: Element): void {
  const view = row.getBoundingClientRect();
  const button = target.getBoundingClientRect();
  const left = button.left - RING - view.left;
  const right = button.right + RING - view.right;
  if (left < 0) {
    row.scrollLeft += Math.floor(left);
  } else if (right > 0) {
    row.scrollLeft += Math.ceil(right);
  }
}
