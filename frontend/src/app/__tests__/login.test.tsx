import { describe, it, expect, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import LoginPage from '../login/page';
import { colourOf, contrast, shownColour, theme } from '../../test/colours';

vi.mock('next/navigation', () => ({ useRouter: () => ({ push: vi.fn() }) }));
vi.mock('@/lib/contexts/AuthContext', () => ({
  useAuth: () => ({ login: vi.fn(), isAuthenticated: false, isLoading: false }),
}));
vi.mock('@/lib/hooks/useAuth', () => ({
  useRegistrationStatus: () => ({ data: { enabled: false } }),
}));

describe('login page', () => {
  it('shows the mark beside the name of the app', () => {
    render(<LoginPage />);
    const logo = screen.getByText('Investing Companion').parentElement;

    expect(logo?.querySelector('svg[aria-hidden="true"] > path[fill="#2563eb"]')).toBeInTheDocument();
    expect(logo?.querySelectorAll('svg')).toHaveLength(1);
  });

  it('draws the focus ring of the password button inside it, on the page colour', () => {
    render(<LoginPage />);
    const field = screen.getByLabelText('Password');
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

  it('makes room for the ring around the eye without moving it', () => {
    render(<LoginPage />);
    const button = screen.getByLabelText('Password').nextElementSibling;

    // 2px of padding, taken off the 12px from the edge of the field.
    expect(button).toHaveClass('right-3', 'focus-visible:right-2.5', 'focus-visible:p-0.5');
  });
});
