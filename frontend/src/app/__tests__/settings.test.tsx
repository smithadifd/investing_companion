import { describe, it, expect, vi } from 'vitest';
import { act, render, screen, within } from '@/test/utils';
import { layOutRow, showsWhole } from '@/test/scrollRow';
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

  it('leave room for the focus ring while they scroll sideways, and none beside the page', () => {
    render(<SettingsPage />);

    const tabs = screen.getByRole('button', { name: 'API Keys' }).closest('.overflow-x-auto');
    // jsdom draws nothing: this proves the classes, not the picture.
    expect(tabs).toHaveClass('px-1', 'pt-1', 'pb-2', '-mx-1', '-mt-1');
    expect(tabs).toHaveClass('md:overflow-x-visible', 'md:p-0', 'md:m-0');
    // Drawn inside, the accent would vanish on the blue tab.
    expect(tabs).not.toHaveClass('[--focus-offset:-2px]');
  });

  it('are wholly in view, ring included, when the keyboard reaches them', () => {
    render(<SettingsPage />);
    const row = screen
      .getByRole('button', { name: 'API Keys' })
      .closest<HTMLElement>('.overflow-x-auto')!;
    const tabs = within(row).getAllByRole('button');
    // The widths Chrome gives on a page 390px wide.
    layOutRow(row, 366, [115, 141, 103, 108, 112, 116]);
    expect(tabs).toHaveLength(6);
    expect(showsWhole(row, tabs[5])).toBe(false);

    for (const tab of [...tabs, ...tabs.toReversed()]) {
      act(() => tab.focus());
      expect(showsWhole(row, tab), tab.textContent ?? '').toBe(true);
    }
  });
});
