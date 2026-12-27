import { AreaChart, Area } from '@/charts/area-chart';
import { XAxis } from '@/charts/x-axis';
import { ChartTooltip } from '@/charts/tooltip';
import { fmt } from '@/lib/format';
import type { ElixTier } from '@/types/api';

const TIER_COLORS = {
  t1: 'hsl(var(--palette-500))',
  t2_10: 'hsl(var(--palette-300))',
  t11_50: 'hsl(var(--forest-500))',
  rest: 'hsl(var(--haze-400))',
} as const;

/**
 * Wealth-concentration evolution -- stacked bands from top holder (t1, hottest
 * color) down to everyone else (rest, coolest). Bklit's Area primitive has no
 * native stacking mode, so the bands are built manually: draw cumulative
 * sums largest-first with a flat opaque fill, each smaller cumulative layer
 * painted on top occludes the one below, leaving only its own band visible.
 */
export function WealthTiersChart({ history }: { history: ElixTier[] }) {
  if (history.length < 2) {
    return (
      <div className="flex h-[220px] items-center justify-center text-[13px] text-muted-foreground">
        not enough data yet
      </div>
    );
  }

  const data = history.map((row) => {
    const t1 = row.t1 ?? 0;
    const t2_10 = row.t2_10 ?? 0;
    const t11_50 = row.t11_50 ?? 0;
    const rest = row.rest ?? 0;
    return {
      date: new Date(row.at),
      t1,
      t2_10,
      t11_50,
      rest,
      c1: t1,
      c2: t1 + t2_10,
      c3: t1 + t2_10 + t11_50,
      c4: t1 + t2_10 + t11_50 + rest,
    };
  });

  const solid = { fillOpacity: 0.9, gradientToOpacity: 0.9, strokeWidth: 1, showHighlight: false };

  return (
    <AreaChart aspectRatio="2.4 / 1" data={data} xDataKey="date">
      {/* Painted back-to-front: total (rest) first, top holder (t1) last. */}
      <Area dataKey="c4" fill={TIER_COLORS.rest} stroke={TIER_COLORS.rest} {...solid} />
      <Area dataKey="c3" fill={TIER_COLORS.t11_50} stroke={TIER_COLORS.t11_50} {...solid} />
      <Area dataKey="c2" fill={TIER_COLORS.t2_10} stroke={TIER_COLORS.t2_10} {...solid} />
      <Area dataKey="c1" fill={TIER_COLORS.t1} stroke={TIER_COLORS.t1} {...solid} />
      <XAxis numTicks={4} />
      <ChartTooltip
        rows={(point) => [
          { color: TIER_COLORS.t1, label: 'Top holder', value: fmt(point.t1 as number, 0) },
          { color: TIER_COLORS.t2_10, label: 'Top 2–10', value: fmt(point.t2_10 as number, 0) },
          { color: TIER_COLORS.t11_50, label: 'Top 11–50', value: fmt(point.t11_50 as number, 0) },
          { color: TIER_COLORS.rest, label: 'Everyone else', value: fmt(point.rest as number, 0) },
        ]}
        showDots={false}
      />
    </AreaChart>
  );
}
