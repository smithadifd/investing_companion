import { beforeEach, describe, it, expect, vi } from 'vitest';
import { fireEvent, render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';

const state = vi.hoisted(() => ({
  pathname: '/market',
  auth: { isAuthenticated: true, isLoading: false },
  search: {} as { data?: unknown[]; isLoading?: boolean; isError?: boolean },
  navigate: vi.fn(),
}));

vi.mock('next/navigation', () => ({
  usePathname: () => state.pathname,
  useRouter: () => ({ push: state.navigate }),
}));
vi.mock('@/lib/contexts/AuthContext', () => ({
  useAuth: () => ({ user: { email: 'reader@example.com' }, logout: vi.fn(), ...state.auth }),
}));
vi.mock('@/lib/hooks/useDebounce', () => ({
  useDebounce: (value: string) => value,
}));
vi.mock('@/lib/hooks/useEquity', () => ({
  useEquitySearch: (query: string, enabled: boolean) => ({
    data: undefined,
    isLoading: false,
    isError: false,
    ...(enabled && query ? state.search : {}),
  }),
}));

import { AppShell } from '../AppShell';

const FOUND = {
  data: [
    { symbol: 'AAPL', name: 'Apple Inc.', exchange: 'NASDAQ' },
    { symbol: 'AMD', name: 'Advanced Micro Devices', exchange: 'NASDAQ' },
  ],
};

const shell = (
  <AppShell>
    <button>On the page</button>
  </AppShell>
);

// A closed dialog is hidden, so these see it only while it is open.
const openDialog = () => screen.queryByRole('dialog', { name: 'Search symbols' });
const input = () => screen.getByRole('combobox', { name: 'Search for a stock symbol' });
const searchButton = () => screen.getByRole('button', { name: 'Search' });
const mounted = () => document.querySelectorAll('dialog');

beforeEach(() => {
  state.pathname = '/market';
  state.auth = { isAuthenticated: true, isLoading: false };
  state.search = FOUND;
  state.navigate.mockReset();
});

describe('opening the search', () => {
  it('is closed at first, and there is one dialog', () => {
    render(shell);
    expect(openDialog()).not.toBeInTheDocument();
    expect(mounted()).toHaveLength(1);
  });

  it.each([
    ['Cmd+K', { metaKey: true }],
    ['Ctrl+K', { ctrlKey: true }],
  ])('works with %s and puts the focus in the field', (_name, modifier) => {
    render(shell);
    // Not prevented would be `true`: the browser has its own use for the shortcut.
    expect(fireEvent.keyDown(document.body, { key: 'k', ...modifier })).toBe(false);

    expect(openDialog()).toBeInTheDocument();
    expect(input()).toHaveFocus();
  });

  it('leaves a plain k alone', () => {
    render(shell);
    expect(fireEvent.keyDown(document.body, { key: 'k' })).toBe(true);
    expect(openDialog()).not.toBeInTheDocument();
  });

  it('works with the Search button and puts the focus in the field', () => {
    render(shell);
    fireEvent.click(searchButton());

    // No waiting: a phone shows its keyboard only for a focus set within the tap.
    expect(openDialog()).toBeInTheDocument();
    expect(input()).toHaveFocus();
  });

  it('changes nothing when it is already open', async () => {
    const user = userEvent.setup();
    render(shell);
    await user.click(searchButton());
    await user.keyboard('AA');
    await user.keyboard('{Meta>}k{/Meta}');

    expect(openDialog()).toBeInTheDocument();
    expect(mounted()).toHaveLength(1);
    expect(input()).toHaveValue('AA');
    expect(input()).toHaveFocus();

    // The button is still what the focus goes back to, not the field.
    await user.keyboard('{Escape}');
    expect(searchButton()).toHaveFocus();
  });
});

describe('who gets a search', () => {
  it.each([
    ['on the login page', '/login', { isAuthenticated: true, isLoading: false }],
    ['signed out', '/market', { isAuthenticated: false, isLoading: false }],
    ['while sign-in is unknown', '/market', { isAuthenticated: false, isLoading: true }],
    ['while sign-in is being checked again', '/market', { isAuthenticated: true, isLoading: true }],
  ])('nobody %s', (_name, pathname, auth) => {
    state.pathname = pathname;
    state.auth = auth;
    render(shell);

    expect(mounted()).toHaveLength(0);
    expect(screen.queryByRole('button', { name: 'Search' })).not.toBeInTheDocument();
    // The shortcut stays the browser's.
    expect(fireEvent.keyDown(document.body, { key: 'k', metaKey: true })).toBe(true);
  });
});

describe('choosing a result', () => {
  it('goes to its page and closes with a click', async () => {
    const user = userEvent.setup();
    render(shell);
    await user.click(searchButton());
    await user.keyboard('A');
    await user.click(screen.getByRole('option', { name: /AMD/ }));

    expect(state.navigate.mock.calls).toEqual([['/equity/AMD']]);
    expect(openDialog()).not.toBeInTheDocument();
    expect(searchButton()).toHaveFocus();
  });

  it('goes to its page and closes with the arrow keys and Enter', async () => {
    const user = userEvent.setup();
    render(shell);
    await user.click(searchButton());
    await user.keyboard('A{ArrowDown}{ArrowDown}{Enter}');

    expect(state.navigate.mock.calls).toEqual([['/equity/AMD']]);
    expect(openDialog()).not.toBeInTheDocument();
  });
});

describe('the arrow keys', () => {
  it('bring the highlighted result into view and wrap around', async () => {
    const seen: string[] = [];
    const scroll = vi
      .spyOn(Element.prototype, 'scrollIntoView')
      .mockImplementation(function (this: Element) {
        seen.push(this.id);
      });
    const user = userEvent.setup();
    render(shell);
    await user.click(searchButton());
    await user.keyboard('A{ArrowDown}{ArrowDown}{ArrowDown}{ArrowUp}');
    scroll.mockRestore();

    const [first, second] = screen.getAllByRole('option').map((option) => option.id);
    expect(seen).toEqual([first, second, first, second]);
    expect(input()).toHaveAttribute('aria-activedescendant', second);
  });
});

describe('closing the search', () => {
  it('works with Escape, and the focus goes back to the Search button', async () => {
    const user = userEvent.setup();
    render(shell);
    await user.click(searchButton());
    await user.keyboard('{Escape}');

    expect(openDialog()).not.toBeInTheDocument();
    expect(searchButton()).toHaveFocus();
  });

  it('gives the focus back to an element of the page', async () => {
    const user = userEvent.setup();
    render(shell);
    const onPage = screen.getByRole('button', { name: 'On the page' });
    onPage.focus();
    await user.keyboard('{Control>}k{/Control}');
    expect(input()).toHaveFocus();
    await user.click(screen.getByRole('button', { name: 'Close search' }));

    expect(openDialog()).not.toBeInTheDocument();
    expect(onPage).toHaveFocus();
  });

  it('does not mind that the element is gone', async () => {
    const user = userEvent.setup();
    const { rerender } = render(shell);
    const onPage = screen.getByRole('button', { name: 'On the page' });
    const focus = vi.spyOn(onPage, 'focus');
    onPage.focus();
    focus.mockClear();
    await user.keyboard('{Meta>}k{/Meta}');
    rerender(<AppShell>Something else</AppShell>);
    await user.keyboard('{Escape}');

    expect(openDialog()).not.toBeInTheDocument();
    expect(focus).not.toHaveBeenCalled();
  });

  it('works with a click on the backdrop, not with one inside', async () => {
    const user = userEvent.setup();
    render(shell);
    await user.click(searchButton());
    await user.click(input());
    expect(openDialog()).toBeInTheDocument();

    // The browser reports a click on the backdrop as one on the dialog itself.
    await user.click(mounted()[0]);
    expect(openDialog()).not.toBeInTheDocument();
    expect(searchButton()).toHaveFocus();
  });

  it('is not caused by a press inside that ends on the backdrop', () => {
    render(shell);
    fireEvent.click(searchButton());
    fireEvent.mouseDown(input());
    fireEvent.mouseUp(mounted()[0]);
    fireEvent.click(mounted()[0]);

    expect(openDialog()).toBeInTheDocument();
  });

  it('follows a change of page, and leaves the focus alone', async () => {
    const user = userEvent.setup();
    const { rerender } = render(shell);
    await user.click(searchButton());
    const focus = vi.spyOn(searchButton(), 'focus');
    state.pathname = '/news';
    rerender(
      <AppShell>
        <button>On the page</button>
      </AppShell>
    );

    expect(openDialog()).not.toBeInTheDocument();
    expect(mounted()).toHaveLength(1);
    expect(focus).not.toHaveBeenCalled();
  });

  it('empties the field for the next time', async () => {
    const user = userEvent.setup();
    render(shell);
    await user.click(searchButton());
    await user.keyboard('AA{Escape}');
    await user.click(searchButton());

    expect(input()).toHaveValue('');
    expect(input()).toHaveFocus();
    expect(screen.queryByRole('listbox')).not.toBeInTheDocument();
  });
});

describe('a search without a result', () => {
  it('says that nothing was found and goes nowhere', async () => {
    state.search = { data: [] };
    const user = userEvent.setup();
    render(shell);
    await user.click(searchButton());
    await user.keyboard('ZZZ{Enter}');

    expect(screen.getByRole('status')).toHaveTextContent('No results found for "ZZZ"');
    expect(state.navigate).not.toHaveBeenCalled();
    expect(openDialog()).toBeInTheDocument();
  });

  // A failed refresh keeps the older answer, so all three can come with the error.
  it.each([
    ['no answer', undefined],
    ['an older empty answer', []],
    ['older results', FOUND.data],
  ])('says that the search failed and goes nowhere, with %s', async (_name, data) => {
    state.search = { data, isError: true };
    const user = userEvent.setup();
    render(shell);
    await user.click(searchButton());
    await user.keyboard('AA{Enter}');

    expect(screen.getByRole('status')).toHaveTextContent('Search failed. Try again.');
    expect(screen.queryByText(/No results/)).not.toBeInTheDocument();
    expect(screen.queryByRole('listbox')).not.toBeInTheDocument();
    expect(state.navigate).not.toHaveBeenCalled();
    expect(openDialog()).toBeInTheDocument();
  });
});
