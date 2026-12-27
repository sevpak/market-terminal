import { describe, expect, it } from 'vitest';
import { searchAlwaysOpenQuery, shouldEnableStockSearch } from './entity-search';

describe('shouldEnableStockSearch', () => {
  it('enables stock search for a non-admin with Stocks access', () => {
    expect(shouldEnableStockSearch(true, true)).toBe(true);
  });

  it('keeps stock search disabled outside the Stocks mode', () => {
    expect(shouldEnableStockSearch(false, true)).toBe(false);
  });
});

describe('searchAlwaysOpenQuery', () => {
  // Both pinned against live `getBoundingClientRect` measurements in an
  // iframe at the exact width (task-19-report.md fix round 2): the pill is
  // still a circle one step below each of these and clears the settings
  // gear by ~17px at it.
  it('tracks the mode nav a one-mode session actually renders', () => {
    expect(searchAlwaysOpenQuery(126)).toBe('(min-width: 834px)');
  });

  it('still lands on the shipped 1250 for an owner’s five-mode nav', () => {
    expect(searchAlwaysOpenQuery(540)).toBe('(min-width: 1248px)');
  });
});
