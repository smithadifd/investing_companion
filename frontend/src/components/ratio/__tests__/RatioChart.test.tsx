import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import type { Mock } from 'vitest';
import type { IChartApi, ISeriesApi } from 'lightweight-charts';
import { LineSeries, createChart } from 'lightweight-charts';
import { render as renderBare } from '@testing-library/react';
import { render } from '@/test/utils';
import { Providers } from '@/app/providers';
import { RatioChart } from '../RatioChart';
import type { Ratio } from '@/lib/api/types';

vi.mock('lightweight-charts', async (importOriginal) => {
  const actual = await importOriginal<typeof import('lightweight-charts')>();
  return {
    ...actual,
    createChart: vi.fn(),
  };
});

vi.mock('@/lib/hooks/useRatio', () => ({
  useRatioHistory: vi.fn().mockReturnValue({
    data: {
      ratio: {
        id: '1',
        name: 'Gold / Silver',
        numerator_symbol: 'GLD',
        denominator_symbol: 'SLV',
      },
      period: '1y',
      current_value: 12.5,
      change_1d: 0.1,
      change_1w: 0.5,
      change_1m: 1.2,
      history: [
        {
          timestamp: '2026-09-01T00:00:00',
          ratio_value: 12.2,
          numerator_price: 122,
          denominator_price: 10,
        },
      ],
    },
    isLoading: false,
    error: null,
  }),
}));

interface MockChartHandle {
  addSeries: Mock;
  timeScale: Mock;
  applyOptions: Mock;
  remove: Mock;
}

interface MockSeriesHandle {
  setData: Mock;
  createPriceLine: Mock;
}

describe('RatioChart series construction', () => {
  const sampleRatio: Ratio = {
    id: 1,
    name: 'Gold / Silver',
    description: null,
    category: 'Commodities',
    numerator_symbol: 'GLD',
    denominator_symbol: 'SLV',
    is_system: false,
    is_favorite: false,
    created_at: '2026-01-01T00:00:00',
    updated_at: '2026-09-01T00:00:00',
  };

  let mockChart: MockChartHandle;
  let mockSeries: MockSeriesHandle;

  beforeEach(() => {
    vi.clearAllMocks();
    mockSeries = {
      setData: vi.fn(),
      createPriceLine: vi.fn(),
    };
    mockChart = {
      addSeries: vi.fn().mockReturnValue(mockSeries as unknown as ISeriesApi<'Line'>),
      timeScale: vi.fn().mockReturnValue({ fitContent: vi.fn() }),
      applyOptions: vi.fn(),
      remove: vi.fn(),
    };
    vi.mocked(createChart).mockReturnValue(mockChart as unknown as IChartApi);
  });

  it('constructs ratio line using addSeries(LineSeries, ...)', () => {
    render(<RatioChart ratio={sampleRatio} />);

    expect(mockChart.addSeries).toHaveBeenCalledWith(
      LineSeries,
      expect.objectContaining({
        color: '#3b82f6',
        lineWidth: 2,
      })
    );
  });

  describe('with a stored light theme and the system on light', () => {
    beforeEach(() => {
      localStorage.setItem('theme', 'light');
      vi.stubGlobal(
        'matchMedia',
        vi.fn((query: string) => ({
          matches: query.includes('light'),
          media: query,
          addListener: vi.fn(),
          removeListener: vi.fn(),
          addEventListener: vi.fn(),
          removeEventListener: vi.fn(),
        }))
      );
    });

    afterEach(() => {
      localStorage.clear();
      vi.unstubAllGlobals();
    });

    it('draws the chart in the dark colours', () => {
      renderBare(<RatioChart ratio={sampleRatio} />, { wrapper: Providers });

      const calls = vi.mocked(createChart).mock.calls;
      expect(calls.length).toBeGreaterThan(0);
      for (const [, options] of calls) {
        expect(options).toMatchObject({
          layout: { background: { color: '#171717' }, textColor: '#a3a3a3' },
          grid: { vertLines: { color: '#404040' }, horzLines: { color: '#404040' } },
          rightPriceScale: { borderColor: '#404040' },
          timeScale: { borderColor: '#404040' },
        });
      }
    });
  });
});
