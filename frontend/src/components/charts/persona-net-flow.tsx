import { useMemo, useState } from 'react';
import { HEATMAP_LINE_ABOVE, HEATMAP_LINE_BELOW } from '@/lib/theme';
import type { StockPersonaNetFlow } from '@/types/api';

const ALL = '__all__';

/** Net signed order flow by AI persona -- % of outstanding shares bought
 * (+) or sold (−) over the trailing window, from db.stock_persona_net_flow().
 * Makes the structural picture legible: ashfordPartners is a persistent
 * net seller balancing the buy-tilted stabilisers (see the 2026-09-08
 * pattern report). Symbol picker swaps the aggregate for one ticker's
 * own persona flow -- a "downward pressure" read per stock. */
export function PersonaNetFlow({ data }: { data: StockPersonaNetFlow }) {
  const [sym, setSym] = useState(ALL);
  const symbols = useMemo(() => Object.keys(data.by_symbol).sort(), [data.by_symbol]);

  const rows = useMemo(() => {
    const src = sym === ALL
      ? data.by_persona.map((p) => ({ trader_type: p.trader_type, net_flow_pct: p.net_flow_pct }))
      : (data.by_symbol[sym] ?? []);
    return [...src].sort((a, b) => a.net_flow_pct - b.net_flow_pct);
  }, [sym, data]);

  if (!rows.length) {
    return <div className="py-5 text-center text-[13px] text-muted-foreground">no persona flow in this window</div>;
  }

  const W = 640;
  const rh = 24;
  const m = { l: 116, r: 56, t: 8, b: 22 };
  const H = m.t + m.b + rows.length * rh;
  const max = Math.max(0.01, ...rows.map((r) => Math.abs(r.net_flow_pct)));
  const zero = m.l + (W - m.l - m.r) / 2;
  const half = (W - m.l - m.r) / 2;
  const x = (v: number) => zero + (v / max) * half;

  return (
    <div>
      <label className="mb-3 flex items-center gap-2 font-mono text-[11px] text-muted-foreground">
        Ticker
        <select
          className="rounded border border-white/10 bg-white/5 px-2 py-1 text-[12px] text-foreground outline-none"
          onChange={(e) => setSym(e.target.value)}
          value={sym}
        >
          <option value={ALL}>All (aggregate)</option>
          {symbols.map((s) => <option key={s} value={s}>{s}</option>)}
        </select>
      </label>

      <div className="overflow-x-auto">
        <svg viewBox={`0 0 ${W} ${H}`} width="100%" height={H} preserveAspectRatio="xMidYMid meet" role="img" aria-label="Net persona flow, percent of float">
          <line x1={zero} y1={m.t} x2={zero} y2={H - m.b} stroke="currentColor" strokeOpacity={0.2} />
          <text x={zero - half} y={H - 8} fontSize={9} fill="currentColor" fillOpacity={0.5} fontFamily="monospace">{`−${max.toFixed(1)}%`}</text>
          <text x={zero + half} y={H - 8} fontSize={9} textAnchor="end" fill="currentColor" fillOpacity={0.5} fontFamily="monospace">{`+${max.toFixed(1)}%`}</text>
          <text x={zero} y={m.t - 1} fontSize={8.5} textAnchor="middle" fill="currentColor" fillOpacity={0.45} fontFamily="monospace">SELL ◂ ▸ BUY</text>
          {rows.map((r, i) => {
            const y = m.t + i * rh;
            const neg = r.net_flow_pct < 0;
            const bx = neg ? x(r.net_flow_pct) : zero;
            const bw = Math.max(1, Math.abs(x(r.net_flow_pct) - zero));
            const color = neg ? HEATMAP_LINE_BELOW : HEATMAP_LINE_ABOVE;
            return (
              <g key={r.trader_type}>
                <text x={m.l - 8} y={y + rh / 2} fontSize={10.5} textAnchor="end" dominantBaseline="middle" fill="currentColor" fillOpacity={0.75} fontFamily="monospace">{r.trader_type}</text>
                <rect x={bx} y={y + 4} width={bw} height={rh - 8} rx={2} fill={color} fillOpacity={0.85} />
                <text x={neg ? bx - 5 : bx + bw + 5} y={y + rh / 2} fontSize={10} textAnchor={neg ? 'end' : 'start'} dominantBaseline="middle" fill="currentColor" fillOpacity={0.7} fontFamily="monospace">
                  {`${r.net_flow_pct >= 0 ? '+' : ''}${r.net_flow_pct.toFixed(2)}`}
                </text>
              </g>
            );
          })}
        </svg>
      </div>

      <p className="mt-2 text-[11.5px] italic text-muted-foreground">
        net shares bought minus sold, as % of outstanding shares, over the trailing {data.window_hours}h. Direction from the `side` column.
      </p>
    </div>
  );
}
