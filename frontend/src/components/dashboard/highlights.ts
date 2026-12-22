import type { Quote, WatchlistItem } from '@/lib/api/types';
import { toNumber } from '@/lib/utils/format';

const MAX_HIGHLIGHTS = 6;

export interface Highlight {
  symbol: string;
  name: string;
  quote: Quote;
  inZone: boolean;
  /** Day move in percent; null when the quote cannot say. */
  move: number | null;
}

/**
 * The quote's day move. Providers send a change of 0 when they have no previous
 * close to measure from, and that is unknown rather than flat.
 */
function dayMove(quote: Quote): number | null {
  const move = toNumber(quote.change_percent);
  return move === 0 && toNumber(quote.previous_close) === null ? null : move;
}

function byMove(a: Highlight, b: Highlight): number {
  const size = (h: Highlight) => (h.move === null ? -1 : Math.abs(h.move));
  return size(b) - size(a) || a.symbol.localeCompare(b.symbol);
}

/**
 * What the home page shows from the watchlists: every name inside an entry
 * zone, then the biggest day moves up to six rows. Zone status is the
 * backend's. A symbol on several lists is one row, and it is in its zone if
 * any of its entries is.
 */
export function selectHighlights(items: WatchlistItem[]): Highlight[] {
  const bySymbol = new Map<string, Highlight>();
  for (const { equity, quote, zone_statuses } of items) {
    if (!quote) continue;
    const inZone = zone_statuses.some((zone) => zone.status === 'in_zone');
    const seen = bySymbol.get(equity.symbol);
    if (seen) {
      seen.inZone = seen.inZone || inZone;
    } else {
      bySymbol.set(equity.symbol, {
        symbol: equity.symbol,
        name: equity.name,
        quote,
        inZone,
        move: dayMove(quote),
      });
    }
  }

  const all = [...bySymbol.values()].sort(byMove);
  const zoned = all.filter((h) => h.inZone);
  const movers = all.filter((h) => !h.inZone && h.move !== null);
  return [...zoned, ...movers.slice(0, Math.max(0, MAX_HIGHLIGHTS - zoned.length))];
}
