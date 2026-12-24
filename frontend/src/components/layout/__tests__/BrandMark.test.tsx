import { readFileSync } from 'node:fs';
import path from 'node:path';
import { describe, it, expect } from 'vitest';
import { render, screen } from '@testing-library/react';
import { BrandMark } from '../BrandMark';

describe('BrandMark', () => {
  it('has the given name', () => {
    render(<BrandMark label="Investing Companion" />);

    expect(screen.getByRole('img', { name: 'Investing Companion' })).toBeInTheDocument();
  });

  it('is hidden from assistive technology without a name', () => {
    const { container } = render(<BrandMark className="h-6 w-6" />);
    const svg = container.querySelector('svg');

    expect(svg).toHaveAttribute('aria-hidden', 'true');
    expect(svg).not.toHaveAttribute('role');
    expect(svg).toHaveClass('h-6', 'w-6');
  });

  it('draws the same shape as the brand file', () => {
    const file = readFileSync(
      path.join(__dirname, '../../../../../docs/brand/mark.svg'),
      'utf8'
    );
    const original = new DOMParser().parseFromString(file, 'image/svg+xml').querySelector('path');
    const { container } = render(<BrandMark />);
    const drawn = container.querySelector('path');

    expect(original).not.toBeNull();
    expect(drawn?.getAttribute('d')).toBe(original?.getAttribute('d'));
    expect(drawn?.getAttribute('fill')).toBe(original?.getAttribute('fill'));
  });
});
