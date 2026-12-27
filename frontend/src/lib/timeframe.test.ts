import { describe, expect, it } from 'vitest';
import {
  DEFAULT_ENABLED_TIMEFRAMES,
  TIMEFRAMES,
  densifyFlatGaps,
  filterByDateRange,
  filterByTimeframe,
  filterByWindow,
  resolveTimeframe,
  windowShortLabel,
  windowedVolume,
} from './timeframe';

const MIN = 60 * 1000;
const point = (minutesFromEpoch: number, value: number) => ({ date: new Date(minutesFromEpoch * MIN), value });
const volPoint = (minutesFromEpoch: number, volume: number | null) => ({ date: new Date(minutesFromEpoch * MIN), volume });

describe('densifyFlatGaps', () => {
  it('leaves normal-cadence data untouched (gaps under the threshold)', () => {
    const data = [point(0, 1), point(5, 2), point(10, 3)];
    expect(densifyFlatGaps(data)).toEqual(data);
  });

  it('inserts held-flat points across a real gap, carrying the earlier value', () => {
    const data = [point(0, 5), point(60, 9)]; // 60min gap, well over the 15min default threshold
    const result = densifyFlatGaps(data);

    expect(result[0]).toEqual(point(0, 5));
    expect(result[result.length - 1]).toEqual(point(60, 9));
    expect(result.length).toBeGreaterThan(2);
    // Every inserted point between the two real ones holds the EARLIER value, not an interpolated one.
    for (const p of result.slice(1, -1)) {
      expect(p.value).toBe(5);
    }
    // Chronologically ordered, never touching or passing the next real point.
    for (let i = 1; i < result.length; i++) {
      expect(result[i].date.getTime()).toBeGreaterThan(result[i - 1].date.getTime());
    }
    expect(result[result.length - 2].date.getTime()).toBeLessThan(point(60, 9).date.getTime());
  });

  it('caps synthetic points per gap so a pathological gap cannot blow up point count', () => {
    const data = [point(0, 1), point(100000, 2)]; // ~69 days
    const result = densifyFlatGaps(data, { maxGapMs: 15 * MIN, stepMs: 15 * MIN, maxPointsPerGap: 10 });
    expect(result.length).toBe(12); // 2 real points + capped 10 synthetic
  });

  it('handles multiple gaps independently in one series', () => {
    const data = [point(0, 1), point(60, 2), point(65, 2), point(200, 3)];
    const result = densifyFlatGaps(data);
    // First gap (0->60) and third gap (65->200) both get densified; the
    // short 60->65 gap does not.
    expect(result[0]).toEqual(point(0, 1));
    expect(result.some((p) => p.date.getTime() === point(60, 2).date.getTime())).toBe(true);
    expect(result.some((p) => p.date.getTime() === point(65, 2).date.getTime())).toBe(true);
    expect(result[result.length - 1]).toEqual(point(200, 3));
    expect(result.length).toBeGreaterThan(data.length);
  });

  it('is a no-op for fewer than two points', () => {
    expect(densifyFlatGaps([])).toEqual([]);
    expect(densifyFlatGaps([point(0, 1)])).toEqual([point(0, 1)]);
  });
});

describe('filterByDateRange', () => {
  it('keeps only points within the inclusive [start, end] range', () => {
    const data = [point(0, 1), point(10, 2), point(20, 3), point(30, 4)];
    const result = filterByDateRange(data, point(10, 0).date, point(20, 0).date);
    expect(result).toEqual([point(10, 2), point(20, 3)]);
  });

  it('returns an empty array when nothing falls in range', () => {
    const data = [point(0, 1), point(10, 2)];
    expect(filterByDateRange(data, point(100, 0).date, point(200, 0).date)).toEqual([]);
  });
});

describe('filterByWindow', () => {
  const data = [point(0, 1), point(10, 2), point(20, 3), point(30, 4)];

  it('delegates to filterByTimeframe for a preset window', () => {
    const window: import('./timeframe').PriceGlowWindow = { kind: 'preset', timeframe: 'ALL', pctChange: null };
    expect(filterByWindow(data, window)).toEqual(data);
  });

  it('delegates to filterByDateRange for a custom window', () => {
    const window: import('./timeframe').PriceGlowWindow = {
      kind: 'custom',
      start: point(10, 0).date,
      end: point(20, 0).date,
      pctChange: null,
    };
    expect(filterByWindow(data, window)).toEqual([point(10, 2), point(20, 3)]);
  });
});

describe('windowedVolume', () => {
  it('sums per-poll deltas within the window from a monotonic counter', () => {
    const data = [volPoint(0, 100), volPoint(10, 150), volPoint(20, 220), volPoint(30, 300)];
    const window: import('./timeframe').PriceGlowWindow = { kind: 'preset', timeframe: 'ALL', pctChange: null };
    // deltas: 50 (0->10), 70 (10->20), 80 (20->30) = 200; first point contributes nothing (no prior poll)
    expect(windowedVolume(data, window)).toBe(200);
  });

  it('treats a decrease as a reset -- the new value is the delta, not a negative', () => {
    const data = [volPoint(0, 90), volPoint(10, 100), volPoint(20, 30), volPoint(30, 80)];
    const window: import('./timeframe').PriceGlowWindow = { kind: 'preset', timeframe: 'ALL', pctChange: null };
    // deltas: 10 (0->10), 30 (10->20, reset), 50 (20->30) = 90
    expect(windowedVolume(data, window)).toBe(90);
  });

  it('only counts deltas whose later poll falls inside a custom window', () => {
    const data = [volPoint(0, 0), volPoint(10, 50), volPoint(20, 120), volPoint(30, 200)];
    const window: import('./timeframe').PriceGlowWindow = {
      kind: 'custom',
      start: volPoint(15, 0).date,
      end: volPoint(30, 0).date,
      pctChange: null,
    };
    // Only the 10->20 (70) and 20->30 (80) deltas land inside [15,30] = 150
    expect(windowedVolume(data, window)).toBe(150);
  });

  it('returns null for fewer than two points', () => {
    const window: import('./timeframe').PriceGlowWindow = { kind: 'preset', timeframe: 'ALL', pctChange: null };
    expect(windowedVolume([], window)).toBeNull();
    expect(windowedVolume([volPoint(0, 5)], window)).toBeNull();
  });
});

describe('windowShortLabel', () => {
  it('formats a preset window using timeframeLabel', () => {
    const window: import('./timeframe').PriceGlowWindow = { kind: 'preset', timeframe: '7D', pctChange: null };
    expect(windowShortLabel(window)).toBe('7D');
  });

  it('formats a custom window as "CUSTOM"', () => {
    const window: import('./timeframe').PriceGlowWindow = {
      kind: 'custom',
      start: point(0, 0).date,
      end: point(10, 0).date,
      pctChange: null,
    };
    expect(windowShortLabel(window)).toBe('CUSTOM');
  });
});

describe('TIMEFRAMES', () => {
  it('lists all fourteen keys in chronological order', () => {
    expect(TIMEFRAMES.map((t) => t.key)).toEqual([
      '10MIN', '30MIN', '1H', '3H', '6H', '12H', '1D',
      '7D', '30D', '60D', '3M', '6M', '1Y', 'ALL',
    ]);
  });

  it('defaults exactly today\'s seven windows to enabled', () => {
    expect(DEFAULT_ENABLED_TIMEFRAMES).toEqual(['1H', '6H', '12H', '1D', '7D', '30D', 'ALL']);
  });

  it('uses the same day-count approximations the backend heatmap windows use', () => {
    const ms = (key: string) => TIMEFRAMES.find((t) => t.key === key)?.windowMs;
    expect(ms('3M')).toBe(90 * 24 * 60 * 60 * 1000);
    expect(ms('6M')).toBe(182 * 24 * 60 * 60 * 1000);
    expect(ms('1Y')).toBe(365 * 24 * 60 * 60 * 1000);
    expect(ms('ALL')).toBeNull();
  });
});

describe('filterByTimeframe on the new windows', () => {
  it('filters relative to the last point for a sub-hour window', () => {
    const data = [point(0, 1), point(45, 2), point(55, 3), point(60, 4)];
    // Cutoff is the LAST point's time minus the window, not Date.now().
    expect(filterByTimeframe(data, '10MIN')).toEqual([point(55, 3), point(60, 4)]);
    expect(filterByTimeframe(data, '30MIN')).toEqual([point(45, 2), point(55, 3), point(60, 4)]);
  });

  it('keeps everything inside a long new window', () => {
    const data = [point(0, 1), point(60 * 24 * 200, 2)]; // 200 days apart
    expect(filterByTimeframe(data, '1Y')).toEqual(data);
    expect(filterByTimeframe(data, '3M')).toEqual([point(60 * 24 * 200, 2)]);
  });
});

describe('resolveTimeframe', () => {
  const seven = DEFAULT_ENABLED_TIMEFRAMES;

  it('keeps the stored default when it is still enabled', () => {
    expect(resolveTimeframe('30D', seven, '7D')).toBe('30D');
  });

  it('falls back to the caller fallback when nothing is stored', () => {
    expect(resolveTimeframe(null, seven, '7D')).toBe('7D');
    expect(resolveTimeframe(null, seven, 'ALL')).toBe('ALL');
  });

  it('falls back to the caller fallback when the stored key was turned off', () => {
    expect(resolveTimeframe('3M', seven, '7D')).toBe('7D');
  });

  it('falls back to the first enabled key in TIMEFRAMES order when the fallback itself is off', () => {
    expect(resolveTimeframe('3M', ['12H', '1H', '6M'], '7D')).toBe('1H');
  });

  it('returns the fallback when the enabled set is empty', () => {
    expect(resolveTimeframe(null, [], '7D')).toBe('7D');
  });

  it('ignores an unrecognised stored value', () => {
    expect(resolveTimeframe('3D', seven, '7D')).toBe('7D');
  });
});
