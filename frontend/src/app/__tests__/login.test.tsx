import { describe, it, expect, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import LoginPage from '../login/page';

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
});
