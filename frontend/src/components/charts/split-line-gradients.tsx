import { useChartStable, useYScale } from '@/charts/chart-context';

interface SplitPoint {
  date: Date;
  value: number;
}

/** The pair of SVG gradient defs `PriceGlowChart`'s split-by-open-price line
 * coloring needs. Must be rendered as a child of `AreaChart` (or any other
 * component that provides the chart context), same as `Area` itself.
 *
 * The **stroke** gradient is a simple vertical 2-stop split at the pixel
 * y-position of `thresholdValue` on this chart's own y-scale
 * (`gradientUnits="userSpaceOnUse"`, a purely vertical vector since
 * `x1 === x2`) -- correct for a *stroke* because the drawn line only ever
 * occupies the single pixel `(x, yScale(value(x)))`, so "which side of this
 * horizontal band is this pixel on" and "is this point's value above or
 * below the threshold" are the same question.
 *
 * That equivalence breaks for the **fill**: `AreaClosed` fills the whole
 * vertical strip from the curve down to the baseline at every x, not just
 * the curve's own pixel. A vertical gradient there colors each row by its
 * own implied price level, so a bullish (above-open) x-column still fills
 * red everywhere below the open-price threshold row -- red would dominate
 * the fill almost everywhere, not track the line above it (reported live:
 * "the area under the graph should be colored according to the line's
 * color above it, not just all red"). So the fill gradient is instead
 * **horizontal**, with a hard-stop pair at the pixel x-position of every
 * point where the series crosses `thresholdValue` (linearly interpolated
 * between the straddling points, converted to pixels via the chart's own
 * `xScale`) -- coloring each full vertical strip by whether *that x's*
 * value is above or below open, matching the line above it for its whole
 * height down to the baseline. */
export function SplitLineGradients({
  fillId,
  strokeId,
  points,
  thresholdValue,
  aboveColor,
  belowColor,
  fillOpacity = 0.16,
}: {
  fillId: string;
  strokeId: string;
  /** The same visible series `Area` is drawing, in x order -- used to find
   * where the line crosses `thresholdValue` for the fill gradient's stops. */
  points: SplitPoint[];
  thresholdValue: number;
  aboveColor: string;
  belowColor: string;
  fillOpacity?: number;
}) {
  const yScale = useYScale();
  const { xScale, innerWidth, innerHeight } = useChartStable();
  if (innerHeight <= 0 || innerWidth <= 0 || points.length === 0) return null;

  const strokeY = Math.max(0, Math.min(innerHeight, yScale(thresholdValue) ?? 0));
  const strokeOffset = `${((strokeY / innerHeight) * 100).toFixed(2)}%`;

  const isAbove = (v: number) => v >= thresholdValue;
  const fillStops: { offsetPct: number; color: string }[] = [];
  const colorFor = (above: boolean) => (above ? aboveColor : belowColor);

  fillStops.push({ offsetPct: 0, color: colorFor(isAbove(points[0].value)) });
  for (let i = 0; i < points.length - 1; i++) {
    const a = points[i];
    const b = points[i + 1];
    const aAbove = isAbove(a.value);
    const bAbove = isAbove(b.value);
    if (aAbove === bAbove) continue;
    // Linear interpolation between the two straddling points -- an
    // approximation of where `curveMonotoneX` itself crosses (which isn't
    // perfectly linear between points), close enough for a color boundary.
    const t = (thresholdValue - a.value) / (b.value - a.value);
    const crossDate = new Date(a.date.getTime() + t * (b.date.getTime() - a.date.getTime()));
    const x = Math.max(0, Math.min(innerWidth, xScale(crossDate) ?? 0));
    const offsetPct = (x / innerWidth) * 100;
    fillStops.push({ offsetPct, color: colorFor(aAbove) });
    fillStops.push({ offsetPct, color: colorFor(bAbove) });
  }
  fillStops.push({ offsetPct: 100, color: colorFor(isAbove(points[points.length - 1].value)) });

  return (
    <defs>
      <linearGradient gradientUnits="userSpaceOnUse" id={strokeId} x1={0} x2={0} y1={0} y2={innerHeight}>
        <stop offset={strokeOffset} stopColor={aboveColor} />
        <stop offset={strokeOffset} stopColor={belowColor} />
      </linearGradient>
      <linearGradient gradientUnits="userSpaceOnUse" id={fillId} x1={0} x2={innerWidth} y1={0} y2={0}>
        {fillStops.map((s, i) => (
          <stop key={i} offset={`${s.offsetPct.toFixed(3)}%`} stopColor={s.color} stopOpacity={fillOpacity} />
        ))}
      </linearGradient>
    </defs>
  );
}
