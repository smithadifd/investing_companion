import { afterEach, describe, it, expect, vi } from 'vitest';
import { fireEvent, render, screen, within } from '@testing-library/react';
import { colourOf, contrast, shownColour, theme } from '../../../test/colours';
import { Header } from '../Header';

vi.mock('next/navigation', () => ({
  usePathname: () => '/',
  useRouter: () => ({ push: vi.fn() }),
}));
vi.mock('@/lib/contexts/AuthContext', () => ({
  useAuth: () => ({
    user: { email: 'reader@example.com' },
    isAuthenticated: true,
    isLoading: false,
    logout: vi.fn(),
  }),
}));
const search = vi.hoisted(() => ({
  results: undefined as { symbol: string; name: string; exchange: string }[] | undefined,
}));
vi.mock('@/lib/hooks/useEquity', () => ({
  useEquitySearch: () => ({ data: search.results, isLoading: false }),
}));

const MARK = 'svg[aria-hidden="true"] > path[fill="#2563eb"]';

describe('the home link of the header', () => {
  it('shows the mark and keeps its name where the words are hidden', () => {
    render(<Header />);
    const home = screen.getByRole('link', { name: 'Investing Companion' });

    expect(home).toHaveAttribute('href', '/');
    // jsdom applies no Tailwind, so the hidden words would still name the link here.
    expect(home).toHaveAttribute('aria-label', 'Investing Companion');
    expect(home.querySelector(MARK)).toBeInTheDocument();
    expect(home.querySelectorAll('svg')).toHaveLength(1);
  });

  it('shows the mark in the slide-out menu too', () => {
    render(<Header />);
    const inHeader = within(screen.getByRole('banner')).getByRole('link', {
      name: 'Investing Companion',
    });

    fireEvent.click(screen.getByRole('button', { name: 'Open menu' }));
    const inMenu = screen
      .getAllByRole('link', { name: 'Investing Companion' })
      .filter((link) => link !== inHeader);

    expect(inMenu).toHaveLength(1);
    expect(inMenu[0].querySelector(MARK)).toBeInTheDocument();
    expect(inMenu[0].querySelectorAll('svg')).toHaveLength(1);
  });
});

describe('the button that closes the search of the header', () => {
  it('draws its focus ring inside it, on the page colour', () => {
    render(<Header />);
    fireEvent.click(screen.getByRole('button', { name: /search/i }));
    const field = screen.getByPlaceholderText('Search symbols...');
    const button = field.nextElementSibling as HTMLElement;
    const focused = button.className
      .split(/\s+/)
      .filter((name) => name.startsWith('focus-visible:'))
      .map((name) => name.replace('focus-visible:', ''))
      .join(' ');

    // jsdom draws nothing: this proves the classes, not the picture.
    expect(button.tagName).toBe('BUTTON');
    expect(button).toHaveClass('[--focus-offset:-2px]');
    const fill = colourOf('bg', focused);
    expect(fill).toBeDefined();
    expect(contrast(theme.colors.accent, fill as string)).toBeGreaterThanOrEqual(3);
    // Without focus the button has no fill, and the field behind it is too light for the ring.
    expect(colourOf('bg', button.className)).toBeUndefined();
    expect(contrast(theme.colors.accent, shownColour('bg', field))).toBeLessThan(3);
  });
});

describe('the search results of the header', () => {
  afterEach(() => {
    search.results = undefined;
  });

  function renderResult() {
    search.results = [{ symbol: 'AAPL', name: 'Apple Inc.', exchange: 'NASDAQ' }];
    render(<Header />);
    fireEvent.click(screen.getByRole('button', { name: /search/i }));
    fireEvent.change(screen.getByPlaceholderText('Search symbols...'), {
      target: { value: 'AAPL' },
    });
    return screen.getByRole('button', { name: /Apple Inc\./ });
  }

  it('draw the focus ring inside their rows, because the list cuts off what is outside', () => {
    const row = renderResult();
    // jsdom draws nothing: this proves the class, not the picture.
    expect(row.closest('.overflow-auto')).toHaveClass('[--focus-offset:-2px]');
  });

  it('keep the ring visible under the mouse, and still show where the mouse is', () => {
    const row = renderResult();
    const underMouse = row.className
      .split(/\s+/)
      .filter((name) => name.includes('hover:'))
      .map((name) => name.replace('hover:', ''))
      .join(' ');

    const fill = colourOf('bg', underMouse);
    expect(fill).toBeDefined();
    expect(contrast(theme.colors.accent, fill as string)).toBeGreaterThanOrEqual(3);
    expect(fill).not.toBe(shownColour('bg', row));
  });
});
