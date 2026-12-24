/** @type {import('tailwindcss').Config} */
export default {
  content: [
    './src/pages/**/*.{js,ts,jsx,tsx,mdx}',
    './src/components/**/*.{js,ts,jsx,tsx,mdx}',
    './src/app/**/*.{js,ts,jsx,tsx,mdx}',
  ],
  darkMode: 'class',
  theme: {
    extend: {
      // The tokens of docs/brand/design-sheet.md. Surface and text names stay under
      // their own keys: `colors.base` would make the font-size class `text-base`
      // paint text near-black, and `colors.muted` would switch on `bg-muted`.
      backgroundColor: {
        base: '#0a0a0a',
        raised: '#171717',
        // Always together with `backdrop-blur-[20px]`.
        glass: 'rgba(10,10,10,0.78)',
        'accent-wash': 'rgba(37,99,235,0.14)',
        'gain-wash': 'rgba(34,197,94,0.12)',
        'loss-wash': 'rgba(239,68,68,0.12)',
      },
      textColor: {
        primary: '#ffffff',
        secondary: '#adaaaa',
        // Axis labels and captions one can lose; too faint for text that must be read.
        muted: '#767575',
      },
      borderColor: {
        ghost: 'rgba(255,255,255,0.08)',
        divider: 'rgba(255,255,255,0.05)',
      },
      boxShadow: {
        'accent-glow': '0 0 24px 0 rgba(37,99,235,0.15)',
      },
      minHeight: {
        // A page fills the screen between the bars; `globals.css` holds their heights.
        page: 'calc(100svh - var(--shell-top) - var(--shell-bottom))',
      },
      fontFamily: {
        // Ticker symbols only. `font-mono` keeps its meaning for other values.
        symbol: ['var(--font-symbol)', 'ui-monospace', 'monospace'],
      },
      colors: {
        accent: '#2563eb',
        wait: '#fbbf24',
        gain: '#22c55e',
        loss: '#ef4444',
        // A bridge: pages still use 900 as page, 800 as card and 700 as border, so
        // these three steps are moved onto the sheet's surfaces. New code uses the
        // named tokens; this goes once the pages do too.
        neutral: {
          700: '#262626',
          800: '#171717',
          900: '#0a0a0a',
        },
      },
      screens: {
        'xs': '475px',
      },
    },
  },
  plugins: [],
}
