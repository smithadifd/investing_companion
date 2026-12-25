'use client';

import { DEMO_MODE, DEMO_REPO_URL } from '@/lib/demo';
import { ExternalLink } from 'lucide-react';

/** All of the banner's colours, so that this one line changes them. */
const BANNER_COLOURS = 'border-b border-ghost bg-raised text-primary';

export function DemoBanner() {
  if (!DEMO_MODE) return null;

  return (
    <div className={`${BANNER_COLOURS} text-sm text-center py-1.5 px-4 flex items-center justify-center gap-2 shrink-0`}>
      <span>Demo Mode — data resets weekly.</span>
      <a
        href={DEMO_REPO_URL}
        target="_blank"
        rel="noopener noreferrer"
        className="inline-flex items-center gap-1 underline underline-offset-2"
      >
        View source on GitHub <ExternalLink className="h-3 w-3" />
      </a>
    </div>
  );
}
