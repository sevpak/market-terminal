export type TimeframeKey =
  | '10MIN' | '30MIN' | '1H' | '3H' | '6H' | '12H' | '1D'
  | '7D' | '30D' | '60D' | '3M' | '6M' | '1Y' | 'ALL';

export interface TimeframeSeriesPoint {
  date: Date;
  value: number;
}

const MINUTE_MS = 60 * 1000;
const HOUR_MS = 60 * MINUTE_MS;
const DAY_MS = 24 * HOUR_MS;

/** Ordered for display (left to right). `windowMs: null` means "no
 * filtering" (the full series). `defaultEnabled` marks the seven windows
 * that ship on for every account and render as inline pills; the rest are
 * opt-in via Settings and render inside the overflow menu
 * (components/charts/timeframe-pills.tsx). Calendar-length windows use the
 * same fixed-day approximation 7D/30D already use -- 3M is 90 days and 6M
 * is 182 days, not real calendar months, which is accurate enough for a
 * chart-window filter and keeps every entry a plain constant. The key
 * strings are uppercase-safe on purpose: `.tab` sets
 * `text-transform: uppercase` and the pill renders the raw key, so a
 * lowercase `30m`/`3m` pair would render indistinguishably. */
export const TIMEFRAMES: { key: TimeframeKey; windowMs: number | null; defaultEnabled: boolean }[] = [
  { key: '10MIN', windowMs: 10 * MINUTE_MS, defaultEnabled: false },
  { key: '30MIN', windowMs: 30 * MINUTE_MS, defaultEnabled: false },
  { key: '1H', windowMs: HOUR_MS, defaultEnabled: true },
  { key: '3H', windowMs: 3 * HOUR_MS, defaultEnabled: false },
  { key: '6H', windowMs: 6 * HOUR_MS, defaultEnabled: true },
  { key: '12H', windowMs: 12 * HOUR_MS, defaultEnabled: true },
  { key: '1D', windowMs: DAY_MS, defaultEnabled: true },
  { key: '7D', windowMs: 7 * DAY_MS, defaultEnabled: true },
  { key: '30D', windowMs: 30 * DAY_MS, defaultEnabled: true },
  { key: '60D', windowMs: 60 * DAY_MS, defaultEnabled: false },
  { key: '3M', windowMs: 90 * DAY_MS, defaultEnabled: false },
  { key: '6M', windowMs: 182 * DAY_MS, defaultEnabled: false },
  { key: '1Y', windowMs: 365 * DAY_MS, defaultEnabled: false },
  { key: 'ALL', windowMs: null, defaultEnabled: true },
];

/** The seven windows every account gets until it opts into more -- exactly
 * today's set, so an account that never opens Settings (and any logged-out
 * visitor) sees the pill row unchanged. */
export const DEFAULT_ENABLED_TIMEFRAMES: TimeframeKey[] = TIMEFRAMES.filter((t) => t.defaultEnabled).map((t) => t.key);

/** The effective starting window for a chart. Precedence: the account's
 * stored default if it is still enabled, else the caller's own `fallback`
 * if that is enabled (this is what keeps every route's existing '7D'/'ALL'
 * behaviour byte-identical), else the first enabled window in TIMEFRAMES
 * order. Client-side only: the server keeps default_chart_timeframe and
 * enabled_chart_timeframes independently validated, with no cross-field
 * rule between them, so a stored default that later falls out of the
 * enabled set is resolved here rather than rejected there. */
export function resolveTimeframe(stored: string | null, enabled: TimeframeKey[], fallback: TimeframeKey): TimeframeKey {
  const on = new Set<string>(enabled);
  if (stored !== null && on.has(stored)) return stored as TimeframeKey;
  if (on.has(fallback)) return fallback;
  return TIMEFRAMES.find((t) => on.has(t.key))?.key ?? fallback;
}

/** Filters to points within `windowMs` of the *last* point's timestamp
 * (not `Date.now()`) -- so this still behaves sensibly for a series whose
 * most recent point is itself stale (e.g. an unwatched player/token that
 * hasn't been polled recently). `data` is assumed sorted ascending by
 * date. */
export function filterByTimeframe<T extends TimeframeSeriesPoint>(data: T[], key: TimeframeKey): T[] {
  const windowMs = TIMEFRAMES.find((t) => t.key === key)?.windowMs ?? null;
  if (windowMs === null || data.length === 0) return data;
  const cutoff = data[data.length - 1].date.getTime() - windowMs;
  return data.filter((p) => p.date.getTime() >= cutoff);
}

const DEFAULT_DENSIFY_GAP_MS = 15 * 60 * 1000; // below this, a gap is normal polling cadence, not real inactivity
const DEFAULT_DENSIFY_STEP_MS = 15 * 60 * 1000; // insert a synthetic held-flat point roughly this often across a real gap
const DEFAULT_DENSIFY_MAX_POINTS_PER_GAP = 300; // safety cap so one pathological gap can't blow up point count

/** Inserts synthetic "held flat" points into any gap between two
 * consecutive real points wider than `maxGapMs`, carrying the EARLIER
 * point's exact value forward at `stepMs` intervals. Not a guess: the
 * backend's per-entity history dedups (`db.store_player`/equivalent with
 * `dedup_snapshot=True`) only skip writing a new row when the polled
 * value is IDENTICAL to the last one stored, so a real gap between two
 * surviving points means the value was genuinely constant that whole
 * time (confirmed live investigating a "why does this player's chart go
 * choppy" report -- see docs/operations-and-data-notes.md). Filling that
 * stretch with same-value points makes hover/tooltip interaction smooth
 * across real inactivity instead of jumping straight to the next real
 * point, and incidentally keeps ANY curve type (including the default
 * `curveMonotoneX`) rendering flat there instead of a fabricated climb,
 * since a monotone curve between two identical y-values can't overshoot.
 * `data` must be sorted ascending by date. */
export function densifyFlatGaps<T extends TimeframeSeriesPoint>(
  data: T[],
  {
    maxGapMs = DEFAULT_DENSIFY_GAP_MS,
    stepMs = DEFAULT_DENSIFY_STEP_MS,
    maxPointsPerGap = DEFAULT_DENSIFY_MAX_POINTS_PER_GAP,
  }: { maxGapMs?: number; stepMs?: number; maxPointsPerGap?: number } = {},
): T[] {
  if (data.length < 2) return data;
  const result: T[] = [data[0]];
  for (let i = 1; i < data.length; i++) {
    const prev = data[i - 1];
    const curr = data[i];
    const gapMs = curr.date.getTime() - prev.date.getTime();
    if (gapMs > maxGapMs) {
      const steps = Math.min(Math.floor(gapMs / stepMs), maxPointsPerGap);
      for (let s = 1; s <= steps; s++) {
        const t = prev.date.getTime() + s * stepMs;
        if (t >= curr.date.getTime()) break;
        result.push({ ...prev, date: new Date(t) });
      }
    }
    result.push(curr);
  }
  return result;
}

/** First-vs-last pct change over just the visible slice. */
export function windowedPctChange(visible: TimeframeSeriesPoint[]): number | null {
  if (visible.length < 2) return null;
  const first = visible[0].value;
  const last = visible[visible.length - 1].value;
  if (first === 0) return null;
  return ((last - first) / first) * 100;
}

/** "over 7D" / "over all time" -- the hero delta pill's `meta` text on
 * every page whose chart has a timeframe selector (Dashboard, Token
 * Detail, Player Detail), so the pill always says what window its %
 * change actually covers instead of leaving it ambiguous. */
export function timeframeLabel(key: TimeframeKey): string {
  return key === 'ALL' ? 'over all time' : `over ${key}`;
}

/** Reported by PriceGlowChart via `onWindowChange` whenever the selected
 * window changes -- either a preset timeframe pill or a drag-committed
 * custom date range (issue #368). */
export type PriceGlowWindow =
  | { kind: 'preset'; timeframe: TimeframeKey; pctChange: number | null }
  | { kind: 'custom'; start: Date; end: Date; pctChange: number | null };

/** Keeps points within the inclusive [start, end] range. `data` is assumed
 * sorted ascending by date, same contract as `filterByTimeframe`. */
export function filterByDateRange<T extends TimeframeSeriesPoint>(data: T[], start: Date, end: Date): T[] {
  const startMs = start.getTime();
  const endMs = end.getTime();
  return data.filter((p) => p.date.getTime() >= startMs && p.date.getTime() <= endMs);
}

/** Single branch point so every PriceGlowChart consumer's window-derived
 * stats (HIGH/LOW/etc.) handle a drag-committed custom range the same way
 * a preset timeframe pill already does, instead of each caller
 * reimplementing the `kind === 'custom'` check. */
export function filterByWindow<T extends TimeframeSeriesPoint>(data: T[], chartWindow: PriceGlowWindow): T[] {
  return chartWindow.kind === 'custom' ? filterByDateRange(data, chartWindow.start, chartWindow.end) : filterByTimeframe(data, chartWindow.timeframe);
}

/** "7D" / "CUSTOM" -- short form used in "`${x} HIGH`" / "`${x} LOW`" stat
 * labels, and as the hero delta pill's parenthesized `meta` text. */
export function windowShortLabel(chartWindow: PriceGlowWindow): string {
  return chartWindow.kind === 'custom' ? 'CUSTOM' : chartWindow.timeframe;
}

export interface VolumeSeriesPoint {
  date: Date;
  volume: number | null;
}

/** Reconstructs total volume traded within the selected window from a
 * cumulative, periodically-resetting counter (stock_prices.volume /
 * gem_prices.volume_today -- an in-game "day" total, confirmed live to
 * reset roughly once a day but NOT at a fixed UTC time, e.g. DMND's own
 * history resets at 01:35, 03:21, 00:03... on different days). Sums a
 * per-poll delta instead of bucketing by calendar day: each point's
 * contribution is the increase since the previous poll, or -- if the
 * counter went down -- the new value itself, since a reset just happened
 * and the whole current value accrued since then. That makes the total
 * correct across any reset boundary without needing to know where
 * "midnight" falls, and this is the general form of the "as of that
 * poll" approximation `stock_price_history_for`'s own high/low fields
 * already accept (day_high/day_low aren't a true OHLC candle either).
 * `data` must be sorted ascending by date, same contract as
 * `filterByWindow`. Returns null when there's no data or nothing crosses
 * two consecutive polls inside the window (rather than a misleading 0). */
export function windowedVolume(data: VolumeSeriesPoint[], chartWindow: PriceGlowWindow): number | null {
  if (data.length < 2) return null;
  let startMs: number;
  let endMs: number;
  if (chartWindow.kind === 'custom') {
    startMs = chartWindow.start.getTime();
    endMs = chartWindow.end.getTime();
  } else {
    const windowMs = TIMEFRAMES.find((t) => t.key === chartWindow.timeframe)?.windowMs ?? null;
    endMs = data[data.length - 1].date.getTime();
    startMs = windowMs === null ? -Infinity : endMs - windowMs;
  }

  let total = 0;
  let any = false;
  for (let i = 1; i < data.length; i++) {
    const time = data[i].date.getTime();
    if (time < startMs || time > endMs) continue;
    const volume = data[i].volume;
    const prevVolume = data[i - 1].volume;
    if (volume == null || prevVolume == null) continue;
    total += volume >= prevVolume ? volume - prevVolume : volume;
    any = true;
  }
  return any ? total : null;
}
