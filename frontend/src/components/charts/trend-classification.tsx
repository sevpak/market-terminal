import { useState } from 'react';
import { EntityLink } from '@/components/panels/entity-link';
import { ExpandToggleButton } from '@/components/charts/expand-toggle-button';
import type { StockTrendPoint } from '@/types/api';

const TREND_LABEL: Record<'trending' | 'mean-reverting' | 'random-walk', string> = {
  trending: 'Trending',
  'mean-reverting': 'Mean-Reverting',
  'random-walk': 'Random Walk',
};
const TREND_BADGE_CLASS: Record<'trending' | 'mean-reverting' | 'random-walk', string> = {
  trending: 'bg-ember-500/15 text-ember-500',
  'mean-reverting': 'bg-haze-400/15 text-haze-400',
  'random-walk': 'bg-white/5 text-muted-foreground',
};
const COLUMNS = ['Symbol', 'Sector', 'Days', 'Trend R²', 'Autocorr', 'Class'];
const DEFAULT_ROWS_SHOWN = 6;

/** Mean reversion vs. momentum classification -- idea #7,
 * the internal design notes. `r_squared`
 * (trend persistence, independent of direction) and `autocorr` (lag-1
 * daily-return autocorrelation, the momentum/reversion signal) are
 * genuinely different measures -- a symbol can have a strong clean
 * uptrend (high R²) without its daily returns being autocorrelated, so
 * don't expect the two columns to always agree. Deliberately NOT
 * sortable, same reasoning as VolatilityRegime: rows already arrive
 * pre-sorted by |autocorr| descending from db.stock_trend_classification().
 * Defaults to the top DEFAULT_ROWS_SHOWN with an expand toggle for the
 * rest (issue #314) -- same pattern as VolatilityRegime/CorrelationMatrix. */
export function TrendClassification({ rows }: { rows: StockTrendPoint[] }) {
  const [expanded, setExpanded] = useState(false);

  if (!rows.length) {
    return <div className="py-5 text-center text-[13px] text-muted-foreground">not enough data yet</div>;
  }

  const displayRows = expanded ? rows : rows.slice(0, DEFAULT_ROWS_SHOWN);

  return (
    <div>
      {/* overflow-x-auto: 6 columns plus symbol/sector text don't fit a
          mobile viewport (issue #317) -- same wrapper pattern as
          HoldersTable/VolumeTable/WhaleTrades; the table itself never
          shrinks below its natural width, it scrolls within this div
          instead of bleeding past the card edge. */}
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
              <tr>
                <td className="border-b border-white/10 py-2.5 pr-2 last:border-b-0">
                  <EntityLink accent="ember" to={`/stocks/${encodeURIComponent(r.symbol)}`}>
                    {r.symbol}
                  </EntityLink>
                </td>
                <td className="border-b border-white/10 py-2.5 pr-2 font-mono text-[12px] text-muted-foreground">{r.sector ?? 'N/A'}</td>
                <td className="border-b border-white/10 py-2.5 pr-2 font-mono text-[12px] tabular-nums text-muted-foreground">{r.days}</td>
                <td className="border-b border-white/10 py-2.5 pr-2 font-mono text-[12.5px] tabular-nums">{r.r_squared !== null ? r.r_squared.toFixed(2) : 'N/A'}</td>
                <td className="border-b border-white/10 py-2.5 pr-2 font-mono text-[12.5px] tabular-nums">{r.autocorr !== null ? r.autocorr.toFixed(2) : 'N/A'}</td>
                <td className="border-b border-white/10 py-2.5">
                  {r.trend_class ? (
                    <span className={`rounded-[5px] px-2 py-0.5 font-mono text-[10px] uppercase tracking-wider ${TREND_BADGE_CLASS[r.trend_class]}`}>
                      {TREND_LABEL[r.trend_class]}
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
