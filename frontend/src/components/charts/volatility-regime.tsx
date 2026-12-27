import { useState } from 'react';
import { EntityLink } from '@/components/panels/entity-link';
import { ExpandToggleButton } from '@/components/charts/expand-toggle-button';
import { SortableTh } from '@/components/panels/sortable-th';
import { useSortableRows } from '@/lib/use-sortable-rows';
import type { StockVolatilityPoint } from '@/types/api';

const REGIME_LABEL: Record<'calm' | 'turbulent', string> = { calm: 'Calm', turbulent: 'Turbulent' };
const DEFAULT_ROWS_SHOWN = 6;

/** Rolling volatility regime per ticker -- idea #5,
 * the internal design notes "Ratio" is
 * recent (24h) stdev of sqrt(dt)-normalized returns over a 30-day
 * baseline stdev of the same (db.stock_volatility_regime(), issue #312
 * fix) -- >= VOLATILITY_TURBULENT_RATIO (db.py) flags "Turbulent". Rows
 * arrive most-turbulent-first from the server and stay in that order until
 * a header is clicked (useSortableRows with no initial column, so the
 * pre-ranked list is never flipped on first render). Defaults
 * to the top DEFAULT_ROWS_SHOWN with an expand toggle for the rest
 * (issue #314) -- same "most-notable slice, expand for the full 21"
 * pattern as CorrelationMatrix's own top-pairs list. */
interface Props {
  rows: (StockVolatilityPoint & { realized_vol?: number })[];
  /** Detail-page link per symbol; defaults to the Stock Terminal's. */
  hrefFor?: (symbol: string) => string;
  linkAccent?: 'palette' | 'ember' | 'azure' | 'violet';
  /** Obsidian tokens have no sector, so its Structure page hides the column. */
  showSector?: boolean;
  /** Adds a realized-vol column (Obsidian's rows carry `realized_vol`). */
  showRealizedVol?: boolean;
}

const stockHref = (symbol: string) => `/stocks/${encodeURIComponent(symbol)}`;

type Row = Props['rows'][number];
type VolCol = 'symbol' | 'sector' | 'realized_vol' | 'regime' | 'ratio';

// Regime sorts turbulent above calm; rows with no call sort last.
function volValue(r: Row, col: VolCol): string | number | null {
  if (col === 'regime') return r.regime === null ? null : r.regime === 'turbulent' ? 1 : 0;
  if (col === 'realized_vol') return r.realized_vol ?? null;
  return r[col];
}

export function VolatilityRegime({ rows, hrefFor = stockHref, linkAccent = 'ember', showSector = true, showRealizedVol = false }: Props) {
  const columns: { label: string; col: VolCol }[] = [
    { label: 'Symbol', col: 'symbol' },
    ...(showSector ? [{ label: 'Sector', col: 'sector' as const }] : []),
    ...(showRealizedVol ? [{ label: 'Realized vol', col: 'realized_vol' as const }] : []),
    { label: 'Regime', col: 'regime' },
    { label: 'Ratio', col: 'ratio' },
  ];
  const [expanded, setExpanded] = useState(false);
  const { sorted, sort, toggleSort } = useSortableRows<Row, VolCol>(rows, null, { getValue: volValue, firstDir: 'desc' });

  if (!rows.length) {
    return <div className="py-5 text-center text-[13px] text-muted-foreground">not enough data yet</div>;
  }

  const displayRows = expanded ? sorted : sorted.slice(0, DEFAULT_ROWS_SHOWN);

  return (
    <div>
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
              {showRealizedVol && (
                <td className="border-b border-white/10 py-2.5 pr-2 font-mono text-[12.5px] tabular-nums">
                  {r.realized_vol !== undefined ? `${(r.realized_vol * 100).toFixed(1)}%` : 'N/A'}
                </td>
              )}
              <td className="border-b border-white/10 py-2.5 pr-2">
                {r.regime ? (
                  <span
                    className={`rounded-[5px] px-2 py-0.5 font-mono text-[10px] uppercase tracking-wider ${
                      r.regime === 'turbulent' ? 'bg-[hsl(var(--mode-accent)/0.15)] text-[hsl(var(--mode-accent))]' : 'bg-white/5 text-muted-foreground'
                    }`}
                  >
                    {REGIME_LABEL[r.regime]}
                  </span>
                ) : (
                  <span className="font-mono text-[11px] italic text-muted-foreground">insufficient data</span>
                )}
              </td>
              <td className="border-b border-white/10 py-2.5 font-mono text-[12.5px] tabular-nums">{r.ratio !== null ? `${r.ratio.toFixed(2)}×` : 'N/A'}</td>
            </tr>
          ))}
        </tbody>
      </table>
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
