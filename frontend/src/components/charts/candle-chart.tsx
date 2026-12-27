import { useEffect, useMemo, useRef, useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { Tag } from 'lucide-react';
import {
  AreaSeries, CandlestickSeries, HistogramSeries, LineSeries, LineStyle, createChart, createSeriesMarkers,
  type IChartApi, type IPrimitivePaneRenderer, type ISeriesApi, type ISeriesPrimitive, type LogicalRange, type SeriesMarker, type UTCTimestamp,
} from 'lightweight-charts';
import type { ChartEvent } from '@/charts/event-markers';
import { api } from '@/lib/api';
import {
  CANDLE_MS, CANDLE_SIZES, axisPrice, candleSizeAllowed, candleStart, candleTimeframes, dailyBoxes, dailyLimits, exactPrice, fillGaps, groupCandles,
  parseCandles, priceStep, resolveCandleSize, withIndicators, type CandleRow, type CandleSize, type DailyBox, type IndicatorCandle,
} from '@/lib/candles';
import { fmt, pctLabel } from '@/lib/format';
import { EVENT_MARKER_COLORS, HEATMAP_LINE_ABOVE, HEATMAP_LINE_BELOW } from '@/lib/theme';
import { TIMEFRAMES, filterByTimeframe, windowedPctChange, type PriceGlowWindow, type TimeframeKey } from '@/lib/timeframe';
import { useIsMobile } from '@/lib/use-is-mobile';
import { useSettings } from '@/lib/use-settings';
import type { GlowSeriesPoint } from './price-glow-chart';
import { TimeframePills } from './timeframe-pills';

const OVERLAYS = [
  ['volume', 'Volume'],
  ['avg20', 'Average 20'],
  ['avg50', 'Average 50'],
  ['bands', 'Bollinger bands'],
  ['drawdown', 'Drawdown'],
  ['box', 'Daily box'],
] as const;
type Overlay = (typeof OVERLAYS)[number][0];

const UTC_DAY = new Intl.DateTimeFormat('en-US', { month: 'short', day: 'numeric', timeZone: 'UTC' });
const UTC_HOUR = new Intl.DateTimeFormat('en-US', { month: 'short', day: 'numeric', hour: 'numeric', timeZone: 'UTC' });
const compact = (v: number) => fmt(v, 0).replace('.00', '').replace(/^-0$/, '0');
/** Markers are off for a chart with no events; a constant, so it never redraws. */
const NO_EVENTS: ChartEvent[] = [];

/** What to draw: `name` labels the chart and keys its cache. */
export interface CandleSource {
  name: string;
  load: () => Promise<{ candles: CandleRow[] }>;
  /** Volume is in dollars unless this is set. */
  volumeUnit?: 'ELIX';
  /** Offer the daily box: only stocks jump at midnight UTC and then hold a range. */
  dailyBox?: boolean;
}
const time = (ms: number) => (ms / 1000) as UTCTimestamp;

/** The canvas cannot read CSS variables, so resolve them to plain colors. */
function cssColor(color: string, alpha = 1): string {
  const triplet = color
    .replace(/var\((--[\w-]+)\)/, (_, name: string) => getComputedStyle(document.documentElement).getPropertyValue(name))
    .match(/[\d.]+/g);
  if (!triplet) return color;
  const [h, s, l] = triplet;
  return `hsla(${h}, ${s}%, ${l}%, ${alpha})`;
}

const token = (name: string, alpha?: number) => cssColor(`hsl(var(--${name}))`, alpha);

/** Draws the daily boxes and 5% limits behind the candles. Edges can fall inside a
 * 4h candle. `slots` are the candle starts, to keep the visible limits in view. */
function boxPrimitive(chart: IChartApi, series: ISeriesApi<'Candlestick'>, { boxes, limits }: { boxes: DailyBox[]; limits: DailyBox[] }, size: CandleSize, slots: number[]): ISeriesPrimitive {
  const line = token('azure-500');
  const fill = token('azure-500', 0.1);
  const x = (ms: number) => {
    const start = candleStart(ms, size);
    const middle = chart.timeScale().timeToCoordinate(time(start));
    return middle === null ? null : middle + ((ms - start) / CANDLE_MS[size] - 0.5) * chart.timeScale().options().barSpacing;
  };
  const view = {
    zOrder: () => 'bottom' as const,
    renderer: (): IPrimitivePaneRenderer => ({
      draw: (target) =>
        target.useMediaCoordinateSpace(({ context }) => {
          context.font = '10px "IBM Plex Mono", ui-monospace, monospace';
          context.textAlign = 'right'; // the midnight candle would cover it on the left
          context.strokeStyle = line;
          context.save();
          context.globalAlpha = 0.55;
          context.setLineDash([4, 4]);
          for (const day of limits) {
            const left = x(day.from);
            const right = x(day.to - 1);
            if (left === null || right === null) continue;
            for (const y of [series.priceToCoordinate(day.high), series.priceToCoordinate(day.low)]) {
              if (y === null) continue;
              context.beginPath();
              context.moveTo(left, y);
              context.lineTo(right, y);
              context.stroke();
            }
          }
          context.restore();
          for (const box of boxes) {
            const left = x(box.from);
            const right = x(box.to - 1); // the last moment inside the final hour
            const top = series.priceToCoordinate(box.high);
            const bottom = series.priceToCoordinate(box.low);
            if (left === null || right === null || top === null || bottom === null) continue;
            context.fillStyle = fill;
            context.fillRect(left, top, right - left, bottom - top);
            context.strokeRect(left, top, right - left, bottom - top);
            if (right - left < 40) continue;
            context.fillStyle = line;
            context.fillText(`${((box.high / box.low - 1) * 100).toFixed(1)}%`, right - 2, top - 4);
          }
        }),
    }),
  };
  return {
    paneViews: () => [view],
    autoscaleInfo: (first, last) => {
      const start = slots[Math.max(0, Math.ceil(first))];
      const end = slots[Math.min(slots.length - 1, Math.floor(last))];
      const seen = limits.filter((day) => day.to > start && day.from <= end);
      return seen.length ? { priceRange: { minValue: Math.min(...seen.map((d) => d.low)), maxValue: Math.max(...seen.map((d) => d.high)) } } : null;
    },
  };
}

/** Candles for one market, on TradingView's lightweight-charts (the one
 * owner-approved exception to the Bklit-only rule; its credit is on About).
 * Same contract as PriceGlowChart, so the page can swap one for the other:
 * `data` must be memoized, and the hero follows the picked window, not panning. */
export function CandleChart({ source, data, defaultTimeframe, onWindowChange, events = NO_EVENTS }: {
  source: CandleSource;
  data: GlowSeriesPoint[];
  defaultTimeframe: TimeframeKey;
  onWindowChange: (window: PriceGlowWindow) => void;
  events?: ChartEvent[];
}) {
  const isMobile = useIsMobile();
  const { enabledTimeframes, showEventMarkers, refresh: refreshSettings } = useSettings();
  const candles = useQuery({
    queryKey: ['candles', source.name],
    queryFn: source.load,
    staleTime: 5 * 60_000, // a refetch redraws the chart and would undo panning
  });
  const timeframes = candleTimeframes(enabledTimeframes);
  const [pickedTimeframe, setPickedTimeframe] = useState<TimeframeKey | null>(null);
  const wanted = pickedTimeframe ?? defaultTimeframe;
  const timeframe = timeframes.includes(wanted) ? wanted : timeframes[0];
  const [pickedSize, setPickedSize] = useState<CandleSize | null>(null);
  const size = resolveCandleSize(pickedSize, timeframe);
  const [on, setOn] = useState<Record<Overlay, boolean>>({ volume: false, avg20: false, avg50: false, bands: false, drawdown: false, box: false });
  const [hovered, setHovered] = useState<number | null>(null);
  const [togglingMarkers, setTogglingMarkers] = useState(false);
  const box = useRef<HTMLDivElement | null>(null);
  // Where the user panned or zoomed to, kept while the window and size stay the same.
  const view = useRef<{ key: string; range: LogicalRange | null }>({ key: '', range: null });

  const onWindowChangeRef = useRef(onWindowChange);
  useEffect(() => {
    onWindowChangeRef.current = onWindowChange;
  });
  useEffect(() => {
    onWindowChangeRef.current({ kind: 'preset', timeframe, pctChange: windowedPctChange(filterByTimeframe(data, timeframe)) });
  }, [data, timeframe]);

  const hours = useMemo(() => parseCandles(candles.data?.candles ?? []), [candles.data]);
  const rows = useMemo(() => withIndicators(groupCandles(hours, size)), [hours, size]);
  const boxFits = CANDLE_MS[size] < CANDLE_MS['1d'];
  const boxes = useMemo(() => (source.dailyBox && on.box && boxFits ? { boxes: dailyBoxes(hours), limits: dailyLimits(hours) } : null), [source.dailyBox, on.box, boxFits, hours]);
  const eventsByCandle = useMemo(() => {
    const map = new Map<number, ChartEvent[]>();
    if (!showEventMarkers) return map;
    for (const event of events) {
      // Same rule as the line chart: whale trades would swamp the ALL view.
      if (timeframe === 'ALL' && event.kind === 'whale-trade') continue;
      const t = candleStart(event.timestamp.getTime(), size);
      map.set(t, [...(map.get(t) ?? []), event]);
    }
    return map;
  }, [events, showEventMarkers, size, timeframe]);

  const lower = (on.volume ? 1 : 0) + (on.drawdown ? 1 : 0);
  const height = (isMobile ? 270 : 380) + lower * 90;

  useEffect(() => {
    if (!box.current || rows.length < 2) return;
    const up = cssColor(HEATMAP_LINE_ABOVE);
    const down = cssColor(HEATMAP_LINE_BELOW);
    const grid = token('obsidian-700');
    const muted = token('haze-400');
    const chart = createChart(box.current, {
      autoSize: true,
      layout: {
        attributionLogo: false, // credited on the About page instead
        background: { color: 'transparent' },
        textColor: token('dust-500'),
        fontFamily: '"IBM Plex Mono", ui-monospace, monospace',
        fontSize: 11,
        panes: { separatorColor: grid, enableResize: false },
      },
      grid: { vertLines: { visible: false }, horzLines: { color: grid } },
      rightPriceScale: { borderVisible: false, entireTextOnly: true },
      timeScale: { borderVisible: false, timeVisible: CANDLE_MS[size] < CANDLE_MS['1d'], minBarSpacing: 0.05 },
      crosshair: {
        mode: 0,
        vertLine: { color: muted, labelBackgroundColor: grid },
        horzLine: { color: muted, labelBackgroundColor: grid },
      },
      handleScroll: { vertTouchDrag: false }, // a finger moving up or down scrolls the page
    });
    const slots = fillGaps(rows, size);
    const line = (key: 'avg20' | 'avg50' | 'bandHigh' | 'bandLow' | 'drawdown') =>
      slots.map(({ t, candle }) => (candle?.[key] == null ? { time: time(t) } : { time: time(t), value: candle[key] }));
    const quiet = { priceLineVisible: false, lastValueVisible: false, crosshairMarkerVisible: false } as const;

    const price = chart.addSeries(CandlestickSeries, {
      upColor: up, downColor: down, wickUpColor: up, wickDownColor: down, borderVisible: false,
      priceFormat: { type: 'custom', formatter: axisPrice, minMove: priceStep(rows) },
    });
    price.setData(slots.map(({ t, candle }) =>
      candle ? { time: time(t), open: candle.o, high: candle.h, low: candle.l, close: candle.c } : { time: time(t) }));

    if (boxes) price.attachPrimitive(boxPrimitive(chart, price, boxes, size, slots.map((s) => s.t)));
    if (on.bands) {
      for (const key of ['bandHigh', 'bandLow'] as const) {
        chart.addSeries(LineSeries, { ...quiet, color: token('azure-500', 0.5), lineWidth: 1 }).setData(line(key));
      }
    }
    if (on.avg20) chart.addSeries(LineSeries, { ...quiet, color: token('parchment-100'), lineWidth: 2 }).setData(line('avg20'));
    if (on.avg50) {
      chart.addSeries(LineSeries, { ...quiet, color: token('azure-500'), lineWidth: 2, lineStyle: LineStyle.Dashed }).setData(line('avg50'));
    }

    let pane = 1;
    if (on.volume) {
      // Buying is drawn at the full total, selling over it, so they read as stacked.
      const volumeLabel = (v: number) => (source.volumeUnit ? compact(v) : `$${compact(v)}`);
      const format = { priceFormat: { type: 'custom', formatter: volumeLabel, minMove: 1 }, priceLineVisible: false, lastValueVisible: false } as const;
      const known = rows.filter((r) => r.buy !== null && r.sell !== null);
      chart.addSeries(HistogramSeries, { ...format, color: cssColor(HEATMAP_LINE_ABOVE, 0.75) }, pane)
        .setData(known.map((r) => ({ time: time(r.t), value: (r.buy ?? 0) + (r.sell ?? 0) })));
      chart.addSeries(HistogramSeries, { ...format, color: down }, pane)
        .setData(known.map((r) => ({ time: time(r.t), value: r.sell ?? 0 })));
      pane += 1;
    }
    if (on.drawdown) {
      chart.addSeries(AreaSeries, {
        ...quiet, lineColor: down, lineWidth: 1, topColor: 'transparent', bottomColor: cssColor(HEATMAP_LINE_BELOW, 0.2),
        invertFilledArea: true, priceFormat: { type: 'custom', formatter: (v: number) => `${v.toFixed(0)}%` },
      }, pane).setData(line('drawdown'));
    }
    chart.panes().forEach((p, i) => p.setStretchFactor(i === 0 ? (isMobile ? 250 : 350) : 90));

    const have = new Set(rows.map((r) => r.t));
    createSeriesMarkers(price, [...eventsByCandle].filter(([t]) => have.has(t)).sort(([a], [b]) => a - b)
      .map(([t, list]): SeriesMarker<UTCTimestamp> => ({
        time: time(t), position: 'aboveBar', shape: 'circle', size: 0.6,
        color: cssColor(list.every((e) => e.kind === list[0].kind) ? EVENT_MARKER_COLORS[list[0].kind] : 'hsl(var(--haze-400))'),
      })));

    const span = TIMEFRAMES.find((x) => x.key === timeframe)?.windowMs ?? null;
    const last = slots.length - 1;
    const first = span === null ? 0 : Math.max(0, slots.findIndex((s) => s.t + CANDLE_MS[size] > hours[hours.length - 1].t - span));
    const key = `${timeframe} ${size}`;
    const kept = view.current.key === key ? view.current.range : null;
    chart.timeScale().setVisibleLogicalRange(kept ?? { from: first - 0.5, to: last + 0.5 });

    chart.subscribeCrosshairMove((move) => setHovered(typeof move.time === 'number' ? move.time * 1000 : null));
    return () => {
      setHovered(null);
      view.current = { key, range: chart.timeScale().getVisibleLogicalRange() };
      chart.remove();
    };
  }, [rows, hours, size, timeframe, on, isMobile, eventsByCandle, boxes, source.volumeUnit]);

  if (candles.isError) return <Message tone="error">Couldn't load candles. Try refreshing.</Message>;
  if (candles.isLoading) return <Message>loading…</Message>;
  if (rows.length < 2) return <Message>not enough data yet</Message>;

  const shown = rows.find((r) => r.t === hovered) ?? rows[rows.length - 1];
  const volumeStart = rows.find((r) => r.buy !== null)?.t;
  const span = TIMEFRAMES.find((x) => x.key === timeframe)?.windowMs ?? Infinity;
  const volumeStartsInside = volumeStart !== undefined && volumeStart > rows[0].t && volumeStart > hours[hours.length - 1].t - span;
  const toggleMarkers = async () => {
    setTogglingMarkers(true);
    try {
      await api.updateSettings({ show_event_markers: !showEventMarkers });
      refreshSettings();
    } finally {
      setTogglingMarkers(false);
    }
  };

  return (
    <div className={isMobile ? '-mx-3' : undefined}>
      <Readout candle={shown} drawdown={on.drawdown} events={eventsByCandle.get(shown.t) ?? []} size={size} volumeUnit={source.volumeUnit} />
      <div aria-label={`${source.name} candle chart`} ref={box} role="img" style={{ height }} />
      {on.volume && volumeStartsInside && (
        <p className="mt-1 text-center font-mono text-[11px] text-dust-500">No volume data before {UTC_DAY.format(volumeStart)}</p>
      )}

      {boxes && (
        <p className="mt-1 text-center font-mono text-[11px] text-dust-500">
          Box: the range from 01:00 to 08:00 UTC, held for the rest of the day. None if over 8%.
          {boxes.limits.length > 0 && ' Dashed: 5% above and below the midnight UTC price, where it usually stalls.'}
        </p>
      )}

      <div className="mt-3 flex flex-wrap items-center justify-center gap-2">
        <TimeframePills enabled={timeframes} isMobile={isMobile} onSelect={setPickedTimeframe} selected={timeframe} />
        <div aria-label="Candle size" className="tabs" role="group">
          <Pill isMobile={isMobile} onClick={() => setPickedSize(null)} pressed={pickedSize !== size}>Auto</Pill>
          {CANDLE_SIZES.map((key) => (
            <Pill disabled={!candleSizeAllowed(key, timeframe)} isMobile={isMobile} key={key} onClick={() => setPickedSize(key)} pressed={pickedSize === size && key === size}>
              {key}
            </Pill>
          ))}
        </div>
      </div>
      <div className="mt-2 flex justify-center">
        <div aria-label="Chart overlays" className="tabs max-w-full flex-wrap justify-center" role="group">
          {OVERLAYS.filter(([key]) => key !== 'box' || source.dailyBox).map(([key, label]) => (
            <Pill disabled={key === 'box' && !boxFits} isMobile={isMobile} key={key} onClick={() => setOn((v) => ({ ...v, [key]: !v[key] }))} pressed={on[key]}>{label}</Pill>
          ))}
          {events !== NO_EVENTS && (
            <Pill disabled={togglingMarkers} isMobile={isMobile} label={showEventMarkers ? 'Hide event markers' : 'Show event markers'} onClick={toggleMarkers} pressed={showEventMarkers}>
              <Tag className="h-3.5 w-3.5" />
            </Pill>
          )}
        </div>
      </div>
    </div>
  );
}

function Message({ children, tone }: { children: string; tone?: 'error' }) {
  return (
    <div className={`flex h-[200px] items-center justify-center text-[13px] ${tone ? 'text-haze-400' : 'text-muted-foreground'}`}>{children}</div>
  );
}

function Pill({ children, pressed, onClick, disabled, label, isMobile }: {
  children: React.ReactNode; pressed: boolean; onClick: () => void; disabled?: boolean; label?: string; isMobile: boolean;
}) {
  return (
    <button
      aria-label={label}
      aria-pressed={pressed}
      aria-selected={pressed}
      className={`tab disabled:pointer-events-none disabled:opacity-35 ${isMobile ? 'px-2 text-[10px]' : ''}`}
      disabled={disabled}
      onClick={onClick}
      style={{ textTransform: 'none' }}
      type="button"
    >
      {children}
    </button>
  );
}

function Readout({ candle, size, drawdown, events, volumeUnit }: {
  candle: IndicatorCandle; size: CandleSize; drawdown: boolean; events: ChartEvent[]; volumeUnit?: 'ELIX';
}) {
  const change = (candle.c / candle.o - 1) * 100;
  const when = (CANDLE_MS[size] < CANDLE_MS['1d'] ? UTC_HOUR : UTC_DAY).format(candle.t);
  const stats: [string, string][] = [
    ['Open', exactPrice(candle.o)], ['High', exactPrice(candle.h)], ['Low', exactPrice(candle.l)], ['Close', exactPrice(candle.c)],
  ];
  if (candle.buy !== null && candle.sell !== null) {
    const volume = fmt(candle.buy + candle.sell, 1);
    stats.push(['Volume', volumeUnit ? `${volume} ${volumeUnit}` : `$${volume}`]);
  }
  if (drawdown) stats.push(['From high', pctLabel(candle.drawdown) ?? '']);
  return (
    <div className="mb-2 min-h-[36px] font-mono text-[11px] leading-[18px] text-muted-foreground">
      <span className="mr-3">{when} UTC · {size}</span>
      {stats.map(([label, value]) => (
        <span className="mr-3 inline-block" key={label}>{label} <span className="text-foreground">{value}</span></span>
      ))}
      <span style={{ color: change < 0 ? HEATMAP_LINE_BELOW : HEATMAP_LINE_ABOVE }}>{pctLabel(change)}</span>
      {events.map((event, i) => (
        <span className="block truncate" key={i}>{event.label} · {event.detail}</span>
      ))}
    </div>
  );
}
