import { AreaChart, Area } from '@/charts/area-chart';

/** Minimal single-series mini-chart for one starred-dashboard card -- no
 * axes/grid/tooltip, just the shape, matching a real trading-terminal
 * ticker sparkline rather than a full PriceGlowChart. No onWindowChange, so
 * the memoization hazard in docs/frontend-design-notes.md doesn't apply here. */
export function StarredSparkline({
  points,
  color,
}: {
  points: { at: string; value: number | null }[];
  color: string;
}) {
  const data = points
    .filter((p) => p.value !== null)
    .map((p) => ({ date: new Date(p.at), value: p.value as number }));

  if (data.length < 2) {
    return <div className="flex h-[60px] items-center justify-center text-[11px] text-muted-foreground">not enough data yet</div>;
  }

  return (
    <AreaChart aspectRatio="4 / 1" data={data} margin={{ top: 4, right: 0, bottom: 4, left: 0 }} tightYDomain xDataKey="date">
      <Area dataKey="value" fill={color} fillOpacity={0.18} stroke={color} />
    </AreaChart>
  );
}
