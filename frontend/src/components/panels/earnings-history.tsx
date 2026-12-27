import { fmt } from '@/lib/format';
import { divergingColor } from '@/lib/theme';
import type { EarningsKeyDriver, EarningsReport } from '@/types/api';

function pctOrDash(n: number | null): string {
  return n == null ? '-' : `${n >= 0 ? '+' : ''}${(n * 100).toFixed(1)}%`;
}

/** Earnings-history section for a stock detail page -- one row per
 * released report, newest first (already sorted by
 * /api/admin/stocks/<symbol>/earnings). key_drivers arrives as a raw JSON
 * string (db.py stores it that way since its shape varies by sector, see
 * the design doc) -- parsed here at render time. */
export function EarningsHistory({ rows }: { rows: EarningsReport[] }) {
  if (!rows.length) {
    return <div className="py-5 text-center text-[13px] text-muted-foreground">no earnings history yet</div>;
  }

  return (
    <div className="max-h-[420px] space-y-4 overflow-y-auto">
      {rows.map((row) => {
        let drivers: EarningsKeyDriver[] = [];
        try {
          drivers = JSON.parse(row.key_drivers) as EarningsKeyDriver[];
        } catch {
          drivers = [];
        }
        return (
          <div key={row.id} className="border-b border-white/10 pb-4 last:border-b-0">
            <div className="mb-2 flex items-center justify-between font-mono text-[12px]">
              <span className="uppercase tracking-wider text-ember-500">{row.period_label ?? 'N/A'}</span>
              <span className="text-muted-foreground">
                {row.report_date ? new Date(row.report_date).toLocaleDateString() : 'N/A'}
              </span>
            </div>
            <div className="grid grid-cols-3 gap-2 font-mono text-[12.5px]">
              <div>
                <div className="text-[10.5px] uppercase tracking-wider text-muted-foreground">Revenue</div>
                <div>{fmt(row.revenue)}</div>
              </div>
              <div>
                <div className="text-[10.5px] uppercase tracking-wider text-muted-foreground">Earnings</div>
                <div>{fmt(row.earnings)}</div>
              </div>
              <div>
                <div className="text-[10.5px] uppercase tracking-wider text-muted-foreground">EPS</div>
                <div>{row.eps != null ? row.eps.toFixed(4) : 'N/A'}</div>
              </div>
            </div>
            {(row.revenue_surprise != null || row.earnings_surprise != null) && (
              <div className="mt-2 flex gap-4 font-mono text-[11.5px]">
                {row.revenue_surprise != null && (
                  <span>
                    <span className="text-muted-foreground">Rev surprise </span>
                    <span style={{ color: divergingColor(row.revenue_surprise) }}>
                      {pctOrDash(row.revenue_surprise)}
                    </span>
                  </span>
                )}
                {row.earnings_surprise != null && (
                  <span>
                    <span className="text-muted-foreground">Earn surprise </span>
                    <span style={{ color: divergingColor(row.earnings_surprise) }}>
                      {pctOrDash(row.earnings_surprise)}
                    </span>
                  </span>
                )}
              </div>
            )}
            {row.reaction && (
              <div className="mt-1 font-mono text-[11px] text-muted-foreground">
                after release:
                {' '}+15m {pctOrDash(row.reaction.r_15m)} ·
                {' '}+1h {pctOrDash(row.reaction.r_1h)} ·
                {' '}+24h {pctOrDash(row.reaction.r_24h)}
                {row.reaction.vol_ratio_1h != null && ` · vol ${row.reaction.vol_ratio_1h.toFixed(1)}×`}
              </div>
            )}
            {drivers.length > 0 && (
              <div className="mt-2 space-y-1">
                {drivers.map((d) => (
                  <div key={d.metric} className="flex items-center justify-between font-mono text-[11.5px] text-muted-foreground">
                    <span>{d.label}</span>
                    <span className={d.change >= 0 ? 'text-palette-500' : 'text-haze-400'}>
                      {d.change >= 0 ? '+' : ''}
                      {(d.change * 100).toFixed(2)}%
                    </span>
                  </div>
                ))}
              </div>
            )}
          </div>
        );
      })}
    </div>
  );
}
