import { describe, it, expect } from 'vitest';
import { render, screen } from '@testing-library/react';
import { PulseRow } from '../PulseRow';

describe('PulseRow', () => {
  it('sets the symbol, and only the symbol, in the symbol typeface', () => {
    const { container } = render(
      <ul>
        <PulseRow symbol="NET" name="Cloudflare" stale={false} value="$100.00" change="+1.00%" />
      </ul>
    );

    expect(screen.getByText('NET')).toHaveClass('font-symbol');
    expect(container.querySelectorAll('.font-symbol')).toHaveLength(1);
  });
});
