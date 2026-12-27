import { useState } from 'react';
import { ChevronDown } from 'lucide-react';
import { fmt, timeAgo } from '@/lib/format';
import { HEATMAP_LINE_ABOVE, HEATMAP_LINE_BELOW } from '@/lib/theme';
import { EntityLink } from '@/components/panels/entity-link';
import type { StockWhaleTrades } from '@/types/api';

const COLLAPSED_ROWS = 10;

function pct(v: number | null): string {
  return v === null ? 'N/A' : `${(v * 100).toFixed(2)}%`;
}

function DirectionDot({ direction }: { direction: 'buy' | 'sell' | null }) {
  if (!direction) return <span className="text-muted-foreground">·</span>;
  const color = direction === 'buy' ? HEATMAP_LINE_ABOVE : HEATMAP_LINE_BELOW;
  return (
    <span className="inline-flex items-center gap-1.5 font-mono text-[10px] uppercase tracking-wider" style={{ color }}>
      <span aria-hidden className="inline-block h-1.5 w-1.5 rounded-full" style={{ backgroundColor: color }} />
      {direction}
    </span>
  );
}

/** Show-N-then-expand toggle, same visual language as CorrelationMatrix's
 * "show full matrix" button -- reused here for two independent tables
 * rather than always rendering all 20 rows of each (issue: both tables
 * made the Flow tab too long by default). */
function ExpandToggle({ expanded, onClick, hiddenCount }: { expanded: boolean; onClick: () => void; hiddenCount: number }) {
  if (hiddenCount <= 0 && !expanded) return null;
  return (
    <button
      aria-expanded={expanded}
      className="mx-auto mt-3 flex w-fit items-center gap-1.5 rounded-[10px] border border-ember-500/30 bg-ember-500/10 px-3.5 py-1.5 font-mono text-[10px] uppercase tracking-wider text-ember-500 transition-colors hover:bg-ember-500/15"
      onClick={onClick}
      type="button"
    >
      {expanded ? 'Show fewer' : `Show ${hiddenCount} more`}
      <ChevronDown aria-hidden className={`h-3 w-3 transition-transform ${expanded ? 'rotate-180' : ''}`} />
    </button>
  );
}

const TRADE_COLUMNS = ['Time', 'Symbol', 'Trader', 'Direction', 'Notional', 'Impact', 'Particip.', 'vs Size'];
const TRADER_COLUMNS = ['Trader', 'Trades', 'Avg Size', 'Max Size', 'Avg Impact'];

/** Trade size distribution / whale detection -- idea #10,
 * the internal design notes. Direction is
 * already resolved server-side (db.stock_whale_trades() derives it from
 * price vs. price_after, not the trade feed's `side` field, same fix as
 * #276/OrderFlow) -- this just renders the largest individual trades and
 * a per-trader size/impact breakdown, both pre-sorted server-side and
 * deliberately not client-sortable (same reasoning as VolatilityRegime/
 * TopStocksTable elsewhere in this codebase). Each table defaults to its
 * top 10 rows with its own independent expand toggle, rather than always
 * showing all 20 -- both tables stacked at full length made this panel
 * the tallest thing on the Flow tab. Side by side at lg+ (each table
 * still has plenty of its own room, unlike the narrower bar-lists in
 * OrderFlow/ShortInterest, which switch to columns earlier at sm+);
 * single column below that, where two 5-6-column tables would get too
 * cramped. */
export function WhaleTrades({ data }: { data: StockWhaleTrades }) {
  const { trades, by_trader } = data;
  const [tradesExpanded, setTradesExpanded] = useState(false);
  const [tradersExpanded, setTradersExpanded] = useState(false);

  if (!trades.length) {
    return <div className="py-5 text-center text-[13px] text-muted-foreground">no trades in the last 24h</div>;
  }

  const visibleTrades = tradesExpanded ? trades : trades.slice(0, COLLAPSED_ROWS);
  const visibleTraders = tradersExpanded ? by_trader : by_trader.slice(0, COLLAPSED_ROWS);

  return (
    <div className="grid grid-cols-1 gap-8 lg:grid-cols-2 lg:gap-6">
      <div>
        <h3 className="mb-2 font-mono text-[10.5px] uppercase tracking-wider text-muted-foreground">Largest Trades</h3>
        <div className="overflow-x-auto">
          <table className="w-full border-collapse text-[13px]">
            <thead>
              <tr>
                {TRADE_COLUMNS.map((h) => (
                  <th key={h} className="border-b border-white/10 pb-2 pr-2 text-left text-[10.5px] font-medium uppercase tracking-wider text-muted-foreground">
                    {h}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {visibleTrades.map((t) => (
                <tr key={t.id}>
                  <td className="border-b border-white/10 py-2.5 pr-2 last:border-b-0 font-mono text-[11.5px] text-muted-foreground">{timeAgo(t.at)}</td>
                  <td className="border-b border-white/10 py-2.5 pr-2">
                    <EntityLink accent="ember" to={`/stocks/${encodeURIComponent(t.symbol)}`}>
                      {t.symbol}
                    </EntityLink>
                  </td>
                  <td className="border-b border-white/10 py-2.5 pr-2 font-mono text-[12px] text-muted-foreground">{t.trader_name ?? 'N/A'}</td>
                  <td className="border-b border-white/10 py-2.5 pr-2">
                    <DirectionDot direction={t.direction} />
                  </td>
                  <td className="border-b border-white/10 py-2.5 pr-2 font-mono text-[12.5px] tabular-nums text-foreground">${fmt(t.notional)}</td>
                  <td className="border-b border-white/10 py-2.5 pr-2 font-mono text-[12px] tabular-nums text-muted-foreground">{pct(t.price_impact)}</td>
                  <td className="border-b border-white/10 py-2.5 pr-2 font-mono text-[12px] tabular-nums text-muted-foreground">
                    {t.participation_pct == null ? 'N/A' : `${t.participation_pct.toFixed(2)}%`}
                  </td>
                  <td
                    className="border-b border-white/10 py-2.5 font-mono text-[12px] tabular-nums"
                    style={{ color: t.impact_residual != null && t.impact_residual >= 2 ? HEATMAP_LINE_BELOW : undefined }}
                  >
                    {t.impact_residual == null ? 'N/A' : `${t.impact_residual.toFixed(1)}×`}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <ExpandToggle expanded={tradesExpanded} hiddenCount={trades.length - COLLAPSED_ROWS} onClick={() => setTradesExpanded((v) => !v)} />
      </div>

      {by_trader.length > 0 && (
        <div>
          <h3 className="mb-2 font-mono text-[10.5px] uppercase tracking-wider text-muted-foreground">By Trader</h3>
          <div className="overflow-x-auto">
            <table className="w-full border-collapse text-[13px]">
              <thead>
                <tr>
                  {TRADER_COLUMNS.map((h) => (
                    <th key={h} className="border-b border-white/10 pb-2 pr-2 text-left text-[10.5px] font-medium uppercase tracking-wider text-muted-foreground">
                      {h}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {visibleTraders.map((s) => (
                  <tr key={`${s.trader_type}-${s.trader_name}`}>
                    <td className="border-b border-white/10 py-2.5 pr-2 last:border-b-0 font-mono text-[12px] text-foreground">{s.trader_name ?? 'N/A'}</td>
                    <td className="border-b border-white/10 py-2.5 pr-2 font-mono text-[12.5px] tabular-nums">{s.trade_count}</td>
                    <td className="border-b border-white/10 py-2.5 pr-2 font-mono text-[12.5px] tabular-nums">${fmt(s.avg_notional)}</td>
                    <td className="border-b border-white/10 py-2.5 pr-2 font-mono text-[12.5px] tabular-nums">${fmt(s.max_notional)}</td>
                    <td className="border-b border-white/10 py-2.5 font-mono text-[12px] tabular-nums text-muted-foreground">{pct(s.avg_price_impact)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <ExpandToggle expanded={tradersExpanded} hiddenCount={by_trader.length - COLLAPSED_ROWS} onClick={() => setTradersExpanded((v) => !v)} />
        </div>
      )}
    </div>
  );
}
