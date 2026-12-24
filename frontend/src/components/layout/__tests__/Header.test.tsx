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
vi.mock('@/lib/hooks/useEquity', () => ({
  useEquitySearch: () => ({ data: undefined, isLoading: false }),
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
