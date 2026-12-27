import { EntityLink } from '@/components/panels/entity-link';
import type { EarningsUpcoming as EarningsUpcomingRow } from '@/types/api';

/** Upcoming-earnings widget for the Stock Terminal dashboard -- one row
 * per symbol with a known nextReport, soonest first (already sorted by
 * the /api/admin/stocks/earnings/upcoming route). Mirrors the plain-table
 * styling of stock-overview.tsx's TopStocksTable (non-sortable, small
 * fixed row set) rather than the full sortable StockTable. */
export function EarningsUpcoming({ rows }: { rows: EarningsUpcomingRow[] }) {
  if (!rows.length) {
    return <div className="py-5 text-center text-[13px] text-muted-foreground">no upcoming earnings known yet</div>;
  }

  return (
    <div className="max-h-[420px] overflow-y-auto">
      <table className="w-full border-collapse text-[13px]">
        <thead>
          <tr>
            <th className="border-b border-white/10 pb-2 pr-2 text-left text-[10.5px] font-medium uppercase tracking-wider text-muted-foreground">Symbol</th>
            <th className="border-b border-white/10 pb-2 pr-2 text-left text-[10.5px] font-medium uppercase tracking-wider text-muted-foreground">Period</th>
            <th className="border-b border-white/10 pb-2 text-left text-[10.5px] font-medium uppercase tracking-wider text-muted-foreground">Report Date</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((row) => (
            <tr key={row.symbol}>
              <td className="border-b border-white/10 py-2.5 pr-2 last:border-b-0">
                <EntityLink accent="ember" to={`/stocks/${encodeURIComponent(row.symbol)}`}>{row.symbol}</EntityLink>
              </td>
              <td className="border-b border-white/10 py-2.5 pr-2 font-mono text-[12.5px] text-muted-foreground">{row.period_label ?? 'N/A'}</td>
              <td className="border-b border-white/10 py-2.5 font-mono text-[12.5px]">
                {row.report_date ? new Date(row.report_date).toLocaleDateString() : 'N/A'}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
