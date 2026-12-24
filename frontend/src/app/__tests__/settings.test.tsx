import { describe, it, expect, vi } from 'vitest';
import { act, render, screen, userEvent, within } from '@/test/utils';
import { buttonAt, layOutRow, leaveWindow, returnToWindow, showsWhole } from '@/test/scrollRow';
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

  it('are wholly in view, ring included, when the keyboard reaches them', async () => {
    render(<SettingsPage />);
    const row = screen
      .getByRole('button', { name: 'API Keys' })
      .closest<HTMLElement>('.overflow-x-auto')!;
    const tabs = within(row).getAllByRole('button');
    // The widths Chrome gives on a page 390px wide.
    layOutRow(row, 366, [115, 141, 103, 108, 112, 116]);
    expect(tabs).toHaveLength(6);
    expect(showsWhole(row, tabs[5])).toBe(false);

    const user = userEvent.setup();
    act(() => tabs[0].focus());
    for (const item of tabs.slice(1)) {
      await user.tab();
      expect(item).toHaveFocus();
      expect(showsWhole(row, item), item.textContent ?? '').toBe(true);
    }
    for (const item of tabs.toReversed().slice(1)) {
      await user.tab({ shift: true });
      expect(item).toHaveFocus();
      expect(showsWhole(row, item), item.textContent ?? '').toBe(true);
    }
  });

  it.each([
    ['released', '{Tab}'],
    ['never released in the page', '{Tab>}'],
  ])('stay under the pointer when a click returns to the window, the Tab key %s', async (_, tab) => {
    render(<SettingsPage />);
    const row = screen
      .getByRole('button', { name: 'API Keys' })
      .closest<HTMLElement>('.overflow-x-auto')!;
    const tabs = within(row).getAllByRole('button');
    layOutRow(row, 366, [115, 141, 103, 108, 112, 116]);
    const user = userEvent.setup();
    for (let i = 0; i < 20 && document.activeElement !== tabs[0]; i++) await user.keyboard(tab);
    expect(tabs[0]).toHaveFocus();

    // Scrolled to the end, with the pointer on the last button but one.
    row.scrollLeft = 377;
    const box = tabs[4].getBoundingClientRect();
    const pointer = box.left + box.width / 2;
    leaveWindow();
    returnToWindow(tabs[0]);
    expect(tabs[0].matches(':focus-visible')).toBe(true);
    await user.click(buttonAt(row, pointer));

    const selected = tabs.filter((item) => item.classList.contains('bg-blue-500'));
    expect(selected.map((item) => item.textContent)).toEqual([tabs[4].textContent]);
    expect(row.scrollLeft).toBe(377);
  });
});
