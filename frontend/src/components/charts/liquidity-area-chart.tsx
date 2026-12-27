import { AreaChart, Area } from '@/charts/area-chart';
import { Grid } from '@/charts/grid';
import { XAxis } from '@/charts/x-axis';
import { ChartTooltip } from '@/charts/tooltip';
import { fmt } from '@/lib/format';
import type { LiquiditySecurity } from '@/types/api';

export function LiquidityAreaChart({ history }: { history: LiquiditySecurity[] }) {
  if (history.length < 2) {
    return (
      <div className="flex h-[220px] items-center justify-center text-[13px] text-muted-foreground">
        not enough data yet
      </div>
    );
  }

  const data = history.map((row) => ({
    date: new Date(row.at),
    pooled: row.pooled_elix ?? 0,
    secured: row.secured_elix ?? 0,
  }));

  return (
    <AreaChart aspectRatio="2.4 / 1" data={data} xDataKey="date">
      <Grid horizontal numTicksRows={4} />
      <Area dataKey="pooled" fill="hsl(var(--palette-500))" fillOpacity={0.22} stroke="hsl(var(--palette-500))" />
      <Area dataKey="secured" fill="hsl(var(--forest-500))" fillOpacity={0.22} stroke="hsl(var(--forest-500))" />
      <XAxis numTicks={4} />
      <ChartTooltip
        rows={(point) => [
          { color: 'hsl(var(--palette-500))', label: 'Pooled', value: fmt(point.pooled as number) },
          { color: 'hsl(var(--forest-500))', label: 'Secured', value: fmt(point.secured as number) },
        ]}
      />
    </AreaChart>
  );
}
