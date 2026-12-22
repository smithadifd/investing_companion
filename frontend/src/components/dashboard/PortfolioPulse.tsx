'use client';

import type { ReactNode } from 'react';
import { usePortfolio } from '@/lib/hooks/useTrade';
import { formatCurrency, toNumber } from '@/lib/utils/format';
import type { PositionSummary } from '@/lib/api/types';
import { DayChange, PulseCard, PulseMessage, PulseNote, PulseRow } from './PulseRow';

const MAX_ROWS = 5;

/** Largest first by size, so a short ranks beside a long; unpriced names last. */
function byValue(a: PositionSummary, b: PositionSummary): number {
  const size = (p: PositionSummary) => Math.abs(toNumber(p.current_value) ?? -1);
  const priced = (p: PositionSummary) => (toNumber(p.current_value) === null ? 0 : 1);
  return priced(b) - priced(a) || size(b) - size(a);
}

/**
 * The value of open positions and what moved in them today. Renders nothing
 * only when the portfolio loaded and holds no open position; while it is
 * loading or has failed, the block keeps its place and says so.
 */
export function PortfolioPulse() {
  const { data: portfolio, error } = usePortfolio();

  if (portfolio && portfolio.position_count === 0 && !error) return null;

  const card = (children: ReactNode) => (
    <PulseCard id="portfolio-pulse" title="Your positions" href="/trades" linkLabel="View trades">
      {children}
    </PulseCard>
  );

  if (!portfolio || portfolio.position_count === 0) {
    return card(
      <PulseMessage>
        {error ? 'Could not load your positions.' : 'Loading your positions…'}
      </PulseMessage>
    );
  }

  const open = portfolio.positions.filter((p) => toNumber(p.quantity) !== 0);
  const unpriced = portfolio.unpriced_count;
  const stale = open.filter((p) => p.quote_stale).length;
  const noChange = open.filter(
    (p) => toNumber(p.current_value) !== null && toNumber(p.day_change) === null
  ).length;
  const hasValue = toNumber(portfolio.current_value) !== null;

  return card(
    <>
      <div className="mb-4 space-y-1">
        {hasValue ? (
          <>
            <p className="text-[34px] sm:text-[32px] leading-none font-semibold tracking-[-0.02em] tabular-nums text-neutral-900 dark:text-neutral-50">
              {formatCurrency(portfolio.current_value)}
            </p>
            <p className="pt-1 text-sm text-neutral-500 dark:text-neutral-400">
              <DayChange amount={portfolio.day_change} />
              {toNumber(portfolio.day_change) !== null && ' today'}
            </p>
            <p className="text-[13px] text-neutral-500 dark:text-neutral-400">
              {unpriced > 0 ? 'Value of priced positions only' : 'Value of open positions'}, cash
              not included
            </p>
          </>
        ) : (
          <PulseMessage>No prices for your positions right now.</PulseMessage>
        )}
        {unpriced > 0 && <PulseNote>{unpriced} not priced</PulseNote>}
        {stale > 0 && (
          <PulseNote>
            {stale} delayed {stale === 1 ? 'price' : 'prices'}
          </PulseNote>
        )}
        {noChange > 0 && <PulseNote>{noChange} with no day change, not in today&apos;s figure</PulseNote>}
        {error && <PulseNote>Could not refresh. These are the last loaded figures.</PulseNote>}
      </div>
      <ul aria-label="Largest positions">
        {[...open]
          .sort(byValue)
          .slice(0, MAX_ROWS)
          .map((p) => {
            const priced = toNumber(p.current_value) !== null;
            return (
              <PulseRow
                key={p.equity_id}
                symbol={p.equity.symbol}
                name={p.equity.name}
                stale={p.quote_stale === true}
                value={priced ? formatCurrency(p.current_value) : 'Not priced'}
                change={
                  priced && <DayChange amount={p.day_change} percent={p.day_change_percent} />
                }
              />
            );
          })}
      </ul>
    </>
  );
}
