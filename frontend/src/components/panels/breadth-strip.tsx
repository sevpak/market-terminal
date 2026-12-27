import type { MarketBreadth } from '@/types/api';
import { pctLabel } from '@/lib/format';

/** Advance/decline breadth over the token universe, shown as a thin strip
 * under the dashboard hero. Data comes from the market-heatmap query's
 * `breadth` field -- no separate fetch. */
export function BreadthStrip({ breadth }: { breadth: MarketBreadth }) {
  const cells: { k: string; v: string }[] = [
    { k: 'Advancing', v: String(breadth.advancers_1d) },
    { k: 'Declining', v: String(breadth.decliners_1d) },
    { k: 'Unchanged', v: String(breadth.unchanged_1d) },
    { k: 'Median 24h', v: breadth.median_move_1d == null ? '–' : pctLabel(breadth.median_move_1d) },
  ];
  return (
    <div className="strip strip--center" aria-label="Market breadth, 24 hours">
      {cells.map((c) => (
        <div key={c.k}>
          <div className="k">{c.k}</div>
          <div className="v">{c.v}</div>
        </div>
      ))}
    </div>
  );
}
