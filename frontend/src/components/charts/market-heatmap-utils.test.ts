import { describe, expect, it } from 'vitest';
import {
  fitTickerLabel, foldTail, getPopBounds, hslToString, medianOrFallback, momentumHsl,
  nearestTileInDirection, percentileOrFallback, tileStyle, type TileInfo,
} from './market-heatmap-utils';

describe('momentumHsl', () => {
  it('returns grey for null (no data)', () => {
    expect(momentumHsl(null)).toEqual({ h: 208, s: 15, l: 18 });
  });

  it('pins hue to red for a loss, ramping saturation/lightness with magnitude', () => {
    const small = momentumHsl(-2);
    const big = momentumHsl(-18);
    expect(small.h).toBe(4);
    expect(big.h).toBe(4);
    expect(big.s).toBeGreaterThan(small.s);
  });

  it('pins hue to green for a gain', () => {
    expect(momentumHsl(10).h).toBe(140);
  });

  it('clamps beyond +/-CLAMP_PCT to the same color as the clamp itself', () => {
    expect(momentumHsl(500)).toEqual(momentumHsl(20));
    expect(momentumHsl(-500)).toEqual(momentumHsl(-20));
  });
});

describe('tileStyle', () => {
  it('is a flat momentum fill with no halo', () => {
    expect(tileStyle(18)).toEqual({ background: hslToString(momentumHsl(18)) });
    expect(tileStyle(null)).toEqual({ background: hslToString(momentumHsl(null)) });
  });
});

describe('medianOrFallback', () => {
  it('returns the median of strictly-positive values', () => {
    expect(medianOrFallback([1, 5, 3], 99)).toBe(3);
  });

  it('ignores non-positive values', () => {
    expect(medianOrFallback([-5, 0, 7], 99)).toBe(7);
  });

  it('returns the fallback when no positive values exist', () => {
    expect(medianOrFallback([0, -1, -2], 99)).toBe(99);
  });
});

describe('percentileOrFallback', () => {
  it('returns a high-quantile positive value (nearest-rank)', () => {
    expect(percentileOrFallback([1, 2, 3, 4, 5, 6, 7, 8, 9, 10], 0.8, 99)).toBe(9);
  });

  it('ignores non-positive values', () => {
    expect(percentileOrFallback([-5, 0, 4, 8], 0.5, 99)).toBe(8);
  });

  it('returns the fallback when no positive values exist', () => {
    expect(percentileOrFallback([0, -1, -2], 0.9, 99)).toBe(99);
  });

  it('keeps a lone huge outlier from setting the bound', () => {
    // the regression case: one artifact pct among many small real movers
    const values = [...Array<number>(20).fill(3), 2_389_729_506];
    expect(percentileOrFallback(values, 0.9, 99)).toBe(3);
  });
});

describe('getPopBounds', () => {
  it('grows right/down from a tile near the top-left', () => {
    const { popX, popY } = getPopBounds(10, 10, 50, 50, 1000, 800);
    expect(popX).toBe(10);
    expect(popY).toBe(10);
  });

  it('grows left/up from a tile near the bottom-right, keeping the far edge fixed', () => {
    const { popX, popY, popW, popH } = getPopBounds(900, 700, 50, 50, 1000, 800);
    expect(popX).toBe(900 - (popW - 50));
    expect(popY).toBe(700 - (popH - 50));
  });

  it('never shrinks below the tile’s own size', () => {
    const { popW, popH } = getPopBounds(0, 0, 500, 400, 1000, 800);
    expect(popW).toBe(500);
    expect(popH).toBe(400);
  });
});

function tile(overrides: Partial<TileInfo>): TileInfo {
  return {
    tile: { ticker: overrides.tile?.ticker ?? 't' } as TileInfo['tile'],
    x: 0, y: 0, w: 10, h: 10, pct: null, background: '', tickerLabel: null, showPct: false,
    ...overrides,
  };
}

describe('nearestTileInDirection', () => {
  it('finds the closest tile to the right, favoring same-row over diagonal', () => {
    const from = tile({ x: 0, y: 0, w: 10, h: 10 });
    const sameRow = tile({ x: 20, y: 0, w: 10, h: 10 });
    const diagonal = tile({ x: 15, y: 40, w: 10, h: 10 });
    const result = nearestTileInDirection(from, 'ArrowRight', [from, sameRow, diagonal]);
    expect(result).toBe(sameRow);
  });

  it('excludes tiles behind the cursor', () => {
    const from = tile({ x: 100, y: 0, w: 10, h: 10 });
    const behind = tile({ x: 0, y: 0, w: 10, h: 10 });
    expect(nearestTileInDirection(from, 'ArrowRight', [from, behind])).toBeNull();
  });

  it('returns null when no other tiles exist', () => {
    const from = tile({ x: 0, y: 0 });
    expect(nearestTileInDirection(from, 'ArrowDown', [from])).toBeNull();
  });
});

describe('fitTickerLabel', () => {
  const font = '700 13px -apple-system, sans-serif';

  it('returns the full ticker when it already fits', () => {
    expect(fitTickerLabel('AB', 1000, font)).toBe('AB');
  });

  it('returns null when even the minimum truncation would not fit', () => {
    expect(fitTickerLabel('VERYLONGTICKERNAME', 1, font)).toBeNull();
  });

  it('truncates with an ellipsis when partial width is available', () => {
    const result = fitTickerLabel('VERYLONGTICKERNAME', 40, font);
    expect(result === null || result.endsWith('…')).toBe(true);
  });
});

describe('foldTail', () => {
  const tile = (ticker: string, liq: number) => ({
    ticker, name: ticker, price: 1, liquidity_elix: liq,
    pct_change_1h: null, pct_change_6h: null, pct_change_12h: null, pct_change_1d: null,
    pct_change_7d: null, pct_change_30d: null, pct_change_all: null,
  });
  const byLiq = (t: { liquidity_elix: number | null }) => t.liquidity_elix ?? 0;

  it('keeps the top `cap` by size and folds the rest into one sentinel tile', () => {
    const tiles = [tile('A', 5), tile('B', 50), tile('C', 1), tile('D', 20), tile('E', 2)];
    const { shown, more } = foldTail(tiles, 2, byLiq, '__more__');
    expect(shown.map((t) => t.ticker)).toEqual(['B', 'D']);
    expect(more).toMatchObject({ ticker: '__more__', name: '3 more', liquidity_elix: 8, pct_change_7d: null });
  });

  it('never folds a single leftover tile (no "+1 more")', () => {
    const tiles = [tile('A', 3), tile('B', 2), tile('C', 1)];
    expect(foldTail(tiles, 2, byLiq, '__more__')).toEqual({ shown: tiles, more: null });
  });
});
