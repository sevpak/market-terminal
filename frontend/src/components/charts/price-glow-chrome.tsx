import { useId, useMemo } from 'react';
import { createPortal } from 'react-dom';
import { curveMonotoneX } from '@visx/curve';
import { Area as AreaShape, LinePath } from '@visx/shape';
import { useChartStable, useYScale } from '@/charts/chart-context';
import { decimateTimeSeries, maxRenderPointsForWidth } from '@/charts/decimate-time-series';

// `type`, not `interface`: decimateTimeSeries needs Record<string, unknown>
// assignability, which interfaces (no implicit index signature) don't have.
type ChromePoint = {
  date: Date;
  value: number;
};

/** Chrome-only additions layered on top of `PriceGlowChart`'s real line --
 * the "period open" dashed reference is handled by `Grid`'s own
 * `highlightRowValues` (see price-glow-chart.tsx), this component covers
 * the rest of the approved mockup's chart chrome that Grid/Area/YAxis don't
 * already provide: a glow duplicate of the visible line (clipped above/
 * below `open` so each half keeps its own heatmap color, mirroring the
 * mockup's own two `<clipPath>`s), a glowing endpoint dot at the latest
 * point, and an "open $X.XXXX" tag portaled into the chart's DOM
 * container next to the reference line (same portal-into-containerRef
 * pattern `YAxis` already uses for its tick labels, rather than
 * SVG `<text>`, so the tag can use the app's real font/background/border
 * chrome instead of approximating it in SVG). Reads the same chart
 * context `SplitLineGradients` does; does not touch `Area`/`Grid`
 * internals. */
export function PriceGlowChrome({
  points,
  open,
  aboveColor,
  belowColor,
  useSplitColor,
  flatColor,
  openLabel,
}: {
  points: ChromePoint[];
  open: number;
  aboveColor: string;
  belowColor: string;
  useSplitColor: boolean;
  flatColor: string;
  openLabel: string;
}) {
  const yScale = useYScale();
  const { xScale, innerWidth, innerHeight, margin, containerRef } = useChartStable();
  // Per-instance-unique, matching the `useId()` convention `splitGradientBaseId`
  // already uses in the caller for its own gradient ids -- a hardcoded string
  // here would collide (SVG ids must be document-unique) if two PriceGlowCharts
  // ever mounted on the same page. Called unconditionally, before the early
  // return below -- Hooks can't be called conditionally.
  const glowClipId = `price-glow-chrome-clip-${useId()}`;
  // Same LTTB decimation Area applies to the crisp line (renderData), so the
  // glow traces exactly that line. Undecimated, a 7D+ window at 30s polling
  // is ~20k points per path x 4 paths (2 under drop-shadow); Firefox
  // re-rasterizes them on the CPU every hover frame (the highlight band
  // invalidates this <svg>), which made hover lag there. Confirmed live:
  // hiding these layers made Firefox hover smooth. Keeps first/last point,
  // so the endpoint dot below is unchanged.
  const drawn = useMemo(
    () => decimateTimeSeries(points, maxRenderPointsForWidth(innerWidth), ['value']),
    [points, innerWidth]
  );
  if (innerHeight <= 0 || innerWidth <= 0 || drawn.length < 2) return null;

  const x = (d: ChromePoint) => xScale(d.date) ?? 0;
  const y = (d: ChromePoint) => yScale(d.value) ?? 0;
  const openY = Math.max(0, Math.min(innerHeight, yScale(open) ?? 0));
  const last = drawn[drawn.length - 1];
  const lastAbove = last.value >= open;
  const lastColor = useSplitColor ? (lastAbove ? aboveColor : belowColor) : flatColor;

  const container = containerRef.current;

  return (
    <>
      <defs>
        <clipPath id={`${glowClipId}-above`}>
          <rect height={openY} width={innerWidth} x={0} y={0} />
        </clipPath>
        <clipPath id={`${glowClipId}-below`}>
          <rect height={Math.max(0, innerHeight - openY)} width={innerWidth} x={0} y={openY} />
        </clipPath>
        {/* The mockup's #gfill/#rfill: green strongest at the top of the plot
            fading to nothing at the open line, red the mirror image. Spelled
            in userSpaceOnUse over the plot height rather than the default
            objectBoundingBox so both halves share one deterministic ramp
            (the two fill paths are the same shape, so a bbox-relative
            gradient would key off the data extent instead of the plot). */}
        <linearGradient gradientUnits="userSpaceOnUse" id={`${glowClipId}-gfill`} x1={0} x2={0} y1={0} y2={innerHeight}>
          <stop offset={0} stopColor={aboveColor} stopOpacity={0.38} />
          <stop offset={1} stopColor={aboveColor} stopOpacity={0} />
        </linearGradient>
        <linearGradient gradientUnits="userSpaceOnUse" id={`${glowClipId}-rfill`} x1={0} x2={0} y1={innerHeight} y2={0}>
          <stop offset={0} stopColor={belowColor} stopOpacity={0.3} />
          <stop offset={1} stopColor={belowColor} stopOpacity={0} />
        </linearGradient>
      </defs>

      {/* Fill between the line and the open-price reference line, clipped by
          the same two clipPaths as the glow so each half keeps its own
          heatmap color. Only in split (heatmap) mode -- the flat "momentum"
          palette already gets Area's own single-color fill. */}
      {useSplitColor && (
        <>
          <g clipPath={`url(#${glowClipId}-above)`}>
            <AreaShape
              curve={curveMonotoneX}
              data={drawn}
              fill={`url(#${glowClipId}-gfill)`}
              x={x}
              y0={openY}
              y1={y}
            />
          </g>
          <g clipPath={`url(#${glowClipId}-below)`}>
            <AreaShape
              curve={curveMonotoneX}
              data={drawn}
              fill={`url(#${glowClipId}-rfill)`}
              x={x}
              y0={openY}
              y1={y}
            />
          </g>
        </>
      )}

      {/* Glow halo behind the real line -- Area's own LinePath paints crisp
          and un-blurred on top of this, so the halo only ever adds a soft
          glow rather than obscuring the actual data line. */}
      {useSplitColor ? (
        <>
          <g clipPath={`url(#${glowClipId}-above)`} style={{ filter: `drop-shadow(0 0 8px ${aboveColor})`, opacity: 0.7 }}>
            <LinePath curve={curveMonotoneX} data={drawn} stroke={aboveColor} strokeWidth={1.75} x={x} y={y} />
          </g>
          <g clipPath={`url(#${glowClipId}-below)`} style={{ filter: `drop-shadow(0 0 8px ${belowColor})`, opacity: 0.7 }}>
            <LinePath curve={curveMonotoneX} data={drawn} stroke={belowColor} strokeWidth={1.75} x={x} y={y} />
          </g>
        </>
      ) : (
        <g style={{ filter: `drop-shadow(0 0 8px ${flatColor})`, opacity: 0.7 }}>
          <LinePath curve={curveMonotoneX} data={drawn} stroke={flatColor} strokeWidth={1.75} x={x} y={y} />
        </g>
      )}

      {/* Glowing endpoint dot at the latest visible point. */}
      <circle cx={x(last)} cy={y(last)} fill={lastColor} r={4} style={{ filter: `drop-shadow(0 0 10px ${lastColor})` }} />

      {container
        ? createPortal(
            <div className="pointer-events-none absolute inset-0">
              <span
                className="glass absolute right-0 rounded-sm border border-border px-1.5 py-px font-mono text-[10px] tracking-[0.16em] text-muted-foreground uppercase"
                style={{ top: margin.top + openY, right: margin.right, transform: 'translateY(-50%)' }}
              >
                open {openLabel}
              </span>
            </div>,
            container
          )
        : null}
    </>
  );
}

PriceGlowChrome.displayName = 'PriceGlowChrome';
