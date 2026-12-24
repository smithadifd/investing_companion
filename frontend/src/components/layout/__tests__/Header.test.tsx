import { describe, it, expect, vi } from 'vitest';
import { fireEvent, render, screen, within } from '@testing-library/react';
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

describe('the Search button of the header', () => {
  it('has a name where its word is hidden, and asks its owner to open the search', () => {
    const onSearch = vi.fn();
    render(<Header onSearch={onSearch} />);
    const button = screen.getByRole('button', { name: 'Search' });

    // jsdom applies no Tailwind, so the hidden word would still name the button here.
    expect(button).toHaveAttribute('aria-label', 'Search');
    fireEvent.click(button);
    expect(onSearch).toHaveBeenCalledTimes(1);
  });

  it('is not there without a search to open', () => {
    render(<Header />);
    expect(screen.queryByRole('button', { name: 'Search' })).not.toBeInTheDocument();
  });
});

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
