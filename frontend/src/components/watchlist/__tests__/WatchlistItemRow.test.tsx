import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, within, userEvent } from '@/test/utils';
import { WatchlistItemRow } from '../WatchlistItemRow';
import { makeItem } from './fixtures';
import type { WatchlistItem } from '@/lib/api/types';

const onEdit = vi.fn();
const onRemove = vi.fn();
const onShowDetails = vi.fn();

function renderRow(item: WatchlistItem) {
  return render(
    <table>
      <tbody>
        <WatchlistItemRow
          item={item}
          onEdit={onEdit}
          onRemove={onRemove}
          onShowDetails={onShowDetails}
        />
      </tbody>
    </table>
  );
}

describe('WatchlistItemRow at a narrow width', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    // A phone-sized viewport. jsdom applies no CSS, so the tests below also
    // pin the breakpoint classes that decide what a phone actually shows.
    window.innerWidth = 390;
  });

  it('shows the zone chips and one line of thesis in the phone row', () => {
    renderRow(makeItem());

    const phone = screen.getByTestId('watchlist-row-phone-summary');
    // Visible below the sm breakpoint only
    expect(phone).toHaveClass('sm:hidden');
    expect(phone).not.toHaveClass('hidden');

    // Zone chips with their status
    expect(within(phone).getByText('Starter')).toBeInTheDocument();
    expect(within(phone).getByText('in zone')).toBeInTheDocument();
    expect(within(phone).getByText('Add')).toBeInTheDocument();
    expect(within(phone).getByText('above')).toBeInTheDocument();

    // One line of thesis
    const line = within(phone).getByTestId('watchlist-row-thesis-line');
    expect(line).toHaveTextContent(/^Services keep growing faster than hardware/);
    expect(line).toHaveClass('line-clamp-1');
  });

  it('bounds the thesis and chips to the visible phone table width', () => {
    renderRow(makeItem());

    const phone = screen.getByTestId('watchlist-row-phone-summary');
    const content = within(phone).getByTestId('watchlist-row-thesis-line')
      .closest('button')?.parentElement;
    // Account for page gutters, cell padding and the card's two border pixels.
    expect(content).toHaveClass('sticky', 'w-full', 'max-w-[calc(100vw-4rem-2px)]');
    expect(content).toContainElement(within(phone).getByText('Starter'));
    expect(content).toContainElement(within(phone).getByText('Add'));
  });

  it('keeps the thesis button away from the edge that cuts off its focus ring', () => {
    renderRow(makeItem());

    const phone = screen.getByTestId('watchlist-row-phone-summary');
    const button = within(phone).getByTestId('watchlist-row-thesis-line').closest('button');
    // Scrolled sideways, the content sticks where the cell padding put it before.
    // jsdom draws nothing: this proves the classes, not the picture.
    expect(phone.querySelector('td')).toHaveClass('px-4');
    expect(button?.parentElement).toHaveClass('sticky', 'left-4');
    expect(button?.parentElement).not.toHaveClass('left-0');
  });

  it('keeps the wide-screen target cell hidden on a phone', () => {
    renderRow(makeItem());

    const targetCell = screen.getByText('$260.00').closest('td');
    expect(targetCell).toHaveClass('hidden', 'sm:table-cell');
  });

  it('opens the read-only details, not the edit form, when the thesis line is tapped', async () => {
    const user = userEvent.setup();
    renderRow(makeItem());

    await user.click(screen.getByTestId('watchlist-row-thesis-line'));

    expect(onShowDetails).toHaveBeenCalledTimes(1);
    expect(onEdit).not.toHaveBeenCalled();
  });

  it('says what is missing when the item has no thesis or zones', () => {
    renderRow(makeItem({ thesis: null, entry_zones: [], zone_statuses: [] }));

    const phone = screen.getByTestId('watchlist-row-phone-summary');
    expect(within(phone).getByTestId('watchlist-row-thesis-line')).toHaveTextContent(
      'No thesis yet. Tap to see details, then Edit to add one.'
    );
    expect(within(phone).queryByText('in zone')).toBeNull();
  });

  it('shows the edit and remove buttons on a phone, where there is no hover', () => {
    renderRow(makeItem());

    const actions = screen.getByTitle('Edit item').parentElement;
    expect(actions).not.toHaveClass('opacity-0');
    expect(actions).toHaveClass('sm:opacity-0');
  });
});

describe('the symbol link of a watchlist row', () => {
  it('is a block, so that the focus ring has a box to go around', () => {
    renderRow(makeItem());
    // jsdom draws nothing: this proves the class, not the picture.
    expect(screen.getByRole('link')).toHaveClass('block');
  });
});
