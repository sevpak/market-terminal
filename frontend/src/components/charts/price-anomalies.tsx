import { useState } from 'react';
import { EntityLink } from '@/components/panels/entity-link';
import { ExpandToggleButton } from '@/components/charts/expand-toggle-button';
import { SortableTh } from '@/components/panels/sortable-th';
import { useSortableRows } from '@/lib/use-sortable-rows';
import { heatmapGlow } from '@/lib/theme';
import type { StockAnomalyPoint } from '@/types/api';

const DEFAULT_ROWS_SHOWN = 6;

/** Automatic price anomaly detection per ticker -- idea #303,
 * the internal design notes. Most recent
 * day's return z-scored against the preceding (up to 30) days' returns.
 * Rows arrive most-extreme-first from db.stock_price_anomalies() and keep
 * that order until a header is clicked (same as VolatilityRegime). Defaults to the
 * top DEFAULT_ROWS_SHOWN with an expand toggle for the rest (issue
 * #314) -- same pattern as VolatilityRegime/CorrelationMatrix. */
interface Props {
  rows: StockAnomalyPoint[];
  /** Detail-page link per symbol; defaults to the Stock Terminal's. */
  hrefFor?: (symbol: string) => string;
  linkAccent?: 'palette' | 'ember' | 'azure' | 'violet';
  /** Obsidian tokens have no sector, so its Structure page hides the column. */
  showSector?: boolean;
}

const stockHref = (symbol: string) => `/stocks/${encodeURIComponent(symbol)}`;

type AnomalyCol = 'symbol' | 'sector' | 'date' | 'latest_return' | 'z_score' | 'is_anomaly';

// Flag sorts Anomaly above Normal; "insufficient data" sorts last.
function anomalyValue(r: StockAnomalyPoint, col: AnomalyCol): string | number | null {
  if (col === 'is_anomaly') return r.is_anomaly === null ? null : Number(r.is_anomaly);
  return r[col];
}

export function PriceAnomalies({ rows, hrefFor = stockHref, linkAccent = 'ember', showSector = true }: Props) {
  const columns: { label: string; col: AnomalyCol }[] = [
    { label: 'Symbol', col: 'symbol' },
    ...(showSector ? [{ label: 'Sector', col: 'sector' as const }] : []),
    { label: 'Date', col: 'date' },
    { label: 'Return', col: 'latest_return' },
    { label: 'Z-Score', col: 'z_score' },
    { label: 'Flag', col: 'is_anomaly' },
  ];
  const [expanded, setExpanded] = useState(false);
  const { sorted, sort, toggleSort } = useSortableRows<StockAnomalyPoint, AnomalyCol>(rows, null, { getValue: anomalyValue, firstDir: 'desc' });

  if (!rows.length) {
    return <div className="py-5 text-center text-[13px] text-muted-foreground">not enough data yet</div>;
  }

  const displayRows = expanded ? sorted : sorted.slice(0, DEFAULT_ROWS_SHOWN);

  return (
    <div>
      {/* overflow-x-auto: same mobile overflow fix as TrendClassification
          (issue #317) -- 6 columns don't fit a narrow viewport. */}
      <div className="overflow-x-auto">
        <table className="w-full border-collapse text-[13px]">
          <thead>
            <tr>
              {columns.map((c) => (
                <SortableTh className="border-b border-white/10 pb-2 pr-2 text-left text-[10.5px] font-medium uppercase tracking-wider text-muted-foreground" col={c.col} key={c.col} label={c.label} sort={sort} toggleSort={toggleSort} />
              ))}
            </tr>
          </thead>
          <tbody>
            {displayRows.map((r) => (
              <tr key={r.symbol}>
                <td className="border-b border-white/10 py-2.5 pr-2 last:border-b-0">
                  <EntityLink accent={linkAccent} to={hrefFor(r.symbol)}>
                    {r.symbol}
                  </EntityLink>
                </td>
                {showSector && <td className="border-b border-white/10 py-2.5 pr-2 font-mono text-[12px] text-muted-foreground">{r.sector ?? 'N/A'}</td>}
                <td className="border-b border-white/10 py-2.5 pr-2 font-mono text-[12px] text-muted-foreground">{r.date ?? 'N/A'}</td>
                <td className="border-b border-white/10 py-2.5 pr-2 font-mono text-[12.5px] tabular-nums" style={{ color: heatmapGlow(r.latest_return !== null ? r.latest_return * 100 : null).color }}>
                  {r.latest_return !== null ? `${r.latest_return >= 0 ? '+' : ''}${(r.latest_return * 100).toFixed(2)}%` : 'N/A'}
                </td>
                <td className="border-b border-white/10 py-2.5 pr-2 font-mono text-[12.5px] tabular-nums">{r.z_score !== null ? r.z_score.toFixed(2) : 'N/A'}</td>
                <td className="border-b border-white/10 py-2.5">
                  {r.is_anomaly === null ? (
                    <span className="font-mono text-[11px] italic text-muted-foreground">insufficient data</span>
                  ) : r.is_anomaly ? (
                    <span className="rounded-[5px] bg-[hsl(var(--mode-accent)/0.15)] px-2 py-0.5 font-mono text-[10px] uppercase tracking-wider text-[hsl(var(--mode-accent))]">Anomaly</span>
                  ) : (
                    <span className="rounded-[5px] bg-white/5 px-2 py-0.5 font-mono text-[10px] uppercase tracking-wider text-muted-foreground">Normal</span>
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
