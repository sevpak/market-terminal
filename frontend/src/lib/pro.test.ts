import { describe, expect, it } from 'vitest';
import { formatProRemaining } from './pro';

describe('formatProRemaining', () => {
  const now = new Date('2026-03-01T00:00:00.000Z');

  it('shows days + hours when more than a day is left', () => {
    expect(formatProRemaining(new Date('2026-03-13T04:00:00.000Z'), now)).toBe('in 12d 4h');
  });

  it('drops to hours + minutes under a day', () => {
    expect(formatProRemaining(new Date('2026-03-01T03:12:00.000Z'), now)).toBe('in 3h 12m');
  });

  it('drops to minutes under an hour', () => {
    expect(formatProRemaining(new Date('2026-03-01T00:08:40.000Z'), now)).toBe('in 8m');
  });

  it('rounds sub-minute remainders down to "in 0m"', () => {
    expect(formatProRemaining(new Date('2026-03-01T00:00:30.000Z'), now)).toBe('in 0m');
  });

  it('returns "expired" for a past or exactly-now date', () => {
    expect(formatProRemaining(new Date('2026-02-27T00:00:00.000Z'), now)).toBe('expired');
    expect(formatProRemaining(now, now)).toBe('expired');
  });

  it('returns "expired" for an invalid date rather than "in NaNd NaNh"', () => {
    expect(formatProRemaining(new Date('nonsense'), now)).toBe('expired');
  });
});
