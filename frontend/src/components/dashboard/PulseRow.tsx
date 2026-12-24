import Link from 'next/link';
import type { ReactNode } from 'react';
import { formatCurrency, toNumber } from '@/lib/utils/format';

type Numeric = number | string | null | undefined;

const SECONDARY = 'text-neutral-500 dark:text-neutral-400';
const WARNING = 'text-amber-700 dark:text-amber-400';

/** A home-page card with a title and one link to the page that holds the rest. */
export function PulseCard({
  id,
  title,
  href,
  linkLabel,
  children,
}: {
  id: string;
  title: string;
  href: string;
  linkLabel: string;
  children: ReactNode;
}) {
  return (
    <section
      aria-labelledby={id}
      className="mb-6 bg-white dark:bg-neutral-800 rounded-xl border border-neutral-200 dark:border-neutral-700 p-4 sm:p-5"
    >
      <div className="flex items-center justify-between gap-3">
        <h2 id={id} className="font-medium text-neutral-900 dark:text-neutral-50">
          {title}
        </h2>
        <Link
          href={href}
          className={`inline-flex min-h-10 items-center text-sm hover:underline ${SECONDARY}`}
        >
          {linkLabel}
        </Link>
      </div>
      {children}
    </section>
  );
}

/** One plain line in place of rows: loading, failed or nothing to show yet. */
export function PulseMessage({ children }: { children: ReactNode }) {
  return (
    <p role="status" className={`py-2 text-sm ${SECONDARY}`}>
      {children}
    </p>
  );
}

/** What keeps the figures above from being complete or current. */
export function PulseNote({ children }: { children: ReactNode }) {
  return <p className={`text-[13px] ${WARNING}`}>{children}</p>;
}

/** Two decimals; the added zero turns -0 into 0, so a flat move has no sign. */
function round(value: number): number {
  return Number(value.toFixed(2)) + 0;
}

function plus(value: number): string {
  return value > 0 ? '+' : '';
}

/**
 * A day move in money, percent or both, with a glyph and a sign so the
 * direction never rests on colour. An unknown move says so instead of
 * reading as zero.
 */
export function DayChange({ amount, percent }: { amount?: Numeric; percent?: Numeric }) {
  const money = toNumber(amount);
  const pct = toNumber(percent);
  const known = money ?? pct;

  if (known === null) {
    return <span className={SECONDARY}>No day change</span>;
  }

  const move = round(known);
  const colour =
    move > 0
      ? 'text-emerald-600 dark:text-emerald-400'
      : move < 0
      ? 'text-red-600 dark:text-red-400'
      : SECONDARY;
  const moneyText = money === null ? '' : `${plus(move)}${formatCurrency(move)}`;
  const pctText = pct === null ? '' : `${plus(round(pct))}${round(pct).toFixed(2)}%`;

  return (
    <span className={`font-semibold tabular-nums ${colour}`}>
      {move !== 0 && <span aria-hidden="true">{move > 0 ? '▲ ' : '▼ '}</span>}
      {moneyText && pctText ? `${moneyText} (${pctText})` : moneyText || pctText}
    </span>
  );
}

/** One symbol. The whole row is the link to its equity page. */
export function PulseRow({
  symbol,
  name,
  reason,
  stale,
  value,
  change,
}: {
  symbol: string;
  name: string;
  /** Why the row is here, when its move alone does not say it. */
  reason?: string;
  stale: boolean;
  value: string;
  change: ReactNode;
}) {
  return (
    <li className="border-t border-neutral-200 dark:border-neutral-700">
      <Link
        href={`/equity/${symbol}`}
        className="flex min-h-14 items-center justify-between gap-3 py-2 hover:bg-neutral-50 dark:hover:bg-neutral-700/50"
      >
        <span className="min-w-0">
          <span className="block font-symbol text-[15px] font-medium text-neutral-900 dark:text-neutral-50">
            {symbol}
          </span>
          <span className={`block truncate text-xs ${SECONDARY}`}>{name}</span>
          {reason && (
            <span className="block text-xs font-medium text-neutral-900 dark:text-neutral-50">
              {reason}
            </span>
          )}
        </span>
        <span className="shrink-0 text-right text-[13px]">
          <span className="block font-semibold tabular-nums text-neutral-900 dark:text-neutral-50">
            {value}
          </span>
          <span className="block">{change}</span>
          {stale && <span className={`block text-xs ${WARNING}`}>Delayed price</span>}
        </span>
      </Link>
    </li>
  );
}
