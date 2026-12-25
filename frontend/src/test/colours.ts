import resolveConfig from 'tailwindcss/resolveConfig';
import config from '../../tailwind.config.js';

export type Palette = Record<string, string>;

/** What the pages get: the config merged into Tailwind's defaults. */
export const theme = resolveConfig(config).theme as unknown as {
  backgroundColor: Palette;
  textColor: Palette;
  borderColor: Palette;
  boxShadow: Palette;
  fontFamily: Record<string, string[]>;
  fontSize: Record<string, unknown>;
  colors: Palette & { neutral: Palette };
};

function luminance(hex: string): number {
  const full = hex.replace(/^#([0-9a-f])([0-9a-f])([0-9a-f])$/i, '#$1$1$2$2$3$3');
  const channels = /^#([0-9a-f]{2})([0-9a-f]{2})([0-9a-f]{2})$/i.exec(full);
  if (!channels) throw new Error(`not a hex colour: ${hex}`);
  const [r, g, b] = channels.slice(1).map((channel) => {
    const value = parseInt(channel, 16) / 255;
    return value <= 0.04045 ? value / 12.92 : ((value + 0.055) / 1.055) ** 2.4;
  });
  return 0.2126 * r + 0.7152 * g + 0.0722 * b;
}

export function contrast(a: string, b: string): number {
  const [light, dark] = [luminance(a), luminance(b)].sort((x, y) => y - x);
  return (light + 0.05) / (dark + 0.05);
}

const PALETTES = { bg: theme.backgroundColor, text: theme.textColor };
const ALIGNMENTS = ['left', 'center', 'right', 'justify', 'start', 'end'];

function lookUp(prefix: 'bg' | 'text', name: string): string {
  const palette = PALETTES[prefix] as Record<string, string | Palette>;
  const dash = name.lastIndexOf('-');
  const group = palette[name.slice(0, dash)];
  const colour = palette[name] ?? (typeof group === 'object' ? group[name.slice(dash + 1)] : '');
  if (typeof colour !== 'string' || !colour) throw new Error(`no colour for ${prefix}-${name}`);
  return colour;
}

/**
 * The colour that a class list gives, or undefined when it names none. The app is
 * always dark, so a `dark:` class wins over the plain one. A class that is not in
 * the token table, or that is see-through, is an error and not a missing colour.
 */
export function colourOf(prefix: 'bg' | 'text', classes: string): string | undefined {
  const names = classes.split(/\s+/);
  for (const start of [`dark:${prefix}-`, `${prefix}-`]) {
    const found = names
      .filter((name) => name.startsWith(start))
      .map((name) => name.slice(start.length))
      .filter((name) => prefix === 'bg' || !(name in theme.fontSize || ALIGNMENTS.includes(name)))
      .map((name) => lookUp(prefix, name));
    if (found.length > 1) throw new Error(`more than one ${prefix} colour in: ${classes}`);
    if (found.length === 1) return found[0];
  }
  return undefined;
}

/** The colour an element shows: its own, or that of the nearest element around it. */
export function shownColour(prefix: 'bg' | 'text', element: Element): string {
  for (let at: Element | null = element; at; at = at.parentElement) {
    const colour = colourOf(prefix, at.getAttribute('class') ?? '');
    if (colour) return colour;
  }
  throw new Error(`no ${prefix} colour on or around the element`);
}
