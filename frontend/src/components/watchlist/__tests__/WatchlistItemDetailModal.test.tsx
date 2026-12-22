import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, userEvent } from '@/test/utils';
import { WatchlistItemDetailModal } from '../WatchlistItemDetailModal';
import { makeItem } from './fixtures';

const onClose = vi.fn();
const onEdit = vi.fn();

describe('WatchlistItemDetailModal', () => {
  beforeEach(() => vi.clearAllMocks());

  it('shows the full thesis, zones with status, target and notes', () => {
    const thesis = 'A long thesis. '.repeat(20).trim();
    render(
      <WatchlistItemDetailModal
        item={makeItem({ thesis })}
        onClose={onClose}
        onEdit={onEdit}
      />
    );

    expect(screen.getByText('AAPL · Apple Inc.')).toBeInTheDocument();
    // Full text, not clamped to a line
    const body = screen.getByText(thesis);
    expect(body).not.toHaveClass('line-clamp-1');

    // Zones with band and status
    expect(screen.getByText('Starter')).toBeInTheDocument();
    expect(screen.getByText('$215.00–$230.00')).toBeInTheDocument();
    expect(screen.getByText('In zone')).toBeInTheDocument();
    expect(screen.getByText('≤ $200.00')).toBeInTheDocument();
    expect(screen.getByText('Above zone')).toBeInTheDocument();
    expect(screen.getByText('-9.50%')).toBeInTheDocument();

    expect(screen.getByText('$260.00')).toBeInTheDocument();
    expect(screen.getByText('Watch the Q3 guide.')).toBeInTheDocument();
  });

  it('is read-only: no form fields', () => {
    const { baseElement } = render(
      <WatchlistItemDetailModal item={makeItem()} onClose={onClose} onEdit={onEdit} />
    );

    expect(baseElement.querySelectorAll('input, textarea, select, form')).toHaveLength(0);
  });

  it('says what is missing and where to add it', () => {
    render(
      <WatchlistItemDetailModal
        item={makeItem({
          thesis: '  ',
          notes: null,
          target_price: null,
          entry_zones: [],
          zone_statuses: [],
        })}
        onClose={onClose}
        onEdit={onEdit}
      />
    );

    expect(screen.getByText('No thesis yet. Add it with Edit below.')).toBeInTheDocument();
    expect(screen.getByText('No entry zones set. Add it with Edit below.')).toBeInTheDocument();
    expect(screen.getByText('No target price set. Add it with Edit below.')).toBeInTheDocument();
    expect(screen.getByText('No notes. Add it with Edit below.')).toBeInTheDocument();
  });

  it('Edit hands over to the edit form and Close closes', async () => {
    const user = userEvent.setup();
    render(<WatchlistItemDetailModal item={makeItem()} onClose={onClose} onEdit={onEdit} />);

    await user.click(screen.getByRole('button', { name: 'Edit' }));
    expect(onEdit).toHaveBeenCalledTimes(1);

    await user.click(screen.getByRole('button', { name: 'Close' }));
    expect(onClose).toHaveBeenCalledTimes(1);
  });
});
