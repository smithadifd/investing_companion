import { describe, it, expect, vi } from 'vitest';
import { fireEvent, render, screen } from '@testing-library/react';
import { CreateEventModal } from '../CreateEventModal';

vi.mock('@/lib/hooks/useEvents', () => ({
  useCreateEvent: () => ({ mutateAsync: vi.fn(), isPending: false }),
}));

const MARKS = {
  Low: 'border-neutral-500',
  Medium: 'border-yellow-500',
  High: 'border-red-500',
};

describe('the importance of a new event', () => {
  // The focus rule empties Tailwind's ring, so a ring cannot say which one is chosen.
  it.each(Object.keys(MARKS))('marks %s as chosen with a border, not with a ring', (chosen) => {
    render(<CreateEventModal onClose={vi.fn()} onSuccess={vi.fn()} />);
    fireEvent.click(screen.getByRole('button', { name: chosen }));

    for (const [level, mark] of Object.entries(MARKS)) {
      const button = screen.getByRole('button', { name: level });
      // All three have the width, so choosing another one moves nothing.
      expect(button).toHaveClass('border-2');
      expect(button.classList.contains(mark)).toBe(level === chosen);
      expect(button.classList.contains('border-transparent')).toBe(level !== chosen);
      expect(button.className).not.toMatch(/(^|[\s:])ring(-|\s|$)/);
    }
  });
});
