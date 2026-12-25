import { describe, it, expect, vi, afterEach } from 'vitest';
import { act, fireEvent, render, screen } from '@testing-library/react';
import { layOutRow, leaveWindow, returnToWindow, showsWhole } from '../../../test/scrollRow';
import { showFocusedInRow } from '../scrollRow';

// Three buttons of 100px in a row of 220px: the first two are in view, the third is not.
function renderRow() {
  const { unmount } = render(
    <>
      <button>Outside</button>
      <div data-testid="row" ref={showFocusedInRow}>
        <button>One</button>
        <button>Two</button>
        <button>Three</button>
      </div>
    </>
  );
  const row = screen.getByTestId('row');
  layOutRow(row, 220, [100, 100, 100]);
  const button = (name: string) => screen.getByRole('button', { name });
  return { row, button, unmount };
}

const keyDown = (init: KeyboardEventInit = {}) =>
  fireEvent.keyDown(document.activeElement!, { key: 'Tab', ...init });
const keyUp = () => fireEvent.keyUp(document.activeElement!, { key: 'Tab' });
const focus = (button: HTMLElement) => act(() => button.focus());

// jsdom moves no focus on a key press. This is the order of a browser: the key goes
// down, the focus moves, the key comes up.
function tabTo(button: HTMLElement, init?: KeyboardEventInit) {
  keyDown(init);
  focus(button);
  keyUp();
}

afterEach(() => vi.restoreAllMocks());

describe('showFocusedInRow, when the Tab key moves the focus', () => {
  it('brings a button cut off on the right wholly into view', () => {
    const { row, button } = renderRow();
    row.scrollLeft = 10;
    expect(showsWhole(row, button('Three'))).toBe(false);

    tabTo(button('Three'));
    expect(showsWhole(row, button('Three'))).toBe(true);
    // No further than needed: the end of the row.
    expect(row.scrollLeft).toBe(104);
  });

  it('brings a button cut off on the left wholly into view', () => {
    const { row, button } = renderRow();
    row.scrollLeft = 99;
    expect(showsWhole(row, button('One'))).toBe(false);

    tabTo(button('One'), { shiftKey: true });
    expect(showsWhole(row, button('One'))).toBe(true);
    expect(row.scrollLeft).toBe(0);
  });

  it('counts the ring: a button that touches the edge is moved in by its 4px', () => {
    const { row, button } = renderRow();
    row.scrollLeft = 100;
    tabTo(button('Three'));
    expect(row.scrollLeft).toBe(104);

    row.scrollLeft = 4;
    tabTo(button('One'), { shiftKey: true });
    expect(row.scrollLeft).toBe(0);
  });

  it('leaves the row alone when the button is in view, and never moves it up or down', () => {
    const { row, button } = renderRow();
    tabTo(button('Two'));
    expect(row.scrollLeft).toBe(0);

    tabTo(button('Three'));
    expect(row.scrollTop).toBe(0);
    expect(document.documentElement.scrollTop).toBe(0);
  });

  it('follows a key that is held down from button to button', () => {
    const { row, button } = renderRow();
    for (const name of ['One', 'Two', 'Three']) {
      keyDown();
      focus(button(name));
    }
    expect(row.scrollLeft).toBe(104);
  });

  it('works with Option and Tab, as in Safari', () => {
    const { row, button } = renderRow();
    tabTo(button('Three'), { altKey: true });
    expect(row.scrollLeft).toBe(104);
  });

  it('leaves the row alone when the focus goes to a control outside it', () => {
    const { row, button } = renderRow();
    tabTo(button('Outside'));
    expect(row.scrollLeft).toBe(0);
  });
});

describe('showFocusedInRow, when something else moves the focus', () => {
  const stop = (event: Event) => event.stopPropagation();
  const prevent = (event: Event) => event.preventDefault();

  it.each<[string, (button: (name: string) => HTMLElement) => void]>([
    ['a script, with no key before it', () => {}],
    ['a script, after Tab was released', () => { keyDown(); keyUp(); }],
    ['a script, after Tab was released on a control that stops the event', () => {
      document.body.addEventListener('keyup', stop);
      keyDown();
      keyUp();
      document.body.removeEventListener('keyup', stop);
    }],
    ['a script, after the page kept Tab from moving the focus', () => {
      document.body.addEventListener('keydown', prevent);
      keyDown();
      document.body.removeEventListener('keydown', prevent);
    }],
    ['a script, after Tab moved the focus to another button of the row', (button) => {
      keyDown();
      focus(button('One'));
    }],
    ['a script, after Tab moved the focus to a control outside the row', (button) => {
      keyDown();
      focus(button('Outside'));
    }],
    ['a script, after another key', () => { keyDown({ key: 'Enter' }); }],
    ['a script, after Tab and then another key', () => { keyDown(); keyDown({ key: 'Enter' }); }],
    ['a script, after Ctrl and Tab', () => { keyDown({ ctrlKey: true }); }],
    ['a script, after Cmd and Tab', () => { keyDown({ metaKey: true }); }],
    ['the mouse', (button) => { fireEvent.pointerDown(button('Three')); }],
    ['the mouse, while Tab is still down', (button) => {
      keyDown();
      fireEvent.pointerDown(button('Three'));
    }],
    ['the window, left with a shortcut whose key release the page never sees', () => {
      keyDown({ altKey: true });
      leaveWindow();
      returnToWindow();
    }],
  ])('leaves the row alone: %s', (_, before) => {
    const { row, button } = renderRow();
    before(button);
    focus(button('Three'));

    expect(button('Three')).toHaveFocus();
    expect(button('Three').matches(':focus-visible')).toBe(true);
    expect(row.scrollLeft).toBe(0);
  });
});

describe('the listeners of showFocusedInRow', () => {
  it('are not added without a row', () => {
    const add = vi.spyOn(window, 'addEventListener');
    expect(showFocusedInRow(null)).toBeUndefined();
    expect(add).not.toHaveBeenCalled();
  });

  it('are gone after unmount', () => {
    const add = vi.spyOn(window, 'addEventListener');
    const { row, button, unmount } = renderRow();
    const three = button('Three');
    const signals = add.mock.calls.map(([, , options]) => (options as AddEventListenerOptions).signal);
    expect(add.mock.calls.map(([type]) => type)).toEqual(
      expect.arrayContaining(['keydown', 'focusin', 'keyup', 'pointerdown', 'blur'])
    );
    expect(signals.map((signal) => signal?.aborted)).toEqual(signals.map(() => false));

    unmount();
    expect(signals.map((signal) => signal?.aborted)).toEqual(signals.map(() => true));

    // The old row, back in the page by hand: nothing moves it any more.
    document.body.append(row);
    tabTo(three);
    expect(three).toHaveFocus();
    expect(row.scrollLeft).toBe(0);
    row.remove();
  });
});
