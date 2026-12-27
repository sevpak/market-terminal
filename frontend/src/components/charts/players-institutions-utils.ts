import { fmt } from '@/lib/format';

/** One hour (or bucket) of the game's own reported net cash flow, split into
 * real players and institutional (AI) traders. `value` is a dummy so the
 * point satisfies TimeframeSeriesPoint for filterByWindow. */
export interface FlowPoint {
  date: Date;
  value: number;
  player: number | null;
  institutional: number | null;
}

const HOUR_MS = 60 * 60 * 1000;

/** Bucket size that keeps the bar count legible: hourly through the 7D
 * window, 4h through 30D, daily beyond. Thresholds sit a day above 7d/30d
 * because a window filter includes its boundary hour (7D = 169+ points). */
export function bucketHoursFor(hourCount: number): number {
  return hourCount <= 192 ? 1 : hourCount <= 744 ? 4 : 24;
}

/** Sums nets into UTC-aligned `hours`-wide buckets. A bucket whose inputs are
 * all null stays null (no data), not 0. `points` must be ascending. */
export function bucketFlow(points: FlowPoint[], hours: number): FlowPoint[] {
  if (hours <= 1) return points;
  const size = hours * HOUR_MS;
  const out: FlowPoint[] = [];
  let key = NaN;
  for (const p of points) {
    const k = Math.floor(p.date.getTime() / size);
    if (k !== key) {
      key = k;
      out.push({ date: new Date(k * size), value: 0, player: null, institutional: null });
    }
    const b = out[out.length - 1];
    if (p.player != null) b.player = (b.player ?? 0) + p.player;
    if (p.institutional != null) b.institutional = (b.institutional ?? 0) + p.institutional;
  }
  return out;
}

/** "+$1.20K" / "−$340.00" / "—". Sign carries direction (no red/green). */
export function signedCash(v: number | null | undefined): string {
  if (v == null) return '—';
  return `${v < 0 ? '−' : '+'}$${fmt(Math.abs(v))}`;
}
