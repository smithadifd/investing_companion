'use client';

import Link from 'next/link';
import { Loader2 } from 'lucide-react';
import { useSymbolWatchlistItems } from '@/lib/hooks/useWatchlist';
import { useLessons } from '@/lib/hooks/useLessons';
import {
  EmptyNote,
  SectionLabel,
  ThesisDetails,
} from '@/components/watchlist/ThesisDetails';
import { formatDate } from '@/lib/utils/format';
import type { ThesisOutcome } from '@/lib/api/types';

const OUTCOME_LABELS: Record<ThesisOutcome, string> = {
  played_out: 'Played out',
  partial: 'Partially',
  wrong: 'Wrong',
  unclear: 'Unclear',
};

function Loading({ label }: { label: string }) {
  return (
    <div className="flex items-center gap-2 py-2 text-sm text-neutral-500 dark:text-neutral-400">
      <Loader2 className="h-4 w-4 animate-spin" />
      {label}
    </div>
  );
}

/**
 * The reason a symbol is watched: thesis, entry zones with status and target
 * for every watchlist holding it, then the lessons recorded for the symbol.
 */
export function WatchlistThesisPanel({ symbol }: { symbol: string }) {
  const {
    data: items,
    isLoading: itemsLoading,
    error: itemsError,
  } = useSymbolWatchlistItems(symbol);
  const {
    data: lessons,
    isLoading: lessonsLoading,
    error: lessonsError,
  } = useLessons({ symbol });

  return (
    <section
      aria-labelledby="thesis-panel-title"
      className="bg-white dark:bg-neutral-800 border border-neutral-200 dark:border-neutral-700 rounded-xl shadow-sm p-4 sm:p-6 mb-6"
    >
      <h2
        id="thesis-panel-title"
        className="text-base font-medium text-neutral-900 dark:text-neutral-50 mb-4"
      >
        Thesis and entry zones
      </h2>

      {itemsLoading ? (
        <Loading label="Loading watchlist items" />
      ) : itemsError ? (
        <EmptyNote>
          Could not load the watchlist items for {symbol}. Reload the page to try again.
        </EmptyNote>
      ) : !items || items.length === 0 ? (
        <EmptyNote>
          {symbol} is not on any of your watchlists, so it has no thesis or entry
          zones yet. Add it with Add to Watchlist above, then set them from the
          edit button on its row in that watchlist.
        </EmptyNote>
      ) : (
        <div className="divide-y divide-neutral-200 dark:divide-white/5">
          {items.map((item) => (
            <div
              key={item.id}
              data-testid="thesis-panel-item"
              className="py-4 first:pt-0 last:pb-0"
            >
              <Link
                href={`/watchlists/${item.watchlist_id}`}
                className="inline-flex items-center min-h-10 text-sm font-semibold text-neutral-900 dark:text-neutral-50 underline-offset-4 hover:underline mb-1"
              >
                {item.watchlist_name}
              </Link>
              <ThesisDetails
                item={item}
                addHint={`Add it from the edit button on ${symbol}'s row in ${item.watchlist_name}.`}
              />
            </div>
          ))}
        </div>
      )}

      <div className="mt-6 pt-4 border-t border-neutral-200 dark:border-white/5">
        <SectionLabel>Lessons</SectionLabel>
        {lessonsLoading ? (
          <Loading label="Loading lessons" />
        ) : lessonsError ? (
          <EmptyNote>
            Could not load the lessons for {symbol}. Reload the page to try again.
          </EmptyNote>
        ) : !lessons || lessons.length === 0 ? (
          <EmptyNote>
            No lessons recorded for {symbol} yet. A lesson is captured when you
            close a position, from the Trades page.
          </EmptyNote>
        ) : (
          <ul className="divide-y divide-neutral-200 dark:divide-white/5">
            {lessons.map((lesson) => (
              <li key={lesson.id} data-testid="thesis-panel-lesson" className="py-3 first:pt-0">
                <div className="flex items-center gap-2 mb-1 text-xs text-neutral-500 dark:text-neutral-400">
                  <span className="px-2 py-0.5 rounded-full bg-neutral-100 dark:bg-neutral-900 text-neutral-700 dark:text-neutral-300 font-medium">
                    {OUTCOME_LABELS[lesson.thesis_outcome]}
                  </span>
                  <span className="tabular-nums">{formatDate(lesson.created_at)}</span>
                </div>
                <p className="text-sm leading-5 text-neutral-900 dark:text-neutral-50 whitespace-pre-wrap">
                  {lesson.lesson}
                </p>
                {lesson.tags.length > 0 && (
                  <div className="flex flex-wrap gap-1 mt-1">
                    {lesson.tags.map((tag) => (
                      <span
                        key={tag}
                        className="px-1.5 py-0.5 rounded text-xs bg-neutral-100 dark:bg-neutral-900 text-neutral-600 dark:text-neutral-400"
                      >
                        {tag}
                      </span>
                    ))}
                  </div>
                )}
              </li>
            ))}
          </ul>
        )}
      </div>
    </section>
  );
}
