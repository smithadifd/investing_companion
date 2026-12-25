import { describe, it, expect } from 'vitest';
import { render, screen } from '@testing-library/react';
import { StockCard, StockCardCompact } from '../StockCard';

const stock = { symbol: 'AAPL', name: 'Apple Inc.', price: 205, changePercent: 1.2 };

describe('the link around a stock card', () => {
  // jsdom draws nothing: this proves the class, not the picture.
  it.each([
    ['StockCard', StockCard],
    ['StockCardCompact', StockCardCompact],
  ])('is a block in %s, so that the focus ring has a box to go around', (_name, Card) => {
    render(<Card {...stock} />);
    expect(screen.getByRole('link')).toHaveClass('block');
  });
});
