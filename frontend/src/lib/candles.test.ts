import { describe, expect, it } from 'vitest';
import {
  axisPrice, candleSizeAllowed, candleTimeframes, dailyBoxes, dailyLimits, exactPrice, fillGaps, groupCandles, parseCandles, priceStep,
  resolveCandleSize, withIndicators, type Candle,
} from './candles';

const at = (iso: string, over: Partial<Candle> = {}): Candle => ({ t: Date.parse(iso), o: 10, h: 12, l: 9, c: 11, buy: null, sell: null, ...over });

describe('groupCandles', () => {
  it('keeps first open, last close, extremes, and sums only known volume', () => {
    const day = groupCandles([
      at('2026-11-29T09:00:00Z', { o: 5 }),
      at('2026-11-29T10:00:00Z', { h: 20, buy: 3, sell: 1 }),
      at('2026-11-29T23:00:00Z', { l: 2, c: 7, buy: 4, sell: 2 }),
      at('2026-11-30T00:00:00Z'),
    ], '1d');
    expect(day).toEqual([
      { t: Date.parse('2026-11-29T00:00:00Z'), o: 5, h: 20, l: 2, c: 7, buy: 7, sell: 3 },
      { t: Date.parse('2026-11-30T00:00:00Z'), o: 10, h: 12, l: 9, c: 11, buy: null, sell: null },
    ]);
  });

  it('starts weeks on Monday', () => {
    const weeks = groupCandles([at('2026-12-20T23:00:00Z'), at('2026-12-21T00:00:00Z')], '1w');
    expect(weeks.map((w) => new Date(w.t).toISOString().slice(0, 10))).toEqual(['2026-12-14', '2026-12-21']);
  });

  it('does not change its input and accepts nothing', () => {
    const hours = [at('2026-12-21T00:00:00Z'), at('2026-12-21T01:00:00Z', { h: 99 })];
    groupCandles(hours, '1d');
    expect(hours[0].h).toBe(12);
    expect(withIndicators(groupCandles(parseCandles([]), '1d'))).toEqual([]);
  });
});

describe('withIndicators', () => {
  const run = (closes: number[]) => withIndicators(closes.map((c, i) => ({ t: i, o: c, h: c, l: c, c, buy: null, sell: null })));

  it('matches hand-worked averages and bands', () => {
    const rows = run(Array.from({ length: 20 }, (_, i) => i + 1)); // mean 10.5, population variance 33.25
    expect(rows[18].avg20).toBeNull();
    expect(rows[19].avg20).toBe(10.5);
    expect(rows[19].bandHigh).toBeCloseTo(10.5 + 2 * Math.sqrt(33.25));
    expect(rows[19].bandLow).toBeCloseTo(10.5 - 2 * Math.sqrt(33.25));
    expect(rows[19].avg50).toBeNull();
    expect(run(Array(50).fill(4))[49]).toMatchObject({ avg50: 4, bandHigh: 4, bandLow: 4 });
  });

  it('measures drawdown from the highest high so far', () => {
    expect(run([10, 8, 12, 9]).map((r) => Math.round(r.drawdown))).toEqual([0, -20, 0, -25]);
  });
});

it('fillGaps leaves empty slots for missing hours', () => {
  const slots = fillGaps([at('2026-11-06T14:00:00Z'), at('2026-11-06T17:00:00Z')], '1h');
  expect(slots.map((s) => s.candle !== null)).toEqual([true, false, false, true]);
});

it('candle sizes follow the window', () => {
  expect(resolveCandleSize(null, '1D')).toBe('1h');
  expect(resolveCandleSize(null, '7D')).toBe('4h');
  expect(resolveCandleSize(null, 'ALL')).toBe('1d');
  expect(resolveCandleSize('1w', '60D')).toBe('1w');
  expect(resolveCandleSize('1w', '7D')).toBe('4h'); // too few candles: back to automatic
  expect(candleSizeAllowed('1w', '30D')).toBe(false);
  expect(candleSizeAllowed('1w', 'ALL')).toBe(true);
});

it('offers day-plus windows even when only short ones are enabled', () => {
  expect(candleTimeframes(['1H', '7D', 'ALL'])).toEqual(['7D', 'ALL']);
  expect(candleTimeframes(['1H'])).toEqual(['1D', '7D', '30D', 'ALL']);
});

describe('price labels', () => {
  it('stay readable from tiny token prices to stock prices', () => {
    expect([1.61264154e-9, 0.0000270001507, 0.0148011737, 28.7999, 1363.902].map(exactPrice))
      .toEqual(['1.6126e-9', '0.000027', '0.014801', '28.80', '1,363.90']);
    expect([0.0000270001507, 0.0148011737, 28.7999, 1363.902].map(axisPrice)).toEqual(['0.000027', '0.0148', '28.7999', '1,364']);
  });

  it('picks an axis step finer than the lowest price', () => {
    expect(priceStep([{ l: 1363 }])).toBe(1e-4);
    expect(priceStep([{ l: 5 }, { l: 0.000027 }])).toBe(1e-8);
  });
});

describe('dailyBoxes', () => {
  const day = (last: number, over: (h: number) => Partial<Candle> = () => ({})) =>
    Array.from({ length: last + 1 }, (_, h) => at(`2026-12-20T${String(h).padStart(2, '0')}:00:00Z`, { o: 101, h: 104, l: 100, c: 102, ...over(h) }));

  it('uses 01:00 to 08:00 only, so a later break or the midnight jump does not stretch it', () => {
    expect(dailyBoxes(day(23, (h) => (h === 0 ? { l: 80 } : h === 8 ? { l: 90 } : {}))))
      .toEqual([{ from: Date.parse('2026-12-20T01:00:00Z'), to: Date.parse('2026-12-21T00:00:00Z'), low: 100, high: 104 }]);
  });

  it('waits for 08:00, needs every morning hour, and skips wide days', () => {
    expect(dailyBoxes(day(7))).toEqual([]);
    expect(dailyBoxes(day(8))).toHaveLength(1);
    expect(dailyBoxes(day(23).filter((_, h) => h !== 4))).toEqual([]);
    expect(dailyBoxes(day(23, (h) => (h === 3 ? { h: 109 } : {})))).toEqual([]);
  });
});

describe('dailyLimits', () => {
  const day = (date: number, reach: number, last = 23) =>
    Array.from({ length: last + 1 }, (_, h) => at(`2026-12-${date}T${String(h).padStart(2, '0')}:00:00Z`, { o: 100, h: 100 * (1 + reach), l: 99, c: 100 }));

  it('draws 5% either side of the midnight open, today included', () => {
    const got = dailyLimits([...day(20, 0.052), ...day(21, 0.052), ...day(22, 0.01, 2)]);
    expect(got).toHaveLength(3);
    expect(got[2]).toMatchObject({ from: Date.parse('2026-12-22T00:00:00Z'), to: Date.parse('2026-12-22T03:00:00Z') });
    expect(got[2].low).toBeCloseTo(95);
    expect(got[2].high).toBeCloseTo(105);
  });

  it('is empty for a stock that does not stall near 5%, or a day without its midnight hour', () => {
    expect(dailyLimits([...day(20, 0.3), ...day(21, 0.09)])).toEqual([]);
    expect(dailyLimits([...day(20, 0.052), ...day(21, 0.052).slice(1)])).toHaveLength(1);
  });
});
