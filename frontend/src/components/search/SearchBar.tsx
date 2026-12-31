'use client';

import { useState, useCallback, useRef, useEffect, useMemo, type RefObject } from 'react';
import { useRouter } from 'next/navigation';
import { Search, Loader2, X } from 'lucide-react';
import { useDebounce } from '@/lib/hooks/useDebounce';
import { useEquitySearch } from '@/lib/hooks/useEquity';

const LISTBOX_ID = 'symbol-search-listbox';
const optionId = (index: number) => `symbol-search-option-${index}`;

interface SearchBarProps {
  /** Lets the owner focus the input. */
  inputRef?: RefObject<HTMLInputElement | null>;
  /** Called after a result was chosen. */
  onSelected?: () => void;
}

export function SearchBar({ inputRef, onSelected }: SearchBarProps) {
  const [query, setQuery] = useState('');
  const [isOpen, setIsOpen] = useState(false);
  const [activeIndex, setActiveIndex] = useState(-1);
  const ownInputRef = useRef<HTMLInputElement>(null);
  const fieldRef = inputRef ?? ownInputRef;
  const containerRef = useRef<HTMLDivElement>(null);
  const mouseMovedRef = useRef(false);
  const pendingEnterRef = useRef<string | null>(null);
  const router = useRouter();

  const debouncedQuery = useDebounce(query, 300);
  const { data: results, isLoading, isError } = useEquitySearch(
    debouncedQuery,
    isOpen && debouncedQuery.length > 0
  );
  // A failed refresh can still hold an older answer; it is not offered.
  const options = useMemo(
    () => (query.length === 0 || isError ? [] : (results ?? [])),
    [query, isError, results],
  );
  const listboxOpen = isOpen && options.length > 0;

  // Reset the keyboard highlight whenever the result set changes.
  useEffect(() => {
    setActiveIndex(-1);
  }, [debouncedQuery, results]);

  // Close dropdown when clicking outside
  useEffect(() => {
    function handleClickOutside(event: MouseEvent) {
      if (containerRef.current && !containerRef.current.contains(event.target as Node)) {
        pendingEnterRef.current = null;
        setIsOpen(false);
      }
    }

    document.addEventListener('mousedown', handleClickOutside);
    return () => document.removeEventListener('mousedown', handleClickOutside);
  }, []);

  // A row that slides under a resting mouse gets mouse events too, so only a change of
  // position counts. The first position known is no change: the mouse may be resting.
  useEffect(() => {
    let last: { x: number; y: number } | null = null;
    function handleMouseMove({ clientX: x, clientY: y }: MouseEvent) {
      mouseMovedRef.current = last !== null && (x !== last.x || y !== last.y);
      last = { x, y };
    }

    // On the way down, so that this is settled before a row hears of the event.
    document.addEventListener('mousemove', handleMouseMove, true);
    return () => document.removeEventListener('mousemove', handleMouseMove, true);
  }, []);

  const handleSelect = useCallback(
    (symbol: string) => {
      pendingEnterRef.current = null;
      setQuery('');
      setIsOpen(false);
      setActiveIndex(-1);
      router.push(`/equity/${symbol}`);
      onSelected?.();
    },
    [router, onSelected]
  );

  useEffect(() => {
    const pending = pendingEnterRef.current;
    if (pending === null) return;
    if (!isOpen || pending !== query || (isError && query === debouncedQuery) || document.activeElement !== fieldRef.current) {
      pendingEnterRef.current = null;
      return;
    }
    if (query !== debouncedQuery || isLoading) return;

    // The old list's highlight does not identify a row in the new answer.
    pendingEnterRef.current = null;
    if (options.length > 0) handleSelect(options[0].symbol);
  }, [isOpen, query, debouncedQuery, isLoading, isError, options, fieldRef, handleSelect]);

  const handleClear = useCallback(() => {
    pendingEnterRef.current = null;
    setQuery('');
    setActiveIndex(-1);
    fieldRef.current?.focus();
  }, [fieldRef]);

  const handleKeyDown = useCallback(
    (e: React.KeyboardEvent) => {
      // The focus stays in the field, so the browser does not scroll the list by itself.
      const highlight = (index: number) => {
        setIsOpen(true);
        setActiveIndex(index);
        document.getElementById(optionId(index))?.scrollIntoView({ block: 'nearest' });
      };
      if (e.key === 'Escape') {
        pendingEnterRef.current = null;
        setIsOpen(false);
        setActiveIndex(-1);
        fieldRef.current?.blur();
        return;
      }
      if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
        pendingEnterRef.current = null;
      }
      if (e.key === 'ArrowDown' && options.length > 0) {
        e.preventDefault();
        highlight((activeIndex + 1) % options.length);
        return;
      }
      if (e.key === 'ArrowUp' && options.length > 0) {
        e.preventDefault();
        highlight(activeIndex <= 0 ? options.length - 1 : activeIndex - 1);
        return;
      }
      if (e.key === 'Enter' && isOpen && query.length > 0) {
        // Choosing can move the focus to a button, which this key press would then activate.
        e.preventDefault();
        if (isError && query === debouncedQuery) return;
        if (query !== debouncedQuery || isLoading) {
          pendingEnterRef.current = query;
        } else if (options.length > 0) {
          const chosen = activeIndex >= 0 ? options[activeIndex] : options[0];
          handleSelect(chosen.symbol);
        }
      }
    },
    [options, activeIndex, handleSelect, fieldRef, query, debouncedQuery, isOpen, isLoading, isError]
  );

  return (
    <div ref={containerRef} className="w-full">
      <div className="relative">
        <Search
          aria-hidden="true"
          className="absolute left-3 top-1/2 -translate-y-1/2 h-4 w-4 text-secondary"
        />
        <input
          ref={fieldRef}
          type="text"
          role="combobox"
          aria-label="Search for a stock symbol"
          aria-expanded={listboxOpen}
          aria-controls={LISTBOX_ID}
          aria-autocomplete="list"
          aria-activedescendant={
            listboxOpen && activeIndex >= 0 ? optionId(activeIndex) : undefined
          }
          aria-busy={isLoading}
          value={query}
          onChange={(e) => {
            pendingEnterRef.current = null;
            setQuery(e.target.value);
          }}
          onFocus={() => setIsOpen(true)}
          onBlur={() => { pendingEnterRef.current = null; }}
          onKeyDown={handleKeyDown}
          placeholder="Search for a symbol (e.g., AAPL, CCJ)..."
          className="w-full pl-10 pr-10 py-3 rounded-lg border border-ghost bg-raised text-primary placeholder:text-secondary"
        />
        {isLoading && (
          <Loader2
            aria-hidden="true"
            className="absolute right-3 top-1/2 -translate-y-1/2 h-4 w-4 animate-spin text-secondary"
          />
        )}
        {!isLoading && query && (
          <button
            type="button"
            aria-label="Clear search"
            onClick={handleClear}
            className="absolute inset-y-0 right-0 flex w-10 items-center justify-center text-secondary hover:text-primary"
          >
            <X aria-hidden="true" className="h-4 w-4" />
          </button>
        )}
      </div>

      {listboxOpen && (
        <ul
          id={LISTBOX_ID}
          role="listbox"
          aria-label="Symbol search results"
          // Browsers make a list that scrolls a Tab stop, and no key would work there.
          tabIndex={-1}
          // A press on the list, its scroll bar included, would take the focus off the field.
          onMouseDown={(e) => e.preventDefault()}
          className="mt-2 w-full max-h-[50svh] overflow-auto rounded-lg border border-ghost bg-raised"
        >
          {options.map((result, index) => (
            <li
              key={result.symbol}
              id={optionId(index)}
              role="option"
              aria-selected={index === activeIndex}
              onMouseMove={() => {
                if (mouseMovedRef.current && index !== activeIndex) {
                  pendingEnterRef.current = null;
                  setActiveIndex(index);
                }
              }}
              // Keeps the focus in the input while a result is pressed.
              onMouseDown={(e) => e.preventDefault()}
              // On release, not on press: choosing closes the dialog, and the release
              // would otherwise land on the page behind it.
              onClick={() => handleSelect(result.symbol)}
              className={`flex w-full cursor-pointer items-center justify-between gap-3 border-b border-divider px-3 py-3 text-left last:border-b-0 ${
                index === activeIndex ? 'bg-accent-wash' : ''
              }`}
            >
              <div className="flex min-w-0 items-center gap-3">
                <span className="font-symbol font-medium text-primary">{result.symbol}</span>
                <span className="truncate text-sm text-secondary">{result.name}</span>
              </div>
              <span className="text-xs text-secondary uppercase">{result.exchange}</span>
            </li>
          ))}
        </ul>
      )}

      {isOpen && query.length > 0 && debouncedQuery.length > 0 && isError && (
        <div role="status" className="mt-2 p-4 text-center text-sm text-secondary">
          Search failed. Try again.
        </div>
      )}

      {isOpen && query.length > 0 && debouncedQuery.length > 0 && !isLoading && !isError && results && results.length === 0 && (
        <div role="status" className="mt-2 break-words p-4 text-center text-sm text-secondary">
          No results found for &quot;{debouncedQuery}&quot;
        </div>
      )}
    </div>
  );
}
