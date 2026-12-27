import { describe, expect, it } from 'vitest';
import { hasReportedSellSideSpread } from './gem-structure-utils';

describe('hasReportedSellSideSpread', () => {
  it('returns false when the upstream adjustment is zero or unavailable', () => {
    expect(hasReportedSellSideSpread([0, 0, 0])).toBe(false);
    expect(hasReportedSellSideSpread([null, null, null])).toBe(false);
  });

  it('returns true when at least one adjustment is non-zero', () => {
    expect(hasReportedSellSideSpread([0, 0.25, 0.5])).toBe(true);
  });
});
