'use client';

import { Modal } from '@/components/ui/Modal';
import { ThesisDetails } from './ThesisDetails';
import type { WatchlistItem } from '@/lib/api/types';

interface WatchlistItemDetailModalProps {
  item: WatchlistItem;
  onClose: () => void;
  onEdit: () => void;
}

/** Read-only thesis, zones, target and notes; Edit opens the edit form. */
export function WatchlistItemDetailModal({
  item,
  onClose,
  onEdit,
}: WatchlistItemDetailModalProps) {
  return (
    <Modal
      onClose={onClose}
      title={`${item.equity.symbol} · ${item.equity.name}`}
      maxWidth="lg"
    >
      <div className="p-4">
        <ThesisDetails item={item} addHint="Add it with Edit below." />
      </div>
      <div className="flex justify-end gap-2 p-4 border-t border-neutral-200 dark:border-white/5">
        <button
          type="button"
          onClick={onEdit}
          className="min-h-10 px-4 rounded-lg text-sm font-medium border border-neutral-200 dark:border-white/10 bg-white dark:bg-neutral-900 text-neutral-900 dark:text-neutral-50 hover:bg-neutral-100 dark:hover:bg-neutral-800 transition-colors"
        >
          Edit
        </button>
        <button
          type="button"
          onClick={onClose}
          className="min-h-10 px-4 rounded-lg text-sm font-semibold bg-blue-600 text-white hover:bg-blue-500 transition-colors"
        >
          Close
        </button>
      </div>
    </Modal>
  );
}
