import { Link } from 'react-router-dom';
import { X } from 'lucide-react';
import { fmt, pctLabel } from '@/lib/format';
import { heatmapGlow } from '@/lib/theme';
import { StarredSparkline } from '@/components/charts/starred-sparkline';
import type { PlayerStarredRow } from '@/types/api';

function DeltaPill({ label, pct }: { label: string; pct: number | null }) {
  const color = heatmapGlow(pct).color;
  return (
    <span
      className="rounded-lg px-2 py-1 font-mono text-[11px] font-semibold tabular-nums"
      style={{ color, background: `color-mix(in oklch, ${color} 14%, transparent)` }}
    >
      <span className="mr-1 font-medium text-muted-foreground">{label}</span>
      {pctLabel(pct)}
    </span>
  );
}

export function PlayerStarredCard({ row, onUnstar }: { row: PlayerStarredRow; onUnstar: () => void }) {
  const momentum = heatmapGlow(row.portfolio_pct_change);
  return (
    <div className="glass glass-hover relative rounded-3xl p-6 transition-transform duration-300 ease-instrument hover:-translate-y-0.5 sm:p-7">
      <button
        aria-label="Unstar"
        className="absolute right-4 top-4 text-muted-foreground transition-colors hover:text-foreground"
        onClick={onUnstar}
        type="button"
      >
        <X aria-hidden className="h-4 w-4" />
      </button>
      <Link className="block text-inherit no-underline" to={`/obsidian/player/${encodeURIComponent(row.username)}`}>
        <div className="mb-3 flex items-baseline gap-2 pr-8">
          <span className="font-display text-[19px] font-semibold text-foreground">{row.username}</span>
          <span className="font-mono text-[11px] uppercase tracking-wider text-muted-foreground">Portfolio</span>
        </div>

        <div className="flex flex-wrap items-baseline gap-3">
          <span className="font-mono text-[28px] font-bold tabular-nums text-foreground">
            {row.portfolio_elix === null ? 'N/A' : `${fmt(row.portfolio_elix)} ELIX`}
          </span>
          <DeltaPill label="ALL" pct={row.portfolio_pct_change} />
        </div>

        <div className="mt-3 flex flex-wrap gap-2">
          <DeltaPill label="1H" pct={row.portfolio_pct_change_1h} />
          <DeltaPill label="7D" pct={row.portfolio_pct_change_7d} />
        </div>

        <div className="mt-4">
          <StarredSparkline
            color={momentum.color}
            points={row.portfolio_history.map((h) => ({ at: h.at, value: h.portfolio_elix }))}
          />
        </div>

        {row.top_holdings.length > 0 && (
          <div className="mt-4 flex flex-col gap-3 border-t border-white/10 pt-4">
            <div className="font-mono text-[10px] uppercase tracking-wider text-muted-foreground">Top holdings</div>
            {row.top_holdings.map((h) => (
              <div className="flex items-center justify-between gap-3" key={h.ticker}>
                <div className="flex min-w-0 items-center gap-2">
                  <span className="shrink-0 font-display text-[13px] font-semibold text-foreground">{h.ticker}</span>
                  <span className="h-1 w-16 shrink-0 overflow-hidden rounded-full bg-white/10">
                    <span
                      className="block h-full rounded-full"
                      style={{
                        width: `${Math.max(0, Math.min(100, h.pct_of_portfolio ?? 0))}%`,
                        background: 'hsl(var(--mode-accent))',
                      }}
                    />
                  </span>
                </div>
                <div className="flex shrink-0 items-baseline gap-2.5">
                  <span className="font-mono text-[12px] tabular-nums text-foreground">
                    {h.value_elix === null ? 'N/A' : fmt(h.value_elix)}
                  </span>
                  <span className="font-mono text-[11px] tabular-nums" style={{ color: heatmapGlow(h.pct_change_1d).color }}>
                    {pctLabel(h.pct_change_1d)}
                  </span>
                </div>
              </div>
            ))}
          </div>
        )}
      </Link>
    </div>
  );
}
