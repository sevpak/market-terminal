import { describe, expect, it } from 'vitest';
import { bucketFlow, bucketHoursFor, signedCash, type FlowPoint } from './players-institutions-utils';

const at = (iso: string, player: number | null, institutional: number | null): FlowPoint => ({
  date: new Date(iso), value: 0, player, institutional,
});

describe('bucketFlow', () => {
  it('sums nets into UTC-aligned buckets and keeps all-null buckets null', () => {
    const out = bucketFlow([
      at('2026-12-01T00:00:00Z', 1, -10),
      at('2026-12-01T03:00:00Z', 2, null),
      at('2026-12-01T04:00:00Z', null, null),
      at('2026-12-01T05:00:00Z', -5, 7),
    ], 4);
    expect(out.map((b) => b.date.toISOString())).toEqual(['2026-12-01T00:00:00.000Z', '2026-12-01T04:00:00.000Z']);
    expect(out[0]).toMatchObject({ player: 3, institutional: -10 });
    expect(out[1]).toMatchObject({ player: -5, institutional: 7 });
    expect(bucketFlow([at('2026-12-01T04:00:00Z', null, null)], 4)[0].player).toBeNull();
  });

  it('passes hourly data through and picks bucket sizes by span', () => {
    const pts = [at('2026-12-01T00:00:00Z', 1, 1)];
    expect(bucketFlow(pts, 1)).toBe(pts);
    expect([bucketHoursFor(24), bucketHoursFor(169), bucketHoursFor(193), bucketHoursFor(721), bucketHoursFor(745)]).toEqual([1, 1, 4, 4, 24]);
  });

  it('formats signed cash without colour cues', () => {
    expect(signedCash(1200)).toBe('+$1.20K');
    expect(signedCash(-3)).toBe('−$3.00');
    expect(signedCash(null)).toBe('—');
  });
});
