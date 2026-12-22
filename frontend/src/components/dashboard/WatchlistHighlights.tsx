'use client';

import { useAllWatchlistItems } from '@/lib/hooks/useWatchlist';
import { formatCurrency } from '@/lib/utils/format';
import { selectHighlights } from './highlights';
import { DayChange, PulseCard, PulseMessage, PulseNote, PulseRow } from './PulseRow';

function lists(count: number): string {
  return `${count} ${count === 1 ? 'watchlist' : 'watchlists'}`;
}

/** Names inside an entry zone, then the biggest day moves, across all watchlists. */
export function WatchlistHighlights() {
  const { items, listCount, pendingCount, failedCount, isLoading, isError } =
    useAllWatchlistItems();
  const rows = selectHighlights(items);

  let message: string | null = null;
  if (isLoading) {
    message = 'Loading your watchlists…';
  } else if (isError) {
    message = 'Could not load your watchlists.';
  } else if (listCount === 0) {
    message =
      'Names in an entry zone and the biggest day moves will appear here once you create a watchlist.';
  } else if (rows.length === 0 && pendingCount === 0 && failedCount === 0) {
    message =
      'Names in an entry zone and the biggest day moves will appear here once your watchlists have prices.';
  }

  return (
    <PulseCard
      id="watchlist-highlights"
      title="Watchlist highlights"
      href="/watchlists"
      linkLabel="View watchlists"
    >
      {message && <PulseMessage>{message}</PulseMessage>}
      {rows.length > 0 && (
        <ul aria-label="Highlights">
          {rows.map((row) => (
            <PulseRow
              key={row.symbol}
              symbol={row.symbol}
              name={row.name}
              reason={row.inZone ? 'In entry zone' : undefined}
              stale={row.quote.stale === true}
              value={formatCurrency(row.quote.price)}
              change={<DayChange percent={row.move} />}
            />
          ))}
        </ul>
      )}
      {pendingCount > 0 && <PulseMessage>Loading {lists(pendingCount)}…</PulseMessage>}
      {failedCount > 0 && <PulseNote>Could not update {lists(failedCount)}.</PulseNote>}
    </PulseCard>
  );
}
