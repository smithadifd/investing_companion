import { describe, it, expect, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import { contrast, shownColour } from '@/test/colours';
import { DemoBanner } from '../DemoBanner';

vi.mock('@/lib/demo', () => ({
  DEMO_MODE: true,
  DEMO_REPO_URL: 'https://example.com/source',
}));

describe('the demo banner', () => {
  it.each([
    ['sentence', () => screen.getByText(/^Demo Mode/)],
    ['link', () => screen.getByRole('link', { name: /View source/ })],
  ])('has a readable %s', (_part, find) => {
    render(<DemoBanner />);
    const text = find();

    expect(
      contrast(shownColour('text', text), shownColour('bg', text))
    ).toBeGreaterThanOrEqual(4.5);
  });
});
