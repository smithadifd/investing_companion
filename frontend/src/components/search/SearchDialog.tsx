'use client';

import { useCallback, useEffect, useImperativeHandle, useRef, useState, type Ref } from 'react';
import { usePathname } from 'next/navigation';
import { X } from 'lucide-react';
import { SearchBar } from './SearchBar';

export interface SearchDialogHandle {
  open: () => void;
}

interface SearchDialogProps {
  ref: Ref<SearchDialogHandle>;
}

/**
 * The symbol search as a modal dialog. The element itself knows whether it is open.
 *
 * The search field is always in the page, so that opening can focus it within the
 * click or key press: a phone shows its keyboard only for a focus set there.
 */
export function SearchDialog({ ref }: SearchDialogProps) {
  const pathname = usePathname();
  const dialogRef = useRef<HTMLDialogElement>(null);
  const inputRef = useRef<HTMLInputElement>(null);
  const openerRef = useRef<Element | null>(null);
  const pressedBackdropRef = useRef(false);
  const [round, setRound] = useState(0);

  useImperativeHandle(
    ref,
    () => ({
      open() {
        const dialog = dialogRef.current;
        if (!dialog || dialog.open) return;
        openerRef.current = document.activeElement;
        dialog.showModal();
        inputRef.current?.focus();
      },
    }),
    []
  );

  const close = useCallback(() => {
    dialogRef.current?.close();
    const opener = openerRef.current;
    if (opener instanceof HTMLElement && opener.isConnected) {
      opener.focus({ preventScroll: true });
    }
  }, []);

  // Another page came up behind the dialog. Where the focus goes is left to the browser.
  useEffect(() => {
    if (dialogRef.current?.open) dialogRef.current.close();
  }, [pathname]);

  return (
    <dialog
      ref={dialogRef}
      aria-label="Search symbols"
      // Runs for every way of closing, the browser's own included: the next opening is empty.
      onClose={() => setRound((n) => n + 1)}
      onKeyDown={(e) => {
        if (e.key !== 'Escape') return;
        e.preventDefault();
        close();
      }}
      // The content fills the dialog, so an event on the dialog itself is on the backdrop.
      // The press counts too: selecting text and letting go outside must not close it.
      onMouseDown={(e) => {
        pressedBackdropRef.current = e.target === e.currentTarget;
      }}
      onClick={(e) => {
        if (e.target === e.currentTarget && pressedBackdropRef.current) close();
      }}
      className="mx-auto mt-[10vh] w-[calc(100%-40px)] max-w-[480px] rounded-lg border border-ghost bg-glass text-primary backdrop-blur-[20px] backdrop:bg-black/50"
    >
      <div className="flex items-start gap-2 p-3">
        <div className="min-w-0 flex-1">
          <SearchBar key={round} inputRef={inputRef} onSelected={close} />
        </div>
        <button
          type="button"
          aria-label="Close search"
          onClick={close}
          className="mt-1 flex h-10 w-10 shrink-0 items-center justify-center rounded-lg text-secondary hover:text-primary"
        >
          <X aria-hidden="true" className="h-5 w-5" />
        </button>
      </div>
    </dialog>
  );
}
