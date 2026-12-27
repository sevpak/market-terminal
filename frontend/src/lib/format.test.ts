import { describe, expect, it } from 'vitest';
import { formatAxisNumber } from './format';

describe('formatAxisNumber', () => {
  it('removes insignificant trailing zeroes without losing meaningful precision', () => {
    expect(formatAxisNumber(20, 4)).toBe('20');
    expect(formatAxisNumber(12.5, 4)).toBe('12.5');
    expect(formatAxisNumber(0.02, 4)).toBe('0.02');
    expect(formatAxisNumber(0.0025, 4)).toBe('0.0025');
    expect(formatAxisNumber(0.0000002, 4)).toBe('2.00e-7');
    expect(formatAxisNumber(800000000000, 4)).toBe('800B');
    expect(formatAxisNumber(1234, 4)).toBe('1.23K');
  });
});
