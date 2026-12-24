'use client';

import { useCallback, useEffect, useRef } from 'react';
import { usePathname } from 'next/navigation';
import { Header } from './Header';
import { ProtectedRoute } from '@/components/auth/ProtectedRoute';
import { SearchDialog, type SearchDialogHandle } from '@/components/search/SearchDialog';
import { useAuth } from '@/lib/contexts/AuthContext';

// Routes that don't require authentication
const PUBLIC_ROUTES = ['/login'];

interface AppShellProps {
  children: React.ReactNode;
}

export function AppShell({ children }: AppShellProps) {
  const pathname = usePathname();
  const isPublicRoute = PUBLIC_ROUTES.some(route => pathname.startsWith(route));
  const { isAuthenticated, isLoading } = useAuth();
  const searchRef = useRef<SearchDialogHandle>(null);
  // Search is for signed-in users only; while that is unknown there is none.
  const hasSearch = pathname !== '/login' && !isLoading && isAuthenticated;

  const openSearch = useCallback(() => searchRef.current?.open(), []);

  // Cmd/Ctrl + K opens the search from anywhere.
  useEffect(() => {
    if (!hasSearch) return;
    function handleKeyDown(e: KeyboardEvent) {
      if ((e.metaKey || e.ctrlKey) && e.key === 'k') {
        e.preventDefault();
        openSearch();
      }
    }
    document.addEventListener('keydown', handleKeyDown);
    return () => document.removeEventListener('keydown', handleKeyDown);
  }, [hasSearch, openSearch]);

  // Login page has its own layout without header
  if (pathname === '/login') {
    return <>{children}</>;
  }

  return (
    <>
      <Header onSearch={hasSearch ? openSearch : undefined} />
      <main>
        {isPublicRoute ? (
          children
        ) : (
          <ProtectedRoute>{children}</ProtectedRoute>
        )}
      </main>
      {/* Never inside a bar: a bar's backdrop filter would hold the dialog in its box. */}
      {hasSearch && <SearchDialog ref={searchRef} />}
    </>
  );
}
