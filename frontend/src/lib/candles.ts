import { formatAxisNumber } from './format';
import { TIMEFRAMES, type TimeframeKey } from './timeframe';

/** One hourly row of any candles route. Volume is null where unknown. */
export type CandleRow = [start: string, open: number, high: number, low: number, close: number, buy: number | null, sell: number | null];

export interface Candle {
  /** Start of the candle, ms since epoch. */
  t: number;
  o: number;
  h: number;
  l: number;
  c: number;
  buy: number | null;
  sell: number | null;
}

export interface IndicatorCandle extends Candle {
  avg20: number | null;
  avg50: number | null;
  bandHigh: number | null;
  bandLow: number | null;
  /** Percent below the highest high so far (0 or negative). */
  drawdown: number;
}

export const CANDLE_SIZES = ['1h', '4h', '1d', '1w'] as const;
export type CandleSize = (typeof CANDLE_SIZES)[number];

const HOUR_MS = 3_600_000;
const DAY_MS = 24 * HOUR_MS;
export const CANDLE_MS: Record<CandleSize, number> = { '1h': HOUR_MS, '4h': 4 * HOUR_MS, '1d': DAY_MS, '1w': 7 * DAY_MS };
/** The epoch was a Thursday; shift so weeks start on Monday (UTC). */
const WEEK_OFFSET_MS = 4 * DAY_MS;
const MIN_CANDLES = 5;

export function parseCandles(rows: CandleRow[]): Candle[] {
  return rows.map(([start, o, h, l, c, buy, sell]) => ({ t: Date.parse(start), o, h, l, c, buy, sell }));
}

/** Start of the candle that contains `ms`. */
export function candleStart(ms: number, size: CandleSize): number {
  const offset = size === '1w' ? WEEK_OFFSET_MS : 0;
  return Math.floor((ms - offset) / CANDLE_MS[size]) * CANDLE_MS[size] + offset;
}

/** Hourly candles (oldest first) grouped into `size`, in UTC. Volume sums the
 * hours that have it and stays null when none do. */
export function groupCandles(hours: Candle[], size: CandleSize): Candle[] {
  const out: Candle[] = [];
  for (const hour of hours) {
    const t = candleStart(hour.t, size);
    const last = out[out.length - 1];
    if (!last || last.t !== t) {
      out.push({ ...hour, t });
      continue;
    }
    last.h = Math.max(last.h, hour.h);
    last.l = Math.min(last.l, hour.l);
    last.c = hour.c;
    if (hour.buy !== null) last.buy = (last.buy ?? 0) + hour.buy;
    if (hour.sell !== null) last.sell = (last.sell ?? 0) + hour.sell;
  }
  return out;
}

export interface DailyBox {
  /** 01:00 UTC, when the midnight jump is over. */
  from: number;
  /** End of the last hour we have that day. */
  to: number;
  low: number;
  high: number;
}

function byDay(hours: Candle[]): Map<number, Candle[]> {
  const days = new Map<number, Candle[]>();
  for (const hour of hours) {
    const day = candleStart(hour.t, '1d');
    const list = days.get(day);
    if (list) list.push(hour);
    else days.set(day, [hour]);
  }
  return days;
}

const DAY_LIMIT = 0.05;

/** 5% either side of each day's midnight UTC open, where most stocks stall (about
 * 5.2%, 2026-08 to 12). Observed, not a known game rule. Empty for a stock whose
 * usual furthest move is not close to 5% (GOLD, SLVR and the penny stocks). */
export function dailyLimits(hours: Candle[]): DailyBox[] {
  const days = [...byDay(hours)].filter(([day, list]) => list[0].t === day);
  const reach = days
    .filter(([, list]) => list.length === 24)
    .map(([, list]) => Math.max(...list.map((x) => Math.max(x.h / list[0].o - 1, 1 - x.l / list[0].o))))
    .sort((a, b) => a - b);
  const usual = reach[Math.floor(reach.length / 2)] ?? 0;
  if (usual < DAY_LIMIT - 0.01 || usual > DAY_LIMIT + 0.01) return [];
  return days.map(([day, list]) => ({
    from: day, to: list[list.length - 1].t + HOUR_MS, low: list[0].o * (1 - DAY_LIMIT), high: list[0].o * (1 + DAY_LIMIT),
  }));
}

const BOX_SET_HOUR = 8;
const MAX_BOX = 0.08;

/** The range from 01:00 to 08:00 UTC, held for the rest of the day. It never uses
 * a later price, so a day that breaks out shows it. No box before 08:00, on a day
 * with a missing morning hour, or when the range is over 8%. */
export function dailyBoxes(hours: Candle[]): DailyBox[] {
  return [...byDay(hours)].flatMap(([day, list]) => {
    const set = day + BOX_SET_HOUR * HOUR_MS;
    const morning = list.filter((x) => x.t >= day + HOUR_MS && x.t < set);
    const last = list[list.length - 1].t;
    if (morning.length < BOX_SET_HOUR - 1 || last < set) return [];
    const low = Math.min(...morning.map((x) => x.l));
    const high = Math.max(...morning.map((x) => x.h));
    return high / low - 1 > MAX_BOX ? [] : [{ from: day + HOUR_MS, to: last + HOUR_MS, low, high }];
  });
}

const mean = (values: number[]) => values.reduce((sum, v) => sum + v, 0) / values.length;

/** Averages (20, 50), Bollinger bands (20, 2 standard deviations) and drawdown.
 * Always run on the full history, then crop, so a value never depends on the
 * visible window. */
export function withIndicators(candles: Candle[]): IndicatorCandle[] {
  const closes = candles.map((x) => x.c);
  let peak = 0;
  return candles.map((candle, i) => {
    peak = Math.max(peak, candle.h);
    const last20 = i >= 19 ? closes.slice(i - 19, i + 1) : null;
    const avg20 = last20 && mean(last20);
    const spread = last20 && avg20 !== null ? 2 * Math.sqrt(mean(last20.map((v) => (v - avg20) ** 2))) : null;
    return {
      ...candle,
      avg20,
      avg50: i >= 49 ? mean(closes.slice(i - 49, i + 1)) : null,
      bandHigh: avg20 !== null && spread !== null ? avg20 + spread : null,
      bandLow: avg20 !== null && spread !== null ? avg20 - spread : null,
      drawdown: (candle.c / peak - 1) * 100,
    };
  });
}

/** Every candle slot from first to last; null where there is no data, so a
 * gap takes up its real width on the chart. */
export function fillGaps<T extends { t: number }>(candles: T[], size: CandleSize): { t: number; candle: T | null }[] {
  const out: { t: number; candle: T | null }[] = [];
  for (const candle of candles) {
    const last = out[out.length - 1];
    if (last) for (let t = last.t + CANDLE_MS[size]; t < candle.t; t += CANDLE_MS[size]) out.push({ t, candle: null });
    out.push({ t: candle.t, candle });
  }
  return out;
}

const windowMs = (key: TimeframeKey) => TIMEFRAMES.find((x) => x.key === key)?.windowMs ?? null;

/** Candles need a day or more. An account with only shorter windows enabled
 * gets the standard ones. */
export function candleTimeframes(enabled: TimeframeKey[]): TimeframeKey[] {
  const long = enabled.filter((key) => (windowMs(key) ?? Infinity) >= DAY_MS);
  return long.length ? long : ['1D', '7D', '30D', 'ALL'];
}

export function candleSizeAllowed(size: CandleSize, timeframe: TimeframeKey): boolean {
  const ms = windowMs(timeframe);
  return ms === null || ms / CANDLE_MS[size] >= MIN_CANDLES;
}

export function resolveCandleSize(picked: CandleSize | null, timeframe: TimeframeKey): CandleSize {
  if (picked && candleSizeAllowed(picked, timeframe)) return picked;
  return timeframe === '1D' ? '1h' : timeframe === '7D' ? '4h' : '1d';
}

const significant = (v: number, digits: number) =>
  Math.abs(v) < 1e-6 && v !== 0 ? v.toExponential(digits - 1) : v.toLocaleString('en-US', { maximumSignificantDigits: digits });

/** Full price, unlike fmt()'s 1.82K: a candle's open and close are often that
 * close. Token prices go down to 0.000000002, so below 1 it counts digits. */
export function exactPrice(v: number): string {
  return v < 1 ? significant(v, 5) : v.toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: v < 10 ? 4 : 2 });
}

export function axisPrice(v: number): string {
  if (Math.abs(v) < 1) return significant(v, 4);
  return v >= 100 ? v.toLocaleString('en-US', { maximumFractionDigits: 0 }) : formatAxisNumber(v, 4);
}

/** Smallest price step the axis may use: too coarse and a tiny price has no
 * ticks, finer than axisPrice's 4 digits and labels repeat. */
export function priceStep(candles: { l: number }[]): number {
  const low = candles.reduce((min, x) => Math.min(min, x.l), 1);
  return Number(`1e${Math.max(-15, Math.min(-4, Math.floor(Math.log10(low)) - 3))}`);
}
