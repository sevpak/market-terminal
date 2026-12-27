import { Link } from 'react-router-dom';
import { fmt, pctLabel } from '@/lib/format';
import { heatmapGlow } from '@/lib/theme';
import type { GemPrice } from '@/types/api';

/** One gem type's overview card -- not a reuse of InstrumentHero (that
 * component is sized for one prominent per-page value with count-up
 * animation, not three simultaneous small cards); this is a dedicated
 * lightweight card instead, closer in spirit to a single market-heatmap
 * tile than to a hero. Momentum color (delta pill) is always
 * heatmapGlow() red/green, never the mode's own azure accent -- momentum
 * stays classic stock-ticker red/green everywhere in this app
 * (docs/frontend-design-notes.md). */
export function GemCard({ gem }: { gem: GemPrice }) {
  const momentum = heatmapGlow(gem.change);
  return (
    <Link
      className="glass glass-hover block rounded-3xl p-6 text-inherit no-underline sm:p-7"
      title={gem.description ?? undefined}
      to={`/gems/${encodeURIComponent(gem.gem_type)}`}
    >
      <div className="mb-3 flex items-center justify-between">
        <span className="font-display text-[16px] font-semibold text-foreground">{gem.gem_type}</span>
        {gem.condition && (
          <span className="font-mono text-[10.5px] uppercase tracking-wider text-muted-foreground">
            {gem.condition}
          </span>
        )}
      </div>
      <div className="font-mono text-[28px] font-bold tabular-nums text-foreground">{fmt(gem.current_price)}</div>
      <div className="mt-1 font-mono text-[13px] font-semibold" style={{ color: momentum.color }}>
        {pctLabel(gem.change)}
      </div>
      {/* "Vs base" reuses premium_percent directly rather than re-deriving
          current/base -- confirmed live (2026-09-06) that upstream's
          premium_percent/price_ratio are computed against base_price, not
          fair_value, despite this page's own Structure copy calling it
          "premium above fair value"; same field, so don't recompute it. */}
      <div className="mt-4 grid grid-cols-3 gap-2 border-t border-white/10 pt-3">
        <div className="min-w-0">
          <div className="font-mono text-[9.5px] uppercase tracking-wider text-muted-foreground">Fair</div>
          <div className="mt-0.5 truncate font-mono text-[12px] tabular-nums text-foreground">{fmt(gem.fair_value)}</div>
        </div>
        <div className="min-w-0">
          <div className="font-mono text-[9.5px] uppercase tracking-wider text-muted-foreground">Vs base</div>
          <div className="mt-0.5 truncate font-mono text-[12px] tabular-nums text-foreground">
            {gem.premium_percent === null ? '-' : pctLabel(gem.premium_percent)}
          </div>
        </div>
        <div className="min-w-0">
          <div className="font-mono text-[9.5px] uppercase tracking-wider text-muted-foreground">24h trades</div>
          <div className="mt-0.5 truncate font-mono text-[12px] tabular-nums text-foreground">{gem.trades_today ?? '-'}</div>
        </div>
      </div>
    </Link>
  );
}
