import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import type { Mock } from 'vitest';
import type { IChartApi, ISeriesApi } from 'lightweight-charts';
import { LineSeries, CandlestickSeries, HistogramSeries, createChart } from 'lightweight-charts';
import { render as renderBare } from '@testing-library/react';
import { render } from '@/test/utils';
import { Providers } from '@/app/providers';
import { AdvancedChart } from '../AdvancedChart';
import type { OHLCVData, TechnicalIndicators } from '@/lib/api/types';

vi.mock('lightweight-charts', async (importOriginal) => {
  const actual = await importOriginal<typeof import('lightweight-charts')>();
  return {
    ...actual,
    createChart: vi.fn(),
  };
});

interface MockChartHandle {
  addSeries: Mock;
  timeScale: Mock;
  applyOptions: Mock;
  remove: Mock;
}

interface MockSeriesHandle {
  setData: Mock;
  priceScale: Mock;
}

describe('AdvancedChart series construction', () => {
  const sampleData: OHLCVData[] = [
    {
      timestamp: '2026-09-01T10:00:00',
      open: '150.00',
      high: '155.00',
      low: '149.00',
      close: '154.00',
      volume: 10000,
    },
  ];

  let mockChart: MockChartHandle;
  let mockSeries: MockSeriesHandle;

  beforeEach(() => {
    vi.clearAllMocks();
    mockSeries = {
      setData: vi.fn(),
      priceScale: vi.fn().mockReturnValue({ applyOptions: vi.fn() }),
    };
    mockChart = {
      addSeries: vi.fn().mockReturnValue(mockSeries as unknown as ISeriesApi<'Line'>),
      timeScale: vi.fn().mockReturnValue({
        fitContent: vi.fn(),
        getVisibleRange: vi.fn(),
        setVisibleRange: vi.fn(),
        subscribeVisibleTimeRangeChange: vi.fn(),
        unsubscribeVisibleTimeRangeChange: vi.fn(),
      }),
      applyOptions: vi.fn(),
      remove: vi.fn(),
    };
    vi.mocked(createChart).mockReturnValue(mockChart as unknown as IChartApi);
  });

  it('adds LineSeries and HistogramSeries when chartType is line', () => {
    render(<AdvancedChart data={sampleData} chartType="line" showRSI={false} showMACD={false} />);

    expect(mockChart.addSeries).toHaveBeenCalledWith(
      LineSeries,
      expect.objectContaining({ color: '#3b82f6', lineWidth: 2 })
    );
    expect(mockChart.addSeries).toHaveBeenCalledWith(
      HistogramSeries,
      expect.objectContaining({ priceScaleId: 'volume' })
    );
    expect(mockChart.addSeries).not.toHaveBeenCalledWith(CandlestickSeries, expect.anything());
  });

  it('adds CandlestickSeries and HistogramSeries when chartType is candlestick', () => {
    render(<AdvancedChart data={sampleData} chartType="candlestick" showRSI={false} showMACD={false} />);

    expect(mockChart.addSeries).toHaveBeenCalledWith(
      CandlestickSeries,
      expect.objectContaining({ upColor: '#22c55e', downColor: '#ef4444' })
    );
    expect(mockChart.addSeries).toHaveBeenCalledWith(
      HistogramSeries,
      expect.objectContaining({ priceScaleId: 'volume' })
    );
    expect(mockChart.addSeries).not.toHaveBeenCalledWith(LineSeries, expect.anything());
  });

  describe('with a stored light theme and the system on light', () => {
    const series = [1];
    const technicals: TechnicalIndicators = {
      timestamps: [sampleData[0].timestamp],
      closes: series,
      sma_20: series,
      sma_50: series,
      sma_200: series,
      ema_12: series,
      ema_26: series,
      rsi: series,
      macd: series,
      macd_signal: series,
      macd_histogram: series,
      bb_upper: series,
      bb_middle: series,
      bb_lower: series,
    };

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

    it('draws the price, RSI and MACD charts in the dark colours', () => {
      renderBare(<AdvancedChart data={sampleData} technicals={technicals} />, { wrapper: Providers });

      const calls = vi.mocked(createChart).mock.calls;
      // Price, RSI and MACD are each their own chart.
      expect(new Set(calls.map(([container]) => container)).size).toBe(3);
      for (const [, options] of calls) {
        expect(options).toMatchObject({
          layout: { background: { color: '#171717' }, textColor: '#9ca3af' },
          grid: { vertLines: { color: '#374151' }, horzLines: { color: '#374151' } },
          rightPriceScale: { borderColor: '#374151' },
          timeScale: { borderColor: '#374151' },
        });
      }
    });
  });
});
