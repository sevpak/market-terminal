import { describe, expect, it } from 'vitest';
import { selectEvenlySpacedIndices } from './x-axis';

describe('selectEvenlySpacedIndices', () => {
  it('keeps ticks evenly spaced when data points are unevenly sampled', () => {
    const indices = selectEvenlySpacedIndices(100, 5, {
      resolveXPx: (index) => index * index,
    });
    const gaps = indices.slice(1).map((index, i) => index * index - indices[i] * indices[i]);

    expect(Math.max(...gaps) - Math.min(...gaps)).toBeLessThan(200);
  });
});
