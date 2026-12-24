'use client';

// Replaces the root layout when it fails, so it brings its own html element and
// styles. Without this file Next shows its own page, which follows the system's
// colours.
import './globals.css';

export default function GlobalError({ reset }: { reset: () => void }) {
  return (
    <html lang="en" className="dark">
      <body className="min-h-screen bg-neutral-900 px-4 py-16 text-center text-neutral-50">
        <p>Something went wrong and this page could not be shown.</p>
        <button
          type="button"
          onClick={() => reset()}
          className="mt-4 rounded-lg bg-blue-600 px-4 py-2 text-sm font-medium text-white"
        >
          Try again
        </button>
      </body>
    </html>
  );
}
