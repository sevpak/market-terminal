import { fmt } from '@/lib/format';
import { EntityLink } from '@/components/panels/entity-link';
import type { StockShortActivity } from '@/types/api';

function activityLabel(eventImbalance: number | null): string {
  if (eventImbalance === null) return 'N/A';
  return `${eventImbalance >= 0 ? '+' : ''}${eventImbalance.toFixed(2)}`;
}

/** Observed short activity -- idea #9,
 * the internal design notes. Event counts
 * and notional, not a running net-position figure -- open/close events
 * don't reliably pair up in this data (db.stock_short_interest()'s own
 * docstring has the full reasoning). `event_imbalance` is a neutral
 * close/open event ratio, not a position or directional signal. */
export function ShortInterest({ data }: { data: StockShortActivity }) {
  const { overall, by_symbol } = data;
  const totalEvents = overall.open_count + overall.close_count;

  if (totalEvents === 0) {
    return <div className="py-5 text-center text-[13px] text-muted-foreground">no short activity yet</div>;
  }

  return (
    <div>
      <div className="mb-6 grid grid-cols-2 gap-3 sm:grid-cols-4">
        <div className="glass rounded-2xl p-4">
          <div className="mb-1.5 text-[10.5px] uppercase tracking-wider text-muted-foreground">Opens</div>
          <div className="font-mono text-[19px] font-semibold text-foreground">{overall.open_count}</div>
        </div>
        <div className="glass rounded-2xl p-4">
          <div className="mb-1.5 text-[10.5px] uppercase tracking-wider text-muted-foreground">Closes</div>
          <div className="font-mono text-[19px] font-semibold text-foreground">{overall.close_count}</div>
        </div>
        <div className="glass rounded-2xl p-4">
          <div className="mb-1.5 text-[10.5px] uppercase tracking-wider text-muted-foreground">Open Notional</div>
          <div className="font-mono text-[19px] font-semibold text-foreground">${fmt(overall.open_notional)}</div>
        </div>
        <div className="glass rounded-2xl p-4">
          <div className="mb-1.5 text-[10.5px] uppercase tracking-wider text-muted-foreground">Event Imbalance</div>
          <div className="font-mono text-[19px] font-semibold text-muted-foreground">
            {activityLabel(overall.event_imbalance)}
          </div>
        </div>
      </div>

      {by_symbol.length > 0 && (
        // CSS multi-column, not a grid -- fills top-to-bottom in the first
        // column before wrapping to the second, same reasoning as
        // OrderFlow's identical list.
        <div className="columns-1 sm:columns-2 sm:gap-x-8">
          {by_symbol.map((s) => {
            return (
              <div className="grid grid-cols-[1fr_auto_56px] items-center gap-3 break-inside-avoid py-1" key={s.symbol}>
                <div className="font-mono text-[12px] text-foreground">
                  <EntityLink accent="ember" to={`/stocks/${encodeURIComponent(s.symbol)}`}>
                    {s.symbol}
                  </EntityLink>
                  <span className="ml-2 text-muted-foreground">
                    {s.open_count} open / {s.close_count} close
                  </span>
                </div>
                <div className="h-1.5 w-16 overflow-hidden rounded-full bg-white/5 sm:w-20">
                  <div className="h-full rounded-full bg-haze-400/60" style={{ width: `${Math.abs(s.event_imbalance ?? 0) * 100}%` }} />
                </div>
                <div className="text-right font-mono text-[12px] font-semibold tabular-nums text-muted-foreground">
                  {activityLabel(s.event_imbalance)}
                </div>
              </div>
            );
          })}
        </div>
      )}

      <p className="mt-5 text-center text-[11px] text-muted-foreground">
        Open/close events since collection began -- descriptive event activity only; no position ledger is reconstructed.
      </p>
    </div>
  );
}
