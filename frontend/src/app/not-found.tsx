import Link from 'next/link';

// Without this file Next shows its own page, which follows the system's colours.
export default function NotFound() {
  return (
    <div className="min-h-[calc(100vh-4rem)] bg-neutral-900 px-4 py-16 text-center">
      <p className="text-neutral-50">This page does not exist.</p>
      <Link href="/" className="mt-4 inline-block text-blue-400 underline">
        Go to the home page
      </Link>
    </div>
  );
}
