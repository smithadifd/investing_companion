import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { act, render, screen } from '@testing-library/react';
import { Providers } from '../providers';

describe('a browser that stored the light theme', () => {
  beforeEach(() => {
    localStorage.setItem('theme', 'light');
    // The system prefers light as well.
    vi.stubGlobal(
      'matchMedia',
      vi.fn((query: string) => ({
        matches: query.includes('light'),
        media: query,
        addListener: vi.fn(),
        removeListener: vi.fn(),
        addEventListener: vi.fn(),
        removeEventListener: vi.fn(),
      }))
    );
    document.documentElement.className = 'dark';
    document.documentElement.removeAttribute('style');
  });

  afterEach(() => {
    localStorage.clear();
    vi.unstubAllGlobals();
    vi.restoreAllMocks();
  });

  it('stays dark once the providers are mounted, without an error', async () => {
    const consoleError = vi.spyOn(console, 'error');

    render(
      <Providers>
        <p>page</p>
      </Providers>
    );
    await act(async () => {});

    expect(screen.getByText('page')).toBeInTheDocument();
    expect(document.documentElement.getAttribute('class')).toBe('dark');
    expect(document.documentElement.style.colorScheme).toBe('');
    expect(consoleError).not.toHaveBeenCalled();
    // The stored choice is left alone, so that a rollback finds it again.
    expect(localStorage.getItem('theme')).toBe('light');
  });
});
