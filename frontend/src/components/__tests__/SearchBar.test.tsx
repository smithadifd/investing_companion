import { createRef } from 'react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { act, fireEvent, render, screen } from '@testing-library/react';
import type { EquitySearchResult } from '@/lib/api/types';

interface Answer {
  data?: EquitySearchResult[];
  isLoading: boolean;
  isError: boolean;
}

const state = vi.hoisted(() => ({
  answers: new Map<string, Answer>(),
  navigate: vi.fn(),
}));
vi.mock('next/navigation', () => ({
  useRouter: () => ({ push: state.navigate }),
  usePathname: () => '/market',
}));
vi.mock('@/lib/hooks/useEquity', () => ({
  useEquitySearch: (query: string) =>
    state.answers.get(query) ?? { isLoading: query.length > 0, isError: false },
}));

import { SearchBar } from '@/components/search/SearchBar';
import { SearchDialog, type SearchDialogHandle } from '@/components/search/SearchDialog';

const OLD: EquitySearchResult[] = [
  { symbol: 'ALFA', name: 'Sample Alpha', exchange: 'NYSE', asset_type: 'stock' },
  { symbol: 'ALFB', name: 'Sample Alpha Two', exchange: 'NYSE', asset_type: 'stock' },
];
const NEW: EquitySearchResult[] = [
  { symbol: 'BETA', name: 'Sample Beta', exchange: 'NYSE', asset_type: 'stock' },
  { symbol: 'BETB', name: 'Sample Beta Two', exchange: 'NYSE', asset_type: 'stock' },
];
const input = () => screen.getByRole('combobox');
const key = (value: string) => fireEvent.keyDown(input(), { key: value });
const change = (value: string) => fireEvent.change(input(), { target: { value } });
const tick = (ms = 300) => act(() => vi.advanceTimersByTime(ms));
const highlighted = () => screen.queryAllByRole('option', { selected: true });

function open() {
  const view = render(<SearchBar />);
  act(() => input().focus());
  return view;
}

function behind() {
  const view = open();
  change('AL');
  tick();
  change('BE');
  return view;
}

beforeEach(() => {
  vi.useFakeTimers();
  state.navigate.mockReset();
  state.answers.clear();
  state.answers.set('AL', { data: OLD, isLoading: false, isError: false });
  state.answers.set('BE', { data: NEW, isLoading: false, isError: false });
});
afterEach(() => vi.useRealTimers());

describe('an early Enter', () => {
  it('waits through debounce, ignores the old highlight, and selects the new first result once', () => {
    open();
    change('AL');
    tick();
    key('ArrowUp');
    expect(highlighted()).toEqual([screen.getAllByRole('option')[1]]);
    change('BE');
    expect(key('Enter')).toBe(false);
    key('Enter');
    tick(299);
    expect(state.navigate).not.toHaveBeenCalled();
    tick(1);
    expect(state.navigate.mock.calls).toEqual([['/equity/BETA']]);
    tick();
    expect(state.navigate.mock.calls).toEqual([['/equity/BETA']]);
  });

  it('keeps Enter before any results exist and waits for the current request to finish', () => {
    state.answers.delete('BE');
    const view = open();
    change('BE');
    key('Enter');
    tick();
    expect(state.navigate).not.toHaveBeenCalled();
    state.answers.set('BE', { data: NEW, isLoading: true, isError: false });
    view.rerender(<SearchBar />);
    expect(state.navigate).not.toHaveBeenCalled();
    state.answers.set('BE', { data: NEW, isLoading: false, isError: false });
    view.rerender(<SearchBar />);
    expect(state.navigate.mock.calls).toEqual([['/equity/BETA']]);
  });

  it('also keeps Enter first pressed during loading for the current text', () => {
    state.answers.delete('BE');
    const view = open();
    change('BE');
    tick();
    key('Enter');
    state.answers.set('BE', { data: NEW, isLoading: false, isError: false });
    view.rerender(<SearchBar />);
    expect(state.navigate.mock.calls).toEqual([['/equity/BETA']]);
  });

  it('keeps Enter when the old query already failed before the text changed', () => {
    state.answers.set('AL', { isLoading: false, isError: true });
    open();
    change('AL');
    tick();
    expect(screen.getByRole('status')).toHaveTextContent('Search failed');
    change('BE');
    key('Enter');
    tick(299);
    expect(state.navigate).not.toHaveBeenCalled();
    tick(1);
    expect(state.navigate.mock.calls).toEqual([['/equity/BETA']]);
    tick();
    expect(state.navigate.mock.calls).toEqual([['/equity/BETA']]);
  });

  it('keeps Enter when the old query fails after Enter for the new text', () => {
    const view = behind();
    key('Enter');
    state.answers.set('AL', { isLoading: false, isError: true });
    view.rerender(<SearchBar />);
    tick(299);
    expect(state.navigate).not.toHaveBeenCalled();
    tick(1);
    expect(state.navigate.mock.calls).toEqual([['/equity/BETA']]);
    tick();
    expect(state.navigate.mock.calls).toEqual([['/equity/BETA']]);
  });

  it('drops Enter after an edit, even if the text returns to the same value', () => {
    behind();
    key('Enter');
    change('BET');
    change('BE');
    tick();
    expect(state.navigate).not.toHaveBeenCalled();
    key('Enter');
    expect(state.navigate.mock.calls).toEqual([['/equity/BETA']]);
  });

  it.each(['clear button', 'delete text'])('drops Enter after %s and does not revive it on retyping', (method) => {
    behind();
    key('Enter');
    if (method === 'clear button') fireEvent.click(screen.getByRole('button', { name: 'Clear search' }));
    else change('');
    tick();
    expect(state.navigate).not.toHaveBeenCalled();
    expect(screen.queryByRole('option')).not.toBeInTheDocument();
    change('BE');
    tick();
    expect(state.navigate).not.toHaveBeenCalled();
  });

  it.each(['Escape', 'blur', 'outside click'])('drops Enter on %s, even after refocusing', (action) => {
    behind();
    key('Enter');
    if (action === 'Escape') key('Escape');
    else if (action === 'blur') act(() => input().blur());
    else fireEvent.mouseDown(document.body);
    act(() => input().focus());
    tick();
    expect(state.navigate).not.toHaveBeenCalled();
  });

  it.each(['ArrowDown', 'ArrowUp'])('drops Enter on %s while the old list is visible', (arrow) => {
    behind();
    key('Enter');
    key(arrow);
    expect(highlighted()).toEqual([screen.getAllByRole('option')[arrow === 'ArrowDown' ? 0 : 1]]);
    tick();
    expect(state.navigate).not.toHaveBeenCalled();
    expect(highlighted()).toEqual([]);
    expect(input()).not.toHaveAttribute('aria-activedescendant');
    key('Enter');
    expect(state.navigate.mock.calls).toEqual([['/equity/BETA']]);
  });

  it.each(['ArrowDown', 'ArrowUp'])('drops Enter on %s even before any options exist', (arrow) => {
    open();
    change('BE');
    key('Enter');
    key(arrow);
    tick();
    expect(state.navigate).not.toHaveBeenCalled();
  });

  it('drops Enter when a moving mouse changes the highlight', () => {
    behind();
    key('Enter');
    fireEvent.mouseMove(document.body, { clientX: 10, clientY: 10 });
    fireEvent.mouseMove(screen.getAllByRole('option')[1], { clientX: 11, clientY: 10 });
    expect(highlighted()).toEqual([screen.getAllByRole('option')[1]]);
    tick();
    expect(state.navigate).not.toHaveBeenCalled();
  });

  it('keeps Enter when a stationary mouse does not change the highlight', () => {
    behind();
    key('Enter');
    fireEvent.mouseMove(document.body, { clientX: 10, clientY: 10 });
    fireEvent.mouseMove(screen.getAllByRole('option')[1], { clientX: 10, clientY: 10 });
    expect(highlighted()).toEqual([]);
    tick();
    expect(state.navigate.mock.calls).toEqual([['/equity/BETA']]);
  });

  it.each(['error', 'empty'])('drops Enter after an %s answer, including a later refresh', (answer) => {
    const view = behind();
    key('Enter');
    state.answers.set('BE', {
      data: answer === 'error' ? NEW : [],
      isLoading: false,
      isError: answer === 'error',
    });
    tick();
    expect(screen.getByRole('status')).toHaveTextContent(answer === 'error' ? 'Search failed' : 'No results found');
    expect(state.navigate).not.toHaveBeenCalled();
    state.answers.set('BE', { data: NEW, isLoading: false, isError: false });
    view.rerender(<SearchBar />);
    expect(state.navigate).not.toHaveBeenCalled();
  });

  it.each(['error', 'empty'])('does not queue a new Enter on an %s answer', (answer) => {
    state.answers.set('BE', { data: answer === 'error' ? NEW : [], isLoading: false, isError: answer === 'error' });
    const view = open();
    change('BE');
    tick();
    key('Enter');
    state.answers.set('BE', { data: NEW, isLoading: false, isError: false });
    view.rerender(<SearchBar />);
    expect(state.navigate).not.toHaveBeenCalled();
  });

  it('drops Enter when a result is clicked instead', () => {
    behind();
    key('Enter');
    fireEvent.click(screen.getAllByRole('option')[1]);
    tick();
    act(() => input().focus());
    change('BE');
    tick();
    expect(state.navigate.mock.calls).toEqual([['/equity/ALFB']]);
  });

  it.each(['close button', 'native close'])('drops Enter on dialog %s and never replays it after reopening', (method) => {
    const ref = createRef<SearchDialogHandle>();
    render(<SearchDialog ref={ref} />);
    act(() => ref.current?.open());
    change('BE');
    key('Enter');
    if (method === 'close button') fireEvent.click(screen.getByRole('button', { name: 'Close search' }));
    else act(() => screen.getByRole('dialog').closest('dialog')?.close());
    tick();
    act(() => ref.current?.open());
    change('BE');
    tick();
    expect(state.navigate).not.toHaveBeenCalled();
  });
});

describe('the field while results lag', () => {
  it('wraps both arrow keys on the old list, then resets the highlight on new results', () => {
    behind();
    const rows = screen.getAllByRole('option');
    key('ArrowUp');
    expect(highlighted()).toEqual([rows[1]]);
    expect(input()).toHaveAttribute('aria-activedescendant', rows[1].id);
    key('ArrowDown');
    expect(highlighted()).toEqual([rows[0]]);
    key('ArrowDown');
    expect(highlighted()).toEqual([rows[1]]);
    tick();
    expect(screen.getAllByRole('option')[0]).toHaveTextContent('BETA');
    expect(highlighted()).toEqual([]);
    expect(input()).not.toHaveAttribute('aria-activedescendant');
  });

  it.each(['error', 'empty'])('hides the old %s status immediately when text is deleted', (answer) => {
    state.answers.set('AL', { data: answer === 'error' ? OLD : [], isLoading: false, isError: answer === 'error' });
    open();
    change('AL');
    tick();
    expect(screen.getByRole('status')).toHaveTextContent(answer === 'error' ? 'Search failed' : 'No results found for "AL"');
    change('');
    expect(screen.queryByRole('status')).not.toBeInTheDocument();
  });

  it.each(['error', 'empty'])('hides the old %s status immediately on Clear', (answer) => {
    state.answers.set('AL', { data: answer === 'error' ? OLD : [], isLoading: false, isError: answer === 'error' });
    open();
    change('AL');
    tick();
    fireEvent.click(screen.getByRole('button', { name: 'Clear search' }));
    expect(input()).toHaveValue('');
    expect(screen.queryByRole('status')).not.toBeInTheDocument();
  });
});
