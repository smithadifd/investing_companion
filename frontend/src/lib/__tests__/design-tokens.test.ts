import { readdirSync, readFileSync } from 'node:fs';
import path from 'node:path';
import postcss, { type AtRule, type Rule } from 'postcss';
import tailwindcss from 'tailwindcss';
import ts from 'typescript';
import { describe, it, expect } from 'vitest';
import config from '../../../tailwind.config.js';
import { colourOf, contrast, theme, type Palette } from '../../test/colours';

const SRC = path.join(__dirname, '../..');

const stylesheet = postcss.parse(readFileSync(path.join(SRC, 'app/globals.css'), 'utf8'));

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

/** The words of every string in a piece of code, whatever its quotes and lines. */
function wordsIn(node: ts.Node): string[] {
  const isText = ts.isStringLiteralLike(node) || ts.isTemplateHead(node) || ts.isTemplateMiddleOrTemplateTail(node);
  const words = isText ? node.text.split(/\s+/).filter(Boolean) : [];
  ts.forEachChild(node, (child) => void words.push(...wordsIn(child)));
  return words;
}

type Track = { place: string; classes: string };

/**
 * The tracks behind groups of buttons in a file: every class list with the 4px
 * padding and the 4px gap that such a track has. A class list is a whole
 * `className`, or a string that stands elsewhere, such as in a constant.
 */
function tracksIn(file: string, code: string): Track[] {
  const source = ts.createSourceFile(file, code, ts.ScriptTarget.Latest, true, ts.ScriptKind.TSX);
  const found: Track[] = [];
  const visit = (node: ts.Node): void => {
    const isClassName = ts.isJsxAttribute(node) && node.name.getText() === 'className';
    if (!isClassName && !ts.isStringLiteralLike(node) && !ts.isTemplateExpression(node)) {
      ts.forEachChild(node, visit);
      return;
    }
    const names = wordsIn(node);
    if (['flex', 'gap-1', 'p-1'].every((name) => names.includes(name))) {
      const { line } = source.getLineAndCharacterOfPosition(node.getStart());
      found.push({ place: `${file}:${line + 1}`, classes: names.join(' ') });
    }
  };
  visit(source);
  return found;
}

function buttonTracks(): Track[] {
  const files = readdirSync(SRC, { recursive: true, encoding: 'utf8' }).filter(
    (file) => file.endsWith('.tsx') && !file.includes('__tests__')
  );
  return files
    .sort()
    .flatMap((file) => tracksIn(file, readFileSync(path.join(SRC, file), 'utf8')));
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

  it('is one rule: the accent, with an offset that a list can set', () => {
    expect(rules).toHaveLength(1);
    expect(declarations(rules[0])).toMatchObject({
      outline: `2px solid ${theme.colors.accent} !important`,
      'outline-offset': expect.stringMatching(/^var\(--focus-offset, .+\) !important$/),
    });
  });

  it('is 2px away from the control where nothing sets the offset', () => {
    const offset = declarations(rules[0])['outline-offset'];
    expect(/, (.+)\) !important$/.exec(offset)?.[1]).toBe('2px');

    const set: string[] = [];
    stylesheet.walkDecls('--focus-offset', (decl) => void set.push(decl.value));
    expect(set).toEqual([]);
  });

  it('takes the offset from the class that lists use', async () => {
    const set: string[] = [];
    (await compile('[--focus-offset:-2px]')).walkDecls((decl) => {
      set.push(`${decl.prop}: ${decl.value}`);
    });
    expect(set).toEqual(['--focus-offset: -2px']);
  });

  const tracks = buttonTracks();

  it('has every group of buttons to check', () => {
    // As many as there are today. Lower it only when a group is really gone.
    expect(tracks.length, tracks.map(({ place }) => place).join(', ')).toBeGreaterThanOrEqual(8);
  });

  it.each([
    ['double quotes', '<div className="flex gap-1 p-1 dark:bg-base" />'],
    ['single quotes', "<div className={'flex gap-1 p-1 dark:bg-base'} />"],
    ['a template string', '<div className={`flex gap-1 p-1 dark:bg-base`} />'],
    ['a template string with a part put in', '<div className={`flex gap-1 ${wide ? "p-1" : ""} dark:bg-base`} />'],
    ['more than one line', '<div\n  className="flex gap-1\n    p-1 dark:bg-base"\n/>'],
    ['a constant', "const TRACK = 'flex gap-1 p-1 dark:bg-base';"],
  ])('finds a group whose classes are written with %s', (_, code) => {
    const found = tracksIn('Example.tsx', code);
    expect(found).toHaveLength(1);
    expect(colourOf('bg', found[0].classes)).toBe(theme.backgroundColor.base);
  });

  it.each(tracks)('is seen on the track of the buttons at $place', ({ classes }) => {
    const track = colourOf('bg', classes);
    expect(track).toBeDefined();
    expect(contrast(theme.colors.accent, track as string)).toBeGreaterThanOrEqual(3);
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
    expect(declarations(root)).toMatchObject({
      // The header's 64px and its border.
      '--shell-top': 'calc(4rem + 1px)',
      '--shell-bottom': '0px',
    });
  });

  it('is written out by no page under the header', () => {
    const sources = readdirSync(SRC, { recursive: true, encoding: 'utf8' }).filter(
      (file) => /\.(tsx?|css)$/.test(file) && !file.includes('__tests__')
    );
    const holding = (text: string) =>
      sources.filter((file) => readFileSync(path.join(SRC, file), 'utf8').includes(text)).sort();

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
