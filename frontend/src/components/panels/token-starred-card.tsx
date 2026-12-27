import { Link } from 'react-router-dom';
import { X } from 'lucide-react';
import { fmt, pctLabel, timeAgo } from '@/lib/format';
import { heatmapGlow, HEATMAP_LINE_ABOVE, HEATMAP_LINE_BELOW } from '@/lib/theme';
import { StarredSparkline } from '@/components/charts/starred-sparkline';
import type { TokenStarredRow } from '@/types/api';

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

export function TokenStarredCard({
  row,
  rank,
  total,
  onUnstar,
}: {
  row: TokenStarredRow;
  rank: number;
  total: number;
  onUnstar: () => void;
}) {
  const momentum = heatmapGlow(row.pct_change_1d);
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
      <Link className="block text-inherit no-underline" to={`/obsidian/token/${encodeURIComponent(row.ticker)}`}>
        <div className="mb-3 flex items-baseline gap-2 pr-8">
          <span className="font-display text-[19px] font-semibold text-foreground">{row.ticker}</span>
          <span className="truncate font-mono text-[11px] uppercase tracking-wider text-muted-foreground">{row.name}</span>
        </div>

        <div className="flex flex-wrap items-baseline gap-3">
          <span className="font-mono text-[28px] font-bold tabular-nums text-foreground">
            {row.price === null ? 'N/A' : fmt(row.price, 6)}
          </span>
          <DeltaPill label="1D" pct={row.pct_change_1d} />
        </div>

        <div className="mt-3 flex flex-wrap gap-2">
          <DeltaPill label="1H" pct={row.pct_change_1h} />
          <DeltaPill label="7D" pct={row.pct_change_7d} />
          <DeltaPill label="30D" pct={row.pct_change_30d} />
        </div>

        <div className="mt-4 flex gap-6 border-t border-white/10 pt-4">
          <div>
            <div className="font-mono text-[10px] uppercase tracking-wider text-muted-foreground">Liquidity</div>
            <div className="mt-1 font-mono text-[14px] font-semibold tabular-nums text-foreground">
              {row.liquidity_elix === null ? 'N/A' : `${fmt(row.liquidity_elix)} ELIX`}
            </div>
          </div>
          <div>
            <div className="font-mono text-[10px] uppercase tracking-wider text-muted-foreground">Rank (starred)</div>
            <div className="mt-1 font-mono text-[14px] font-semibold tabular-nums text-foreground">
              {rank} of {total}
            </div>
          </div>
        </div>

        <div className="mt-4">
          <StarredSparkline
            color={momentum.color}
            points={row.price_history.map((h) => ({ at: h.at, value: h.price }))}
          />
        </div>

        {row.recent_trades.length > 0 && (
          <div className="mt-4 border-t border-white/10 pt-4">
            <div className="mb-2 font-mono text-[10px] uppercase tracking-wider text-muted-foreground">Recent trades</div>
            <div className="flex flex-col">
              {row.recent_trades.map((t, i) => {
                const sideColor = t.side === 'sell' ? HEATMAP_LINE_BELOW : HEATMAP_LINE_ABOVE;
                return (
                  <div
                    className="flex items-center justify-between gap-3 py-1 font-mono text-[12px] text-muted-foreground border-white/5"
                    key={`${t.at}-${i}`}
                    style={i > 0 ? { borderTopWidth: 1, borderTopStyle: 'solid' } : undefined}
                  >
                    <span className="truncate font-medium text-foreground">{t.trader}</span>
                    <span className="shrink-0 text-[11px] text-muted-foreground">{timeAgo(t.at)}</span>
                    <span className="shrink-0 tabular-nums" style={{ color: sideColor }}>
                      {t.token_amount === null ? 'N/A' : fmt(t.token_amount)}
                      {t.price !== null ? ` @ ${fmt(t.price, 4)}` : ''}
                    </span>
                  </div>
                );
              })}
            </div>
          </div>
        )}
      </Link>
    </div>
  );
}
