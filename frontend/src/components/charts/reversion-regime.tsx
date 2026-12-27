import { useState } from 'react';
import { EntityLink } from '@/components/panels/entity-link';
import { ExpandToggleButton } from '@/components/charts/expand-toggle-button';
import type { StockReversionPoint } from '@/types/api';

const REGIME_LABEL: Record<'mean_reverting' | 'momentum' | 'neutral', string> = {
  mean_reverting: 'Mean-Reverting',
  momentum: 'Momentum',
  neutral: 'Neutral',
};
const REGIME_BADGE_CLASS: Record<'mean_reverting' | 'momentum' | 'neutral', string> = {
  mean_reverting: 'bg-haze-400/15 text-haze-400',
  momentum: 'bg-ember-500/15 text-ember-500',
  neutral: 'bg-white/5 text-muted-foreground',
};
const COLUMNS = ['Symbol', 'Sector', 'Hourly ρ₁', 'Bars', 'Regime'];
const DEFAULT_ROWS_SHOWN = 6;

/** Lag-1 autocorrelation of HOURLY returns per ticker -- the fade-vs-ride
 * signal the 2026-09-08 pattern report found at hourly frequency, less
 * contaminated by the 5-month trend than the daily "Return Autocorrelation
 * Screen" above it. Negative = mean-reverting (fade the hourly move);
 * positive = momentum (ride it). Rows arrive most-negative-first from
 * db.stock_reversion_regime(); same non-sortable table + expand-toggle
 * pattern as TrendClassification. */
export function ReversionRegime({ rows }: { rows: StockReversionPoint[] }) {
  const [expanded, setExpanded] = useState(false);

  if (!rows.length) {
    return <div className="py-5 text-center text-[13px] text-muted-foreground">not enough data yet</div>;
  }

  const displayRows = expanded ? rows : rows.slice(0, DEFAULT_ROWS_SHOWN);

  return (
    <div>
      <div className="overflow-x-auto">
        <table className="w-full border-collapse text-[13px]">
          <thead>
            <tr>
              {COLUMNS.map((h) => (
                <th key={h} className="border-b border-white/10 pb-2 pr-2 text-left text-[10.5px] font-medium uppercase tracking-wider text-muted-foreground">
                  {h}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {displayRows.map((r) => (
              <tr key={r.symbol}>
                <td className="border-b border-white/10 py-2.5 pr-2 last:border-b-0">
                  <EntityLink accent="ember" to={`/stocks/${encodeURIComponent(r.symbol)}`}>
                    {r.symbol}
                  </EntityLink>
                </td>
                <td className="border-b border-white/10 py-2.5 pr-2 font-mono text-[12px] text-muted-foreground">{r.sector ?? 'N/A'}</td>
                <td className="border-b border-white/10 py-2.5 pr-2 font-mono text-[12.5px] tabular-nums">
                  {r.autocorr_hourly !== null ? `${r.autocorr_hourly >= 0 ? '+' : ''}${r.autocorr_hourly.toFixed(2)}` : 'N/A'}
                </td>
                <td className="border-b border-white/10 py-2.5 pr-2 font-mono text-[12px] tabular-nums text-muted-foreground">{r.n}</td>
                <td className="border-b border-white/10 py-2.5">
                  {r.regime ? (
                    <span className={`rounded-[5px] px-2 py-0.5 font-mono text-[10px] uppercase tracking-wider ${REGIME_BADGE_CLASS[r.regime]}`}>
                      {REGIME_LABEL[r.regime]}
                    </span>
                  ) : (
                    <span className="font-mono text-[11px] italic text-muted-foreground">insufficient data</span>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {rows.length > DEFAULT_ROWS_SHOWN && (
        <ExpandToggleButton
          expanded={expanded}
          onToggle={() => setExpanded((v) => !v)}
          expandLabel={`Show all ${rows.length}`}
          collapseLabel="Show top 6"
        />
      )}
    </div>
  );
}
