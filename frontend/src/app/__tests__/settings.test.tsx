import { describe, it, expect, vi } from 'vitest';
import { render, screen } from '@/test/utils';
import SettingsPage from '../settings/page';

vi.mock('next/navigation', () => ({ useRouter: () => ({ push: vi.fn() }) }));
vi.mock('@/lib/contexts/AuthContext', () => ({
  useAuth: () => ({
    user: { email: 'person@example.com' },
    isAuthenticated: true,
    isLoading: false,
    logout: vi.fn(),
  }),
}));
vi.mock('@/lib/hooks/useAuth', () => ({
  useAppSettings: () => ({ data: undefined, isLoading: false }),
  useUpdateAppSettings: () => ({ mutateAsync: vi.fn(), isPending: false }),
  useChangePassword: () => ({ mutateAsync: vi.fn(), isPending: false }),
  useSessions: () => ({ data: [] }),
  useLogoutAll: () => ({ mutateAsync: vi.fn(), isPending: false }),
}));
vi.mock('@/lib/hooks/useSchwab', () => ({
  useSchwabStatus: () => ({ data: undefined }),
  useConnectSchwab: () => ({ mutateAsync: vi.fn(), isPending: false }),
  useDisconnectSchwab: () => ({ mutateAsync: vi.fn(), isPending: false }),
}));
vi.mock('@/lib/hooks/useExport', () => ({
  useContextPackMarkdown: () => ({ mutateAsync: vi.fn(), isPending: false }),
  usePublishContextPack: () => ({ mutateAsync: vi.fn(), isPending: false }),
  useOutboxStatus: () => ({ data: undefined }),
}));

describe('settings tabs', () => {
  it('has no Appearance tab, and opens on API Keys', () => {
    render(<SettingsPage />);

    expect(screen.queryByRole('button', { name: 'Appearance' })).not.toBeInTheDocument();
    const tabs = screen.getByRole('button', { name: 'API Keys' }).parentElement;
    expect(tabs?.firstElementChild).toHaveTextContent('API Keys');
    expect(screen.getByRole('heading', { level: 2, name: 'API Keys' })).toBeInTheDocument();
  });
});
