'use client';

import Link from 'next/link';
import { Pencil, Trash2, Calendar } from 'lucide-react';
import { formatCurrency } from '@/lib/utils/format';
import { PriceChange } from '@/components/ui/PriceChange';
import { ZoneStatusChips } from './ZoneStatusChips';
import type { WatchlistItem } from '@/lib/api/types';

interface WatchlistItemRowProps {
  item: WatchlistItem;
  onEdit: () => void;
  onRemove: () => void;
  /** Opens the read-only thesis/zones view (the phone row's thesis line). */
  onShowDetails: () => void;
}

// Columns in the watchlist table; the phone summary row spans all of them
const TABLE_COLUMNS = 6;

function parseNumber(value: number | string | null | undefined): number {
  if (value === null || value === undefined) return 0;
  return typeof value === 'string' ? parseFloat(value) : value;
}

export function WatchlistItemRow({
  item,
  onEdit,
  onRemove,
  onShowDetails,
}: WatchlistItemRowProps) {
  const quote = item.quote;
  const changePercent = quote ? parseNumber(quote.change_percent) : 0;
  const isBigMove = Math.abs(changePercent) >= 3;
  const isPositive = changePercent >= 0;

  // Determine row background for big movers
  const rowBgClass = isBigMove
    ? isPositive
      ? 'bg-emerald-500/5'
      : 'bg-red-500/5'
    : '';

  const zones = item.zone_statuses ?? [];
  const thesis = item.thesis?.trim();

  return (
    <>
    <tr className={`border-b-0 sm:border-b border-neutral-200 dark:border-neutral-700 sm:[&:nth-last-child(2)]:border-b-0 hover:bg-neutral-50 dark:hover:bg-neutral-700/50 transition-colors group ${rowBgClass}`}>
      <td className="p-4">
        <Link
          href={`/equity/${item.equity.symbol}`}
          className="block hover:text-blue-500 transition-colors"
        >
          <div className="flex items-center gap-1.5">
            <span className="font-semibold text-neutral-900 dark:text-neutral-50">
              {item.equity.symbol}
            </span>
            {item.track_calendar && (
              <span title="Calendar tracking enabled"><Calendar className="h-3.5 w-3.5 text-blue-400" /></span>
            )}
          </div>
          <div className="text-sm text-neutral-500 dark:text-neutral-400 truncate max-w-[200px]">
            {item.equity.name}
          </div>
        </Link>
        {(item.catalyst_tags ?? []).length > 0 && (
          <div className="flex flex-wrap gap-1 mt-1">
            {item.catalyst_tags.map((tag) => (
              <span
                key={tag}
                className="px-1.5 py-0.5 rounded text-xs font-medium bg-amber-100 text-amber-700 dark:bg-amber-900/30 dark:text-amber-400"
              >
                {tag}
              </span>
            ))}
          </div>
        )}
      </td>
      <td className="p-4 text-right">
        <span className="font-mono text-neutral-900 dark:text-neutral-50">
          {quote ? formatCurrency(quote.price) : '--'}
        </span>
      </td>
      <td className="p-4 text-right">
        {quote ? (
          <PriceChange
            value={changePercent}
            showIcon
            size="md"
          />
        ) : (
          <span className="text-neutral-500 dark:text-neutral-400">--</span>
        )}
      </td>
      <td className="p-4 text-right hidden sm:table-cell">
        {item.target_price ? (
          <span className="font-mono text-neutral-900 dark:text-neutral-50">
            {formatCurrency(item.target_price)}
          </span>
        ) : (
          <span className="text-neutral-500 dark:text-neutral-400">--</span>
        )}
        {(item.zone_statuses ?? []).length > 0 && (
          <div className="flex justify-end mt-1">
            <ZoneStatusChips zones={item.zone_statuses} />
          </div>
        )}
      </td>
      <td className="p-4 hidden md:table-cell">
        {item.notes ? (
          <span className="text-sm text-neutral-500 dark:text-neutral-400 line-clamp-1 max-w-[200px]">
            {item.notes}
          </span>
        ) : (
          <span className="text-neutral-500 dark:text-neutral-400 text-sm">--</span>
        )}
      </td>
      <td className="p-4">
        <div className="flex items-center justify-end gap-1 sm:opacity-0 sm:group-hover:opacity-100 transition-opacity">
          <button
            onClick={onEdit}
            className="p-1.5 text-neutral-400 hover:text-neutral-900 dark:hover:text-neutral-50 hover:bg-neutral-100 dark:hover:bg-neutral-700 rounded transition-colors"
            title="Edit item"
          >
            <Pencil className="h-4 w-4" />
          </button>
          <button
            onClick={onRemove}
            className="p-1.5 text-neutral-400 hover:text-red-500 hover:bg-red-500/10 rounded transition-colors"
            title="Remove from watchlist"
          >
            <Trash2 className="h-4 w-4" />
          </button>
        </div>
      </td>
    </tr>
    {/* Phone only: zone chips and one line of thesis under the row; the
        target/notes cells that carry them on wider screens are hidden here. */}
    <tr
      data-testid="watchlist-row-phone-summary"
      className={`sm:hidden border-b border-neutral-200 dark:border-neutral-700 last:border-0 ${rowBgClass}`}
    >
      <td colSpan={TABLE_COLUMNS} className="px-4 pb-3 pt-0">
        {/* Keep phone content inside the scrollport: page gutters + cell padding + borders.
            It sticks at the cell padding, where it starts, so that the card does not cut
            off the button's focus ring once the table has scrolled sideways. */}
        <div className="sticky left-4 w-full max-w-[calc(100vw-4rem-2px)]">
          {zones.length > 0 && (
            <div className="mb-1">
              <ZoneStatusChips zones={zones} />
            </div>
          )}
          <button
            type="button"
            onClick={onShowDetails}
            className="block w-full min-h-10 text-left text-sm text-neutral-600 dark:text-neutral-400"
          >
            <span className="line-clamp-1" data-testid="watchlist-row-thesis-line">
              {thesis || 'No thesis yet. Tap to see details, then Edit to add one.'}
            </span>
          </button>
        </div>
      </td>
    </tr>
    </>
  );
}
