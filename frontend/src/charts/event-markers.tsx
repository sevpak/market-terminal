import { createPortal } from 'react-dom';
import { useEffect, useMemo, useRef, useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import type { GlowSeriesPoint } from '@/components/charts/price-glow-chart';
import { EVENT_MARKER_COLORS } from '@/lib/theme';
import { useIsMobile } from '@/lib/use-is-mobile';
import { weekdayDateTimeFmt } from './chart-formatters';
import { useChartHover, useChartStable, useYScale } from './chart-context';
import { StaticSeriesPointMarker } from './series-point-marker';

export type ChartEventKind = keyof typeof EVENT_MARKER_COLORS;

export interface ChartEvent {
  timestamp: Date;
  kind: ChartEventKind;
  label: string;
  detail: string;
  dataQuality?: string;
  href?: string;
}

/** Return the value shown by the rendered line at an event timestamp. */
export function interpolateValueAt(points: GlowSeriesPoint[], timestamp: Date): number | null {
  const target = timestamp.getTime();
  if (!points.length || !Number.isFinite(target)) return null;

  const first = points[0];
  const last = points[points.length - 1];
  const firstTime = first.date.getTime();
  const lastTime = last.date.getTime();
  if (target < firstTime || target > lastTime) return null;

  for (let index = 1; index < points.length; index += 1) {
    const right = points[index];
    const rightTime = right.date.getTime();
    if (target > rightTime) continue;

    const left = points[index - 1];
    const leftTime = left.date.getTime();
    if (rightTime === leftTime) return right.value;
    const ratio = (target - leftTime) / (rightTime - leftTime);
    return left.value + (right.value - left.value) * ratio;
  }

  return last.value;
}

/** Every event within the visible window, oldest first -- no cap. An
 * earlier version capped this at 20 (preferring the most recent), which
 * made a wide window (e.g. "ALL" on a stock with a long history) look
 * lopsided: one edge dense with markers, the rest of the chart bare
 * (issue: "one side is super full of events and the rest is empty").
 * Per-kind sources are themselves expected to stay sparse (earnings are
 * quarterly, whale trades are capped at a fixed 15 per ticker -- see
 * db.py's stock_whale_trades_for), and nearby markers cluster (see
 * clusterPoints below) regardless. */
export function selectVisibleEvents(events: ChartEvent[], start: Date, end: Date): ChartEvent[] {
  const startTime = start.getTime();
  const endTime = end.getTime();
  return events
    .filter((event) => {
      const time = event.timestamp.getTime();
      return Number.isFinite(time) && time >= startTime && time <= endTime;
    })
    .sort((left, right) => left.timestamp.getTime() - right.timestamp.getTime());
}

/** Every marker lives in this one fixed-height lane near the top of the
 * plot, regardless of price -- an earlier version offset each marker
 * near its own point on the line (above/below, whichever had more local
 * room), but independently-computed offsets meant markers had no
 * relationship to each other or the line's actual shape: connector lines
 * ended up wildly different lengths chart to chart, some barely visible
 * and some stretching halfway down the plot, and the result read as
 * scattered debris hovering over the price rather than a coherent set of
 * markers (issue: "still don't quite like the look of the event
 * markers... makes the graph look messy"). A fixed lane removes the
 * problem structurally: every marker sits at the same height, so there's
 * nothing left to look scattered. Same convention most trading charts
 * use for event flags. */
const LANE_Y = 14;

/** Reused from gem-condition/gem-reserve's own neutral accent -- a cluster
 * bundling more than one *kind* of event shouldn't imply any one kind's
 * color. */
const NEUTRAL_CLUSTER_COLOR = 'hsl(var(--haze-400))';

/** Chart-local pixel radius (x-axis only now that every marker shares the
 * same y) within which nearby markers bundle into one cluster marker
 * instead of rendering separately. Dozens of markers packed into the
 * same time region (a long "ALL" timeframe, or a stock with many whale
 * trades) otherwise either chained sideways into an unreadable string of
 * dots or visually merged into a solid blob (issues: "the offset markers
 * aren't offset enough", "way too many whale trades"). */
const CLUSTER_RADIUS = 22;

interface PositionedMarker {
  /** Every event bundled into this marker -- length 1 for a normal
   * marker, 2+ for a cluster. */
  events: ChartEvent[];
  cx: number;
  /** Centroid of the bundled events' true price-line position -- purely
   * decorative now (the marker itself always renders at LANE_Y), used
   * only as the connector line's lower endpoint so the line visibly
   * stops at the price line instead of running the full plot height
   * (issue: "the lines go all the way thru to the bottom of the card,
   * not stopping at the graph line"). */
  lineY: number;
}

interface RawPoint {
  event: ChartEvent;
  cx: number;
  lineY: number;
}

interface ClusteredPoint {
  events: ChartEvent[];
  cx: number;
  lineY: number;
}

/** Greedy, x-sorted sweep: a point joins the immediately preceding
 * cluster once it falls within `radius` of that cluster's running
 * centroid, else it starts a new one. Grouping only ever compares x --
 * every marker shares the same LANE_Y, so x-proximity (closeness in
 * time) is what "nearby" means here. */
export function clusterPoints(points: RawPoint[], radius: number): ClusteredPoint[] {
  const sorted = [...points].sort((a, b) => a.cx - b.cx);
  const clusters: { cx: number; lineY: number; count: number; events: ChartEvent[] }[] = [];

  for (const point of sorted) {
    const last = clusters[clusters.length - 1];
    if (last && point.cx - last.cx <= radius) {
      last.cx = (last.cx * last.count + point.cx) / (last.count + 1);
      last.lineY = (last.lineY * last.count + point.lineY) / (last.count + 1);
      last.count += 1;
      last.events.push(point.event);
      continue;
    }
    clusters.push({ cx: point.cx, lineY: point.lineY, count: 1, events: [point.event] });
  }

  return clusters.map(({ cx, lineY, events }) => ({ cx, lineY, events }));
}

/** Same kind's color when every bundled event agrees, else the neutral
 * "mixed" color. */
function markerColor(events: ChartEvent[]): string {
  const firstKind = events[0].kind;
  return events.every((e) => e.kind === firstKind) ? EVENT_MARKER_COLORS[firstKind] : NEUTRAL_CLUSTER_COLOR;
}

/** Grows modestly with bundle size (sqrt, capped) so a 40-event cluster
 * doesn't dwarf the chart, but still reads as visually "bigger" than a
 * lone marker. */
function markerRadius(count: number): number {
  return count <= 1 ? 4 : Math.min(6 + Math.sqrt(count) * 1.5, 14);
}

const TOOLTIP_WIDTH = 240;
const TOOLTIP_MAX_ROWS = 8;

function MarkerTooltip({ marker, onMouseEnter, onMouseLeave }: { marker: PositionedMarker; onMouseEnter: () => void; onMouseLeave: () => void }) {
  const { containerRef, margin, innerWidth } = useChartStable();
  const container = containerRef.current;
  if (!container) return null;

  // Anchors to the marker's left instead of right, and pulls fully inside
  // the plot, once there isn't room for the tooltip's own width to the
  // right -- otherwise a marker near the chart's right edge (common: most
  // events cluster in recent history) rendered a 240px-wide popover that
  // ran off the card, confirmed on mobile (issue: event marker popup goes
  // offscreen).
  const flip = marker.cx + TOOLTIP_WIDTH + 12 > innerWidth;
  const style = {
    left: margin.left + marker.cx,
    top: margin.top + LANE_Y,
    transform: flip ? 'translate(calc(-100% - 12px), -50%)' : 'translate(12px, -50%)',
  };

  if (marker.events.length === 1) {
    const event = marker.events[0];
    return createPortal(
      <div
        className="glass glass-popover absolute z-50 max-w-[240px] rounded-xl px-3 py-2 text-[12px]"
        onMouseEnter={onMouseEnter}
        onMouseLeave={onMouseLeave}
        // Portaled outside the SVG in the DOM, but React still bubbles its
        // synthetic pointermove up through the *component* tree into the
        // chart's own interaction <g> -- which resolves the event's real
        // (portaled, off-chart) screen position into a bogus/negative chart
        // pixel and snaps the price crosshair to the first data point
        // (issue: "hovering the event popout scrolls the graph price from
        // the start of the graph"). Same guard the marker's own <g> already
        // has on its onPointerMove.
        onPointerMove={(e) => e.stopPropagation()}
        style={style}
      >
        <div className="font-display font-semibold text-foreground">{event.label}</div>
        <div className="mt-1 font-mono text-[10.5px] text-foreground/70">{weekdayDateTimeFmt.format(event.timestamp)}</div>
        <div className="mt-1 font-mono text-foreground/90">{event.detail}</div>
        {event.dataQuality && (
          <div className="mt-1 border-t border-white/10 pt-1 text-[10.5px] text-muted-foreground">{event.dataQuality}</div>
        )}
      </div>,
      container,
    );
  }

  // A cluster bundles several events -- one detail block doesn't fit, so
  // this shows a compact scrollable list instead (issue: "bundle markers
  // that are really close together into one marker that holds many
  // events"). `pointer-events-auto` (every other chart tooltip in this
  // codebase is deliberately pointer-events-none, since they're pure
  // hover previews) -- this one needs to be scrollable when it holds more
  // rows than fit (issue: "when there's a long list of stacked ones you
  // can't even scroll down on the popup because moving the mouse over to
  // scroll makes it go away"); onMouseEnter/onMouseLeave here (mirrored
  // with the marker's own, via a shared close-delay in EventMarkers) keep
  // it open while the cursor crosses the gap to reach it.
  const shown = marker.events.slice(0, TOOLTIP_MAX_ROWS);
  const hiddenCount = marker.events.length - shown.length;
  return createPortal(
    <div
      className="glass glass-popover pointer-events-auto absolute z-50 max-h-[220px] w-[260px] overflow-y-auto rounded-xl px-3 py-2 text-[12px]"
      onMouseEnter={onMouseEnter}
      onMouseLeave={onMouseLeave}
      onPointerMove={(e) => e.stopPropagation()}
      style={style}
    >
      <div className="mb-1.5 font-display font-semibold text-foreground">{marker.events.length} events</div>
      {shown.map((event, index) => (
        <div className="border-t border-white/10 py-1.5 first:border-t-0 first:pt-0" key={`${event.timestamp.toISOString()}-${event.kind}-${index}`}>
          <div className="flex items-center gap-1.5">
            <span aria-hidden className="inline-block h-1.5 w-1.5 shrink-0 rounded-full" style={{ backgroundColor: EVENT_MARKER_COLORS[event.kind] }} />
            <span className="font-semibold text-foreground">{event.label}</span>
          </div>
          <div className="mt-0.5 font-mono text-[10.5px] text-foreground/70">{weekdayDateTimeFmt.format(event.timestamp)}</div>
          <div className="font-mono text-foreground/90">{event.detail}</div>
        </div>
      ))}
      {hiddenCount > 0 && <div className="mt-1.5 border-t border-white/10 pt-1.5 text-[10.5px] text-muted-foreground">+{hiddenCount} more</div>}
    </div>,
    container,
  );
}

function EventAccessibleList({ events }: { events: ChartEvent[] }) {
  const { containerRef } = useChartStable();
  const container = containerRef.current;
  if (!container) return null;

  return createPortal(
    <ul
      aria-label="Observed chart events"
      className="sr-only focus-within:not-sr-only focus-within:absolute focus-within:left-2 focus-within:top-2 focus-within:z-50 focus-within:max-w-[calc(100%-1rem)] focus-within:rounded-xl focus-within:p-3 glass glass-popover"
    >
      {events.map((event, index) => {
        const content = (
          <>
            <span className="font-semibold">{event.label}</span>
            <span> · {weekdayDateTimeFmt.format(event.timestamp)} · {event.detail}</span>
            {event.dataQuality && <span> · {event.dataQuality}</span>}
          </>
        );
        return <li key={`${event.timestamp.toISOString()}-${event.kind}-${index}`}>{event.href ? <Link to={event.href}>{content}</Link> : content}</li>;
      })}
    </ul>,
    container,
  );
}

function markerKey(marker: PositionedMarker, index: number): string {
  const first = marker.events[0];
  return `${first.timestamp.toISOString()}-${first.kind}-${marker.events.length}-${index}`;
}

export function EventMarkers({ events, visible }: { events?: ChartEvent[]; visible: GlowSeriesPoint[] }) {
  const { xScale } = useChartStable();
  const yScale = useYScale();
  const { tooltipData, clearTooltip } = useChartHover();
  const navigate = useNavigate();
  const isMobile = useIsMobile();
  const [hovered, setHovered] = useState<PositionedMarker | null>(null);
  // A straight mouse move from the small marker dot to the tooltip beside
  // it crosses a real gap of empty space -- clearing `hovered` the instant
  // the cursor leaves the marker (the naive approach) closes the tooltip
  // before the cursor ever reaches it, so a list long enough to need
  // scrolling was never actually reachable (issue: "moving the mouse over
  // to scroll makes it go away"). Delaying the clear briefly, and
  // cancelling it if the cursor lands on the marker OR the tooltip within
  // that window, bridges the gap.
  const hideTimeoutRef = useRef<ReturnType<typeof setTimeout> | undefined>(undefined);
  const cancelHide = () => clearTimeout(hideTimeoutRef.current);
  const scheduleHide = () => {
    clearTimeout(hideTimeoutRef.current);
    hideTimeoutRef.current = setTimeout(() => setHovered(null), 200);
  };
  useEffect(() => () => clearTimeout(hideTimeoutRef.current), []);
  // Mobile has no hover -- a bare tap immediately fired the same `onClick`
  // used for desktop's click-to-navigate, so a tap meant to just preview an
  // event's tooltip (the only way to see it without a mouse) instead
  // navigated straight to the linked feed page (issue: "clicking an event
  // marker takes me to the feed page"). Tracks which marker's tooltip is
  // currently pinned open by tap; a second tap on that same marker navigates.
  const [selectedKey, setSelectedKey] = useState<string | null>(null);

  // The chart's own crosshair/tooltip touch handler lives on an ancestor
  // `<g>` (time-series-chart-shell.tsx) and reacts to `touchstart`, a
  // different event than the `click` this component stops from
  // bubbling -- so a tap on a marker still reached the ancestor and
  // engaged the price crosshair underneath the event tooltip at the same
  // time (issue: "event marker popup overlaps with the price hover").
  // `tooltipData` only changes when that ancestor handler actually ran, so
  // any change here means the user's tap landed away from a marker (each
  // marker's own onTouchStart below stops the ancestor from ever seeing a
  // marker tap) -- a reliable signal to drop the pinned selection.
  useEffect(() => {
    setSelectedKey(null);
  }, [tooltipData]);

  const markers = useMemo<PositionedMarker[]>(() => {
    if (!events?.length || visible.length < 2) return [];
    const first = visible[0].date;
    const last = visible[visible.length - 1].date;
    const raw: RawPoint[] = selectVisibleEvents(events, first, last).flatMap((event) => {
      const value = interpolateValueAt(visible, event.timestamp);
      const cx = xScale(event.timestamp);
      const lineY = value === null ? null : yScale(value);
      return typeof cx === 'number' && typeof lineY === 'number' ? [{ event, cx, lineY }] : [];
    });
    return clusterPoints(raw, CLUSTER_RADIUS);
  }, [events, visible, xScale, yScale]);

  if (!markers.length) return null;

  const active = isMobile ? markers.find((item, index) => markerKey(item, index) === selectedKey) ?? null : hovered;

  return (
    <>
      <g>
        {markers.map((item, index) => {
          const key = markerKey(item, index);
          const single = item.events.length === 1 ? item.events[0] : null;
          const handleClick = (event: React.MouseEvent<SVGGElement>) => {
            event.stopPropagation();
            if (!isMobile) {
              // A cluster has no single link to navigate to -- desktop
              // hover already reveals its event list, so a click is a
              // no-op there.
              if (single?.href) navigate(single.href);
              return;
            }
            if (selectedKey === key) {
              if (single?.href) navigate(single.href);
            } else {
              setSelectedKey(key);
            }
          };
          const color = markerColor(item.events);
          const radius = markerRadius(item.events.length);
          return (
            <g
              aria-hidden="true"
              className="cursor-pointer"
              key={key}
              onClick={handleClick}
              onMouseEnter={() => {
                cancelHide();
                setHovered(item);
                // Suppresses the chart's own price/date crosshair tooltip
                // while an event marker's tooltip is showing -- hovering a
                // marker also bubbles into the chart's own interaction
                // layer (pointermove isn't stopped, only touchstart is), so
                // both tooltips rendered at once and fought for the same
                // screen space (issue: event tooltip "blocks the normal
                // price and date popup"). Uses clearTooltip() rather than
                // `setTooltipData(null)` directly -- the latter only nulls
                // the state, leaving useScheduledTooltip's own pending-rAF/
                // dedupe-key bookkeeping stale, so an already-in-flight
                // pointermove from just before the marker was entered could
                // still commit a frame later and resurrect a tooltip
                // (confirmed live: it resurrected pinned to the chart's
                // very first data point, wherever that in-flight commit's
                // position happened to resolve to).
                clearTooltip?.();
              }}
              onMouseLeave={scheduleHide}
              // Stops continued cursor motion inside the marker's own tiny
              // hit area from re-triggering the chart's own crosshair via
              // bubbled pointermove -- the one-time clearTooltip() above
              // only clears it once, and a still-bubbling pointermove would
              // otherwise immediately set it again.
              onPointerMove={(event) => event.stopPropagation()}
              onTouchStart={(event) => event.stopPropagation()}
            >
              {/* A faint connector down to where the event actually falls
                  on the price line -- constant per marker (not full plot
                  height), so it reads as "pointing at" the line instead of
                  running through the whole card. Low opacity so it never
                  competes with the actual price line for attention.
                  `pointerEvents="none"` keeps it purely decorative -- its
                  stroke can run the full connector length, well past the
                  dot's small radius, and would otherwise open the tooltip
                  on hover anywhere along that line, not just the dot. */}
              <line pointerEvents="none" stroke={color} strokeOpacity={0.3} strokeWidth={1} x1={item.cx} x2={item.cx} y1={LANE_Y} y2={item.lineY} />
              <StaticSeriesPointMarker cx={item.cx} cy={LANE_Y} fill={color} radius={radius} ringGap={1} stroke={color} strokeWidth={1.5} />
              {item.events.length > 1 && (
                <text
                  className="pointer-events-none select-none"
                  dominantBaseline="central"
                  fill="hsl(var(--obsidian-900))"
                  fontSize={Math.max(radius, 8)}
                  textAnchor="middle"
                  x={item.cx}
                  y={LANE_Y}
                >
                  {item.events.length}
                </text>
              )}
            </g>
          );
        })}
        {active && <MarkerTooltip marker={active} onMouseEnter={cancelHide} onMouseLeave={scheduleHide} />}
      </g>
      <EventAccessibleList events={markers.flatMap((m) => m.events)} />
    </>
  );
}

EventMarkers.displayName = 'EventMarkers';
(
  EventMarkers as unknown as Record<string, boolean>
).__isPostOverlay = true;
