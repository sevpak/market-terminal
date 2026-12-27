import { divergingColor } from '@/lib/theme';
import { fmt } from '@/lib/format';
import { EntityLink } from '@/components/panels/entity-link';
import type { StockOrderFlow } from '@/types/api';

function imbalanceLabel(imbalance: number | null): string {
  if (imbalance === null) return 'N/A';
  return `${imbalance >= 0 ? '+' : ''}${imbalance.toFixed(2)}`;
}

/** Real-player buy/sell order flow -- idea #8,
 * the internal design notes. Direction is
 * already resolved server-side (db.stock_player_order_flow() derives it
 * from price_after vs. price, not the trade feed's inverted `side` field)
 * -- this component just renders the aggregate + per-symbol breakdown.
 * `imbalance` reuses divergingColor (theme.ts), the same -1..1 diverging
 * scale the correlation matrix uses, so "buy-skewed" reads green and
 * "sell-skewed" reads red consistently with the rest of the Stock
 * Terminal's momentum coloring. */
export function OrderFlow({ data }: { data: StockOrderFlow }) {
  const { overall, by_symbol } = data;
  const totalTrades = overall.buy_count + overall.sell_count;

  if (totalTrades === 0) {
    return <div className="py-5 text-center text-[13px] text-muted-foreground">not enough player trades yet</div>;
  }

  const overallColor = divergingColor(overall.imbalance);

  return (
    <div>
      <div className="mb-6 grid grid-cols-2 gap-3 sm:grid-cols-4">
        <div className="glass rounded-2xl p-4">
          <div className="mb-1.5 text-[10.5px] uppercase tracking-wider text-muted-foreground">Price-up events</div>
          <div className="font-mono text-[19px] font-semibold text-foreground">{overall.buy_count}</div>
        </div>
        <div className="glass rounded-2xl p-4">
          <div className="mb-1.5 text-[10.5px] uppercase tracking-wider text-muted-foreground">Price-down events</div>
          <div className="font-mono text-[19px] font-semibold text-foreground">{overall.sell_count}</div>
        </div>
        <div className="glass rounded-2xl p-4">
          <div className="mb-1.5 text-[10.5px] uppercase tracking-wider text-muted-foreground">Price-up notional</div>
          <div className="font-mono text-[19px] font-semibold text-foreground">${fmt(overall.buy_notional)}</div>
        </div>
        <div className="glass rounded-2xl p-4">
          <div className="mb-1.5 text-[10.5px] uppercase tracking-wider text-muted-foreground">Price-down notional</div>
          <div className="font-mono text-[19px] font-semibold text-foreground">${fmt(overall.sell_notional)}</div>
        </div>
        <div className="glass rounded-2xl p-4">
          <div className="mb-1.5 text-[10.5px] uppercase tracking-wider text-muted-foreground">Count Imbalance</div>
          <div className="font-mono text-[19px] font-semibold" style={{ color: overallColor }}>
            {imbalanceLabel(overall.imbalance)}
          </div>
        </div>
        <div className="glass rounded-2xl p-4">
          <div className="mb-1.5 text-[10.5px] uppercase tracking-wider text-muted-foreground">Notional Imbalance</div>
          <div className="font-mono text-[19px] font-semibold" style={{ color: divergingColor(overall.notional_imbalance) }}>
            {imbalanceLabel(overall.notional_imbalance)}
          </div>
        </div>
      </div>

      {by_symbol.length > 0 && (
        // CSS multi-column, not a grid -- fills top-to-bottom in the first
        // column before wrapping to the second (a grid would interleave
        // row-major, splitting a ranked list oddly across columns).
        // break-inside-avoid keeps a single row from splitting across the
        // column break; single column on mobile, where two columns would
        // be too cramped for the bar + value.
        <div className="columns-1 sm:columns-2 sm:gap-x-8">
          {by_symbol.map((s) => {
            const color = divergingColor(s.imbalance);
            return (
              <div className="grid grid-cols-[1fr_auto_56px] items-center gap-3 break-inside-avoid py-1" key={s.symbol}>
                <div className="font-mono text-[12px] text-foreground">
                  <EntityLink accent="ember" to={`/stocks/${encodeURIComponent(s.symbol)}`}>
                    {s.symbol}
                  </EntityLink>
                  <span className="ml-2 text-muted-foreground">
                    {s.buy_count} price-up / {s.sell_count} price-down
                  </span>
                </div>
                <div className="h-1.5 w-16 overflow-hidden rounded-full bg-white/5 sm:w-20">
                  <div className="h-full rounded-full" style={{ width: `${Math.abs(s.imbalance ?? 0) * 100}%`, backgroundColor: color }} />
                </div>
                <div className="text-right font-mono text-[12px] font-semibold tabular-nums" style={{ color }}>
                  {imbalanceLabel(s.imbalance)}
                </div>
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
}
