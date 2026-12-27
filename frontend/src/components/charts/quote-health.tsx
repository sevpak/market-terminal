import { useState } from 'react';
import { EntityLink } from '@/components/panels/entity-link';
import { ExpandToggleButton } from '@/components/charts/expand-toggle-button';
import type { StockQuoteHealthPoint } from '@/types/api';

const COLUMNS = ['Symbol', 'Sector', 'Bid / Ask', 'Eff. Spread', 'Flag'];
const DEFAULT_ROWS_SHOWN = 6;

const FLAG_CHIP: Record<'ok' | 'wide' | 'untradeable', { label: string; className: string }> = {
  ok: { label: 'OK', className: 'bg-white/5 text-muted-foreground' },
  wide: { label: 'Wide', className: 'bg-ember-500/15 text-ember-500' },
  untradeable: { label: 'Untradeable', className: 'bg-ember-500/25 text-ember-300' },
};

function fmtPrice(n: number | null): string {
  if (n === null) return 'N/A';
  return n >= 1 ? n.toFixed(2) : n.toFixed(4);
}

/** Effective bid/ask spread per ticker `(ask - bid) / price`, classified
 * against QUOTE_SPREAD_WIDE_PCT / _UNTRADEABLE_PCT in db.py. The stored
 * liquidity_healthy/warning/critical flags have never fired and are blind
 * to this (GLSS/NEWZ quote 60-125% wide against a 0.2 absolute spread
 * everywhere else) -- see the 2026-09-08 pattern report. Rows arrive
 * worst-first from db.stock_quote_health(); same non-sortable table +
 * expand-toggle pattern as PriceAnomalies. */
export function QuoteHealth({ rows }: { rows: StockQuoteHealthPoint[] }) {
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
                <td className="border-b border-white/10 py-2.5 pr-2 font-mono text-[12px] tabular-nums text-muted-foreground">
                  {r.bid === null || r.ask === null ? 'no quote' : `${fmtPrice(r.bid)} / ${fmtPrice(r.ask)}`}
                </td>
                <td className="border-b border-white/10 py-2.5 pr-2 font-mono text-[12.5px] tabular-nums">
                  {r.eff_spread === null ? 'N/A' : `${(r.eff_spread * 100).toFixed(r.eff_spread >= 0.1 ? 0 : 2)}%`}
                </td>
                <td className="border-b border-white/10 py-2.5">
                  {r.flag === null ? (
                    <span className="font-mono text-[11px] italic text-muted-foreground">no quote</span>
                  ) : (
                    <span className={`rounded-[5px] px-2 py-0.5 font-mono text-[10px] uppercase tracking-wider ${FLAG_CHIP[r.flag].className}`}>
                      {FLAG_CHIP[r.flag].label}
                    </span>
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
