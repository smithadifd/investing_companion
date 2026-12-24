import { readFileSync } from 'node:fs';
import path from 'node:path';
import { describe, it, expect, vi } from 'vitest';
import { renderToStaticMarkup } from 'react-dom/server';
import RootLayout, { viewport } from '../layout';

vi.mock('next/font/google', () => ({
  Inter: () => ({ className: 'inter' }),
  JetBrains_Mono: ({ variable }: { variable: string }) => ({ variable: `sets${variable}` }),
}));
vi.mock('../providers', () => ({
  Providers: ({ children }: { children: React.ReactNode }) => <>{children}</>,
}));
vi.mock('@/components/layout/AppShell', () => ({
  AppShell: ({ children }: { children: React.ReactNode }) => <>{children}</>,
}));

describe('the app is dark only', () => {
  it('sends the html element with the class "dark" from the server', () => {
    const markup = renderToStaticMarkup(
      <RootLayout>
        <p>page</p>
      </RootLayout>
    );
    const html = new DOMParser().parseFromString(markup, 'text/html').documentElement;

    expect(html.getAttribute('class')).toBe('dark');
  });

  it('gives the body its surface, text colour and both typefaces', () => {
    const markup = renderToStaticMarkup(
      <RootLayout>
        <p>page</p>
      </RootLayout>
    );
    const { body } = new DOMParser().parseFromString(markup, 'text/html');

    expect([...body.classList]).toEqual(['inter', 'sets--font-symbol', 'bg-base', 'text-primary']);
  });

  it('tells the browser that the colour scheme and the page are dark', () => {
    expect(viewport).toEqual({ colorScheme: 'dark', themeColor: '#0a0a0a' });
  });

  it('declares a dark colour scheme on the root in the stylesheet', () => {
    const css = readFileSync(path.join(__dirname, '../globals.css'), 'utf8');

    expect(css).toMatch(/:root\s*\{[^}]*\bcolor-scheme:\s*dark\s*;/);
  });
});
