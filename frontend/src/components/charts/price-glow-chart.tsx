import { useCallback, useEffect, useId, useMemo, useRef, useState } from 'react';
import { Crosshair, Tag, X } from 'lucide-react';
import { AreaChart, Area, ChartBrush } from '@/charts/area-chart';
import { Grid } from '@/charts/grid';
import { XAxis } from '@/charts/x-axis';
import { YAxis } from '@/charts/y-axis';
import { ChartTooltip } from '@/charts/tooltip';
import { weekdayDateTimeFmt } from '@/charts/chart-formatters';
import type { ChartSelection } from '@/charts/use-chart-interaction';
import { api } from '@/lib/api';
import { fmt, formatAxisNumber } from '@/lib/format';
import { HEATMAP_LINE_ABOVE, HEATMAP_LINE_BELOW, momentumGlow, heatmapGlow } from '@/lib/theme';
import { useIsMobile } from '@/lib/use-is-mobile';
import { useSettings } from '@/lib/use-settings';
import {
  densifyFlatGaps,
  filterByDateRange,
  filterByTimeframe,
  windowedPctChange,
  type PriceGlowWindow,
  type TimeframeKey,
} from '@/lib/timeframe';
import { SplitLineGradients } from './split-line-gradients';
import { PriceGlowChrome } from './price-glow-chrome';
import { TimeframePills } from './timeframe-pills';
import { EventMarkers, type ChartEvent } from '@/charts/event-markers';

export interface GlowSeriesPoint {
  date: Date;
  value: number;
}

/** Re-exported so existing `import type { PriceGlowWindow } from
 * '@/components/charts/price-glow-chart'` call sites keep working -- the
 * type itself now lives in lib/timeframe.ts alongside the window-filtering
 * helpers that operate on it (issue #368). */
export type { PriceGlowWindow } from '@/lib/timeframe';

/** The dashboard/token/player price+portfolio chart. Includes a
 * client-side timeframe selector (all data is fetched once by the caller;
 * this component just filters what's already in memory), a Y-axis,
 * Low/High/Last badges, and a mobile-friendly margin/aspect-ratio
 * override. `colorMode` defaults to "momentum" (the no-red
 * palette, one flat color from `momentumGlow` on the visible window's overall
 * pct-change) as a fallback for any future caller that wants that look,
 * but every current caller (Dashboard, Token Detail, Player Detail) opts
 * into "heatmap" (issue #198): the line itself is split in two by a
 * `SplitLineGradients` SVG gradient at the window's *open* price (its first
 * visible point) -- the portion of the line above open renders
 * `HEATMAP_LINE_ABOVE` (lime), the portion below renders
 * `HEATMAP_LINE_BELOW` (the matched red) -- rather than one flat color for
 * the whole line, so a chart that dips below its open and recovers shows
 * both colors in the same line instead of just whichever color the *net*
 * change happens to be. */
export function PriceGlowChart({
  data,
  valueLabel = 'ELIX',
  valueDecimals = 4,
  aspectRatio = '2.6 / 1',
  defaultTimeframe = 'ALL',
  colorMode = 'momentum',
  onWindowChange,
  showRangeFooter = true,
  events,
}: {
  data: GlowSeriesPoint[];
  valueLabel?: string;
  valueDecimals?: number;
  aspectRatio?: string;
  defaultTimeframe?: TimeframeKey;
  /** "momentum" (default) is the no-red palette shared with the
   * rest of the app; "heatmap" is the classic red/green stock-ticker
   * convention, matching market-heatmap.tsx's red/green exception. */
  colorMode?: 'momentum' | 'heatmap';
  /** Called whenever the selected timeframe or its pct-change changes
   * (including once on mount). Omit if the caller doesn't need to track
   * the selected window. */
  onWindowChange?: (window: PriceGlowWindow) => void;
  /** The low/high/last badge row beneath the timeframe pills. Defaults to
   * on (Player Detail's only price chart still relies on it, with no
   * HeroStatsRow of its own). Dashboard and Token Detail pass `false` --
   * their own HeroStatsRow, driven by this same `onWindowChange`, already
   * shows HIGH/LOW for the selected window right above the chart card, so
   * this footer would just repeat it. */
  showRangeFooter?: boolean;
  events?: ChartEvent[];
}) {
  const [timeframe, setTimeframe] = useState<TimeframeKey>(defaultTimeframe);

  // defaultTimeframe starts as the page's hardcoded fallback and is later
  // replaced by the user's saved setting once useSettings() resolves (it's
  // gated behind useAuth(), so it takes two serial round trips) -- re-sync
  // whenever the resolved prop value changes so that late-arriving setting
  // still applies instead of being silently ignored after first mount.
  useEffect(() => {
    setTimeframe(defaultTimeframe);
  }, [defaultTimeframe]);

  // Drag-committed custom range (issue #368). Replaces the active preset
  // pill while set -- one window at a time, same as PriceGlowWindow already
  // models. Local state only: never persisted, always resets to the
  // default preset on navigation/reload.
  const [customRange, setCustomRange] = useState<{ start: Date; end: Date } | null>(null);
  // Mobile-only "Select range" toggle -- gates whether single-finger touch
  // drags a selection or shows the tooltip (see use-chart-interaction.ts).
  // Desktop mouse-drag doesn't need this: no gesture conflict with hover.
  const [isSelectMode, setIsSelectMode] = useState(false);

  const isMobile = useIsMobile();
  const splitGradientBaseId = useId();

  // Account-level, off by default -- a chart with markers on read as
  // cluttered to people who hadn't asked for them (see event-markers.tsx's
  // own history of fixes), so they're opt-in via this toggle rather than
  // always-on. Shared `['settings']` query cache with every other
  // useSettings() consumer (Settings page, route-level defaultTimeframe
  // lookups) -- calling it here too doesn't cost an extra request.
  const { showEventMarkers, enabledTimeframes, refresh: refreshSettings } = useSettings();
  const [togglingMarkers, setTogglingMarkers] = useState(false);
  const handleToggleMarkers = async () => {
    setTogglingMarkers(true);
    try {
      await api.updateSettings({ show_event_markers: !showEventMarkers });
      refreshSettings();
    } finally {
      setTogglingMarkers(false);
    }
  };

  // densifyFlatGaps runs on the already timeframe-filtered (small) slice,
  // not the full unbounded `data` prop -- see its own docstring for why
  // this is safe to treat as "genuinely constant", not a guess.
  const visible = useMemo(
    () =>
      customRange
        ? densifyFlatGaps(filterByDateRange(data, customRange.start, customRange.end))
        : densifyFlatGaps(filterByTimeframe(data, timeframe)),
    [data, timeframe, customRange]
  );

  // Converts committed drag indices (against the currently-visible slice)
  // into an absolute date range. Auto-turns the mobile toggle back off so
  // tooltip is the resting-state default after a selection commits.
  const handleSelectionCommit = useCallback(
    (selection: ChartSelection) => {
      const start = visible[selection.startIndex]?.date;
      const end = visible[selection.endIndex]?.date;
      if (!start || !end) return;
      setCustomRange({ start, end });
      setIsSelectMode(false);
    },
    [visible]
  );

  // Held in a ref (synced by an effect declared before the one below, so
  // it's current when that runs) rather than listed as a dependency: an
  // inline `(w) => setX(w)` caller would otherwise re-fire the effect every
  // render, setState in the parent, and loop -- the same freeze as an
  // unmemoized `data`.
  const onWindowChangeRef = useRef(onWindowChange);
  useEffect(() => {
    onWindowChangeRef.current = onWindowChange;
  });

  useEffect(() => {
    const chartWindow: PriceGlowWindow = customRange
      ? { kind: 'custom', start: customRange.start, end: customRange.end, pctChange: windowedPctChange(visible) }
      : { kind: 'preset', timeframe, pctChange: windowedPctChange(visible) };
    onWindowChangeRef.current?.(chartWindow);
  }, [timeframe, customRange, visible]);

  if (data.length < 2) {
    return (
      <div className="flex h-[200px] items-center justify-center text-[13px] text-muted-foreground">
        not enough data yet
      </div>
    );
  }

  const low = visible.length ? Math.min(...visible.map((p) => p.value)) : null;
  const high = visible.length ? Math.max(...visible.map((p) => p.value)) : null;
  const open = visible.length ? visible[0].value : null;
  const last = visible.length ? visible[visible.length - 1].value : null;
  const yAxisDecimals = Math.min(valueDecimals, 4);
  // d3's yScale.ticks() picks "nice" round numbers (0, 5, 10, 15, 20...) --
  // formatting those at the same fixed decimal precision as the actual
  // price data ("20.0000") is needless clutter on an axis. Strip only
  // insignificant trailing zeroes, preserving meaningful small-price ticks
  // such as 0.02 and 0.0025.
  const formatYAxisTick = (v: number) => formatAxisNumber(v, yAxisDecimals);
  const glow = colorMode === 'heatmap' ? heatmapGlow : momentumGlow;
  const chartColor = glow(windowedPctChange(visible)).color;
  const useSplitColor = colorMode === 'heatmap' && open !== null;
  const splitFillId = `price-glow-split-fill-${splitGradientBaseId}`;
  const splitStrokeId = `price-glow-split-stroke-${splitGradientBaseId}`;
  const colorForValue = (v: number) => (useSplitColor ? (v >= (open as number) ? HEATMAP_LINE_ABOVE : HEATMAP_LINE_BELOW) : chartColor);

  // Whale-trade markers are drawn from a stock's own permanent, unbounded
  // trade history (db.py's stock_whale_trades_for) -- on the "ALL" preset
  // that's every qualifying trade the ticker has ever had, which only
  // grows over the app's lifetime. Every other event kind (earnings,
  // anomalies, gem-condition changes) stays naturally sparse, so only
  // whale-trade markers are dropped here, and only on the unbounded ALL
  // preset -- a drag-selected custom range or any fixed-width preset
  // still shows them.
  const visibleEvents = !showEventMarkers
    ? undefined
    : !customRange && timeframe === 'ALL'
      ? events?.filter((event) => event.kind !== 'whale-trade')
      : events;

  return (
    // -mx-3 on mobile bleeds the chart out past the Panel's own p-5 side
    // padding (20px) -- the fixed left/right margin already reserved on
    // the AreaChart itself (left:52 for Y-axis labels, right:12) leaves
    // little plot width to spare on a narrow viewport, so the extra Panel
    // padding was the more wasteful chunk of the card's horizontal space.
    <div className={isMobile ? '-mx-3' : undefined}>
      {visible.length < 2 ? (
        <div className="flex h-[200px] items-center justify-center text-[13px] text-muted-foreground">
          not enough data in this window
        </div>
      ) : (
        <AreaChart
          aspectRatio={isMobile ? '1.35 / 1' : aspectRatio}
          data={visible as unknown as Record<string, unknown>[]}
          // `bottom: 24` used to overlap the Y-axis's lowest tick label with
          // the X-axis's first tick label, confirmed live on a ~390px
          // viewport (issue #108): the Y-axis renders each tick vertically
          // centered on its own value's pixel row (y-axis.tsx), so the
          // bottom-most tick's row sits right at the plot/margin boundary
          // and half its ~16px line-height dips below it -- into the same
          // vertical band the X-axis label occupies (x-axis.tsx pins it
          // `bottom: 12`). 24px of margin wasn't enough room for both;
          // 36px (still less than desktop's 40px default) is.
          //
          // `left: 36` had the same kind of problem on the other axis:
          // y-axis.tsx right-aligns each label against the margin.left
          // column with 8px of padding, and the label itself grows
          // LEFTWARD from there with no clamp -- a 4-decimal value like
          // "20.0000" measured ~48px wide, but axis labels now strip
          // insignificant zeroes ("20" / "0.02"). 52px preserves room for
          // meaningful four-decimal labels while returning width to the plot.
          //
          // Mobile `right: 28` (was 12): the rightmost X-axis tick label is
          // centered on its own x position (x-axis.tsx), so a multi-char
          // label like "Aug 19" extends ~20px past that point in both
          // directions -- 12px of margin wasn't enough to contain that,
          // confirmed live as the label spilling off the card's right edge.
          //
          // Desktop `left`/`right` (was the AreaChart default 40/40): with
          // Panel's own `p-7` (28px) card padding stacked on top, the
          // default 40px chart margin left ~68px of combined whitespace
          // before the plot on each side -- more than the Y-axis's actual
          // label width needs, cramping the plot itself (issue: individual
          // stock/token/gem pages read as having too little chart area).
          margin={isMobile ? { top: 16, right: 28, bottom: 36, left: 52 } : { left: 32, right: 24 }}
          isSelectMode={isSelectMode && visible.length >= 3}
          minSelectionPoints={3}
          onSelectionCommit={handleSelectionCommit}
          // Pads tightly around the visible window's own low/high instead of
          // always flooring the axis at 0 -- a price oscillating in a small
          // band (e.g. 14-17) read as nearly flat against a 0-20 floor,
          // hiding real movement (issue #223).
          tightYDomain
          // Centers the axis on the window's own open price so the dashed
          // "period open" reference line always sits at the exact vertical
          // middle of the plot -- gains read as height above the middle and
          // losses as depth below it, at the same scale, instead of the
          // line drifting to whichever edge the data happened to favor.
          yDomainCenter={open ?? undefined}
          xDataKey="date"
        >
          {useSplitColor && (
            <SplitLineGradients
              aboveColor={HEATMAP_LINE_ABOVE}
              belowColor={HEATMAP_LINE_BELOW}
              fillId={splitFillId}
              points={visible}
              strokeId={splitStrokeId}
              thresholdValue={open as number}
            />
          )}
          {/* highlightRowValues draws the mockup's dashed "period open"
              reference line -- Grid already supports a differently-styled
              highlighted row, so this reuses it rather than hand-rolling a
              second dashed-line renderer. */}
          <Grid
            highlightRowStrokeDasharray="3 6"
            highlightRowStrokeOpacity={0.3}
            highlightRowStroke="hsl(var(--haze-400))"
            highlightRowValues={open !== null ? [open] : undefined}
            horizontal
            numTicksRows={4}
          />
          <Area
            dataKey="value"
            // Split mode's own fill-to-open shading now comes from
            // PriceGlowChrome below (Task 20), which fully replaces this
            // base Area fill -- `stroke` still needs to render (the crisp
            // real line PriceGlowChrome's glow layers on top of), but the
            // fill itself must stay off. `fillOpacity` alone can't do that:
            // area.tsx treats any `url(...)` fill as a "pattern fill" and
            // always draws it regardless of opacity (its `showAreaFill`
            // check is `isPatternFill || fillOpacity > 0`) -- passing 0
            // here while still pointing `fill` at splitFillId silently had
            // no effect, leaving the old fill-to-baseline area painted
            // underneath the new fill-to-open one. `fill="transparent"`
            // isn't a pattern fill, so `fillOpacity={0}` actually suppresses
            // it.
            fill={useSplitColor ? 'transparent' : chartColor}
            fillOpacity={useSplitColor ? 0 : 0.16}
            stroke={useSplitColor ? `url(#${splitStrokeId})` : chartColor}
            strokeWidth={1.75}
          />
          {open !== null && (
            <PriceGlowChrome
              aboveColor={HEATMAP_LINE_ABOVE}
              belowColor={HEATMAP_LINE_BELOW}
              flatColor={chartColor}
              open={open}
              openLabel={fmt(open, valueDecimals)}
              points={visible}
              useSplitColor={useSplitColor}
            />
          )}
          <XAxis numTicks={5} />
          <YAxis formatValue={formatYAxisTick} numTicks={4} />
          <ChartTooltip
            indicatorColor={(point) => colorForValue(point.value as number)}
            rows={(point) => [
              { color: colorForValue(point.value as number), label: valueLabel, value: fmt(point.value as number, valueDecimals) },
            ]}
          />
          <ChartBrush />
          <EventMarkers events={visibleEvents} visible={visible} />
        </AreaChart>
      )}

      {customRange ? (
        <div className="mx-auto mt-3 flex w-fit max-w-full items-center gap-2 rounded-[10px] px-3 py-1.5 font-mono text-[11px] text-muted-foreground glass">
          <span>
            {weekdayDateTimeFmt.format(customRange.start)} &ndash; {weekdayDateTimeFmt.format(customRange.end)}
          </span>
          <button
            aria-label="Reset to preset range"
            className="text-muted-foreground transition-colors hover:text-foreground"
            onClick={() => setCustomRange(null)}
            type="button"
          >
            <X className="h-3 w-3" />
          </button>
        </div>
      ) : (
        <div className="mx-auto mt-3 flex w-full max-w-full items-center justify-center gap-2">
          <TimeframePills enabled={enabledTimeframes} isMobile={isMobile} onSelect={setTimeframe} selected={timeframe} />
          {/* Sibling pill next to the timeframe `.tabs`, using the same
              `.tabs` chrome (border/bg/radius/padding) so the two groups
              read as one matching pill idiom rather than a `.tabs` pill
              plus an off-style `.glass` blob. Kept as a separate element
              (not merged into the timeframe `.tabs`) so its own
              `motion.span` pill animation stays independent; `.tabs` and
              `.glass` both set background/border/radius, so they're never
              combined on one element. Active buttons match
              `.tab[aria-selected]`: a quiet ivory wash, ivory text. */}
          {((isMobile && visible.length >= 3) || events !== undefined) && (
            <div className="tabs shrink-0">
            {isMobile && visible.length >= 3 && (
              <button
                aria-label={isSelectMode ? 'Cancel range selection' : 'Select custom range'}
                aria-pressed={isSelectMode}
                className={`flex shrink-0 items-center justify-center rounded-[7px] px-2 py-1.5 transition-colors ${
                  isSelectMode
                    ? 'bg-foreground/[0.08] text-foreground'
                    : 'text-muted-foreground hover:text-foreground'
                }`}
                onClick={() => setIsSelectMode((v) => !v)}
                type="button"
              >
                {isSelectMode ? <X className="h-3.5 w-3.5" /> : <Crosshair className="h-3.5 w-3.5" />}
              </button>
            )}
            {/* Visible at every screen size (unlike the select-range
                button above, which is mobile-only) -- markers are opt-in
                everywhere, not just a mobile-specific accommodation. Only
                rendered for charts whose caller actually passed `events`;
                a chart with nothing to toggle (e.g. Dashboard's) doesn't
                get a dead button. */}
            {events !== undefined && (
              <button
                aria-label={showEventMarkers ? 'Hide event markers' : 'Show event markers'}
                aria-pressed={showEventMarkers}
                className={`flex shrink-0 items-center justify-center rounded-[7px] px-2 py-1.5 transition-colors disabled:opacity-50 ${
                  showEventMarkers
                    ? 'bg-foreground/[0.08] text-foreground'
                    : 'text-muted-foreground hover:text-foreground'
                }`}
                disabled={togglingMarkers}
                onClick={handleToggleMarkers}
                type="button"
              >
                <Tag className="h-3.5 w-3.5" />
              </button>
            )}
            </div>
          )}
        </div>
      )}

      {showRangeFooter && visible.length >= 2 && (
        <div className="mt-3 flex justify-between font-mono text-[11px] text-muted-foreground">
          <span>low {fmt(low, valueDecimals)}</span>
          <span>high {fmt(high, valueDecimals)}</span>
          <span>last {fmt(last, valueDecimals)}</span>
        </div>
      )}
    </div>
  );
}
