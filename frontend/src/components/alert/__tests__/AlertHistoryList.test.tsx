import { describe, it, expect } from 'vitest';
import { render, screen } from '@testing-library/react';
import { AlertHistoryList } from '../AlertHistoryList';

describe('the alert history table', () => {
  it('draws the focus ring of its scroll box inside, because the card cuts off what is outside', () => {
    const { container } = render(
      <AlertHistoryList
        history={[
          {
            id: 1,
            alert_id: 7,
            triggered_at: '2026-08-10T15:00:00Z',
            triggered_value: 205,
            threshold_value: 200,
            notification_sent: true,
            notification_channel: 'discord',
            notification_error: null,
          },
        ]}
      />
    );

    const box = screen.getByRole('table').parentElement;
    // jsdom draws nothing: this proves the class, not the picture.
    expect(box).toHaveClass('overflow-x-auto', '[--focus-offset:-2px]');
    expect(box?.parentElement).toHaveClass('overflow-hidden');
    // The box alone, nothing around or inside it.
    expect([...container.querySelectorAll('[class*="--focus-offset"]')]).toEqual([box]);
  });
});
