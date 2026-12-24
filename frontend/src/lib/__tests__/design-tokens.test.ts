import { readdirSync, readFileSync } from 'node:fs';
import path from 'node:path';
import postcss, { type AtRule, type Rule } from 'postcss';
import tailwindcss from 'tailwindcss';
import resolveConfig from 'tailwindcss/resolveConfig';
import { describe, it, expect } from 'vitest';
import config from '../../../tailwind.config.js';

type Palette = Record<string, string>;

// What the pages get: the config merged into Tailwind's defaults.
const theme = resolveConfig(config).theme as unknown as {
  backgroundColor: Palette;
  textColor: Palette;
  borderColor: Palette;
  boxShadow: Palette;
  fontFamily: Record<string, string[]>;
  colors: Palette & { neutral: Palette };
};

const stylesheet = postcss.parse(
  readFileSync(path.join(__dirname, '../../app/globals.css'), 'utf8')
);

/** The declarations of a rule, with `!important` kept in the value. */
function declarations(rule: Rule): Palette {
  const found: Palette = {};
  rule.walkDecls((decl) => {
    found[decl.prop] = decl.important ? `${decl.value} !important` : decl.value;
  });
  return found;
}

function rulesFor(root: postcss.Container, selector: string): Rule[] {
  const found: Rule[] = [];
  root.walkRules((rule) => {
    if (rule.selector === selector) found.push(rule);
  });
  return found;
}

/** The CSS the installed Tailwind writes for these classes. */
async function compile(classes: string) {
  const result = await postcss([
    tailwindcss({ ...config, content: [{ raw: classes, extension: 'html' }] }),
  ]).process('@tailwind utilities;', { from: undefined });
  return result.root as postcss.Root;
}

function luminance(hex: string): number {
  const channels = /^#([0-9a-f]{2})([0-9a-f]{2})([0-9a-f]{2})$/i.exec(hex);
  if (!channels) throw new Error(`not a six-digit hex colour: ${hex}`);
  const [r, g, b] = channels.slice(1).map((channel) => {
    const value = parseInt(channel, 16) / 255;
    return value <= 0.04045 ? value / 12.92 : ((value + 0.055) / 1.055) ** 2.4;
  });
  return 0.2126 * r + 0.7152 * g + 0.0722 * b;
}

function contrast(a: string, b: string): number {
  const [light, dark] = [luminance(a), luminance(b)].sort((x, y) => y - x);
  return (light + 0.05) / (dark + 0.05);
}

describe('design tokens', () => {
  it('equal the design sheet', () => {
    expect(theme.backgroundColor).toMatchObject({
      base: '#0a0a0a',
      raised: '#171717',
      glass: 'rgba(10,10,10,0.78)',
      'accent-wash': 'rgba(37,99,235,0.14)',
      'gain-wash': 'rgba(34,197,94,0.12)',
      'loss-wash': 'rgba(239,68,68,0.12)',
    });
    expect(theme.textColor).toMatchObject({
      primary: '#ffffff',
      secondary: '#adaaaa',
      muted: '#767575',
    });
    expect(theme.borderColor).toMatchObject({
      ghost: 'rgba(255,255,255,0.08)',
      divider: 'rgba(255,255,255,0.05)',
    });
    expect(theme.boxShadow['accent-glow']).toBe('0 0 24px 0 rgba(37,99,235,0.15)');
    expect(theme.colors).toMatchObject({
      accent: '#2563eb',
      wait: '#fbbf24',
      gain: '#22c55e',
      loss: '#ef4444',
    });
    expect(theme.fontFamily.symbol).toEqual(['var(--font-symbol)', 'ui-monospace', 'monospace']);
  });

  it('move the three dark neutral steps onto the surfaces and leave the others', () => {
    expect(theme.colors.neutral).toMatchObject({
      50: '#fafafa',
      400: '#a3a3a3',
      600: '#525252',
      700: '#262626',
      800: theme.backgroundColor.raised,
      900: theme.backgroundColor.base,
      950: '#0a0a0a',
    });
  });

  it.each(['base', 'raised'])('are readable on %s', (surface) => {
    const background = theme.backgroundColor[surface];

    expect(contrast(theme.textColor.primary, background)).toBeGreaterThanOrEqual(4.5);
    expect(contrast(theme.textColor.secondary, background)).toBeGreaterThanOrEqual(4.5);
    // Icons, bars and the focus ring.
    expect(contrast(theme.colors.accent, background)).toBeGreaterThanOrEqual(3);
  });

  it('keep white readable on the accent', () => {
    expect(contrast('#ffffff', theme.colors.accent)).toBeGreaterThanOrEqual(4.5);
  });

  it('keep the surface and text names out of the shared colours', async () => {
    expect(theme.colors).not.toHaveProperty('base');
    expect(theme.colors).not.toHaveProperty('muted');

    // `text-base` is a font size on several pages and must not set a colour.
    const [rule] = rulesFor(await compile('text-base'), '.text-base');
    expect(declarations(rule)).toEqual({ 'font-size': '1rem', 'line-height': '1.5rem' });
  });
});

describe('focus ring', () => {
  const rules = rulesFor(stylesheet, ':focus-visible');

  it('is one rule: the accent, 2px away from the control', () => {
    expect(rules).toHaveLength(1);
    expect(declarations(rules[0])).toMatchObject({
      outline: `2px solid ${theme.colors.accent} !important`,
      'outline-offset': '2px !important',
    });
  });

  it("empties every shadow that Tailwind's own ring classes draw", async () => {
    const css = await compile('focus:ring-2 focus:ring-offset-2 focus:ring-blue-500');
    const [ring] = rulesFor(css, '.focus\\:ring-2:focus');
    const drawn = declarations(ring);
    const variables = Object.keys(drawn).filter((name) => name.endsWith('-shadow') && name.startsWith('--'));

    expect(variables).toEqual(['--tw-ring-offset-shadow', '--tw-ring-shadow']);
    for (const name of variables) {
      expect(drawn['box-shadow']).toContain(`var(${name})`);
      expect(declarations(rules[0])[name]).toBe('0 0 #0000 !important');
    }
  });
});

describe('reduced motion', () => {
  it('switches transitions off and leaves the loading spinners turning', () => {
    const blocks: AtRule[] = [];
    stylesheet.walkAtRules('media', (rule) => {
      if (rule.params === '(prefers-reduced-motion: reduce)') blocks.push(rule);
    });

    expect(blocks).toHaveLength(1);
    const [everything] = blocks[0].nodes as Rule[];
    expect(everything.selectors).toEqual(['*', '::before', '::after']);
    expect(declarations(everything)).toEqual({ transition: 'none !important' });
  });
});

describe('page height', () => {
  it('is the screen without the two bars, from one pair of variables', async () => {
    const [page] = rulesFor(await compile('min-h-page'), '.min-h-page');
    expect(declarations(page)).toEqual({
      'min-height': 'calc(100svh - var(--shell-top) - var(--shell-bottom))',
    });

    const [root, ...others] = rulesFor(stylesheet, ':root');
    expect(others).toHaveLength(0);
    expect(declarations(root)).toMatchObject({ '--shell-top': '4rem', '--shell-bottom': '0px' });
  });

  it('is written out by no page under the header', () => {
    const src = path.join(__dirname, '../..');
    const sources = readdirSync(src, { recursive: true, encoding: 'utf8' }).filter(
      (file) => /\.(tsx?|css)$/.test(file) && !file.includes('__tests__')
    );
    const holding = (text: string) =>
      sources.filter((file) => readFileSync(path.join(src, file), 'utf8').includes(text)).sort();

    expect(holding('100vh-4rem')).toEqual([]);
    // These two are shown without the header.
    expect(holding('min-h-screen')).toEqual(['app/global-error.tsx', 'app/login/page.tsx']);
  });
});

describe('an open dialog', () => {
  it('stops the page behind it from scrolling', () => {
    const [rule] = rulesFor(stylesheet, 'body:has(dialog[open])');
    expect(declarations(rule)).toEqual({ overflow: 'hidden' });
  });
});
