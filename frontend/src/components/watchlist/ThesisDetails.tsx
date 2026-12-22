'use client';

import type { ReactNode } from 'react';
import type {
  EntryZoneStatus,
  WatchlistItem,
  ZoneStatusValue,
} from '@/lib/api/types';
import { formatCurrency, formatPercent } from '@/lib/utils/format';
import { bandLabel, ZONE_STATUS_STYLES } from './ZoneStatusChips';

const ZONE_STATUS_TEXT: Record<ZoneStatusValue, string> = {
  in_zone: 'In zone',
  approaching: 'Near',
  above: 'Above zone',
  below: 'Below zone',
  unknown: 'No price',
};

export function SectionLabel({ children }: { children: ReactNode }) {
  return (
    <h3 className="text-[11px] leading-4 font-medium uppercase tracking-[0.2em] text-neutral-500 dark:text-neutral-400 mb-2">
      {children}
    </h3>
  );
}

/** Plain-text empty state in a dashed ghost border (design sheet). */
export function EmptyNote({ children }: { children: ReactNode }) {
  return (
    <p className="rounded-lg border border-dashed border-neutral-300 dark:border-white/10 px-3 py-2 text-sm text-neutral-500 dark:text-neutral-400">
      {children}
    </p>
  );
}

/** Each zone on its own line: tier, band, status and distance to the zone. */
export function ZoneStatusList({ zones }: { zones: EntryZoneStatus[] }) {
  return (
    <ul className="divide-y divide-neutral-200 dark:divide-white/5">
      {zones.map((zone) => (
        <li
          key={zone.tier}
          className="flex items-center justify-between gap-3 py-2"
        >
          <div className="min-w-0">
            <div className="text-sm font-medium text-neutral-900 dark:text-neutral-50 truncate">
              {zone.tier}
            </div>
            <div className="text-[13px] tabular-nums text-neutral-500 dark:text-neutral-400">
              {bandLabel(zone)}
            </div>
          </div>
          <div className="flex items-center gap-2 shrink-0">
            {zone.distance_percent !== null && (
              <span className="text-[13px] tabular-nums text-neutral-500 dark:text-neutral-400">
                {formatPercent(zone.distance_percent)}
              </span>
            )}
            <span
              className={`text-xs px-2 py-0.5 rounded-full whitespace-nowrap ${ZONE_STATUS_STYLES[zone.status]}`}
            >
              {ZONE_STATUS_TEXT[zone.status]}
            </span>
          </div>
        </li>
      ))}
    </ul>
  );
}

type ThesisFields = Pick<
  WatchlistItem,
  'thesis' | 'zone_statuses' | 'target_price' | 'notes'
>;

interface ThesisDetailsProps {
  item: ThesisFields;
  /** Where the user adds a missing value, appended to each empty state. */
  addHint: string;
}

/**
 * Read-only view of an item's thesis, entry zones with status, target and
 * notes. Every missing field says what is missing and where to add it.
 */
export function ThesisDetails({ item, addHint }: ThesisDetailsProps) {
  const thesis = item.thesis?.trim();
  const notes = item.notes?.trim();
  const zones = item.zone_statuses ?? [];

  return (
    <div className="space-y-5">
      <section>
        <SectionLabel>Thesis</SectionLabel>
        {thesis ? (
          <p className="text-sm leading-5 text-neutral-900 dark:text-neutral-50 whitespace-pre-wrap">
            {thesis}
          </p>
        ) : (
          <EmptyNote>No thesis yet. {addHint}</EmptyNote>
        )}
      </section>

      <section>
        <SectionLabel>Entry zones</SectionLabel>
        {zones.length > 0 ? (
          <ZoneStatusList zones={zones} />
        ) : (
          <EmptyNote>No entry zones set. {addHint}</EmptyNote>
        )}
      </section>

      <section>
        <SectionLabel>Target</SectionLabel>
        {item.target_price ? (
          <p className="text-sm font-semibold tabular-nums text-neutral-900 dark:text-neutral-50">
            {formatCurrency(item.target_price)}
          </p>
        ) : (
          <EmptyNote>No target price set. {addHint}</EmptyNote>
        )}
      </section>

      <section>
        <SectionLabel>Notes</SectionLabel>
        {notes ? (
          <p className="text-sm leading-5 text-neutral-700 dark:text-neutral-300 whitespace-pre-wrap">
            {notes}
          </p>
        ) : (
          <EmptyNote>No notes. {addHint}</EmptyNote>
        )}
      </section>
    </div>
  );
}
