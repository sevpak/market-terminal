import { heatmapGlow } from '@/lib/theme';
import type { StockEarningsStudy } from '@/types/api';

const HORIZONS: { key: 'r_1h' | 'r_24h' | 'r_72h'; label: string }[] = [
  { key: 'r_1h', label: '+1h' },
  { key: 'r_24h', label: '+24h' },
  { key: 'r_72h', label: '+72h' },
];

function pct(n: number | null | undefined, digits = 1): string {
  return n === null || n === undefined ? 'N/A' : `${n >= 0 ? '+' : ''}${(n * 100).toFixed(digits)}%`;
}
function coef(n: number | null): string {
  return n === null ? 'N/A' : `${n >= 0 ? '+' : ''}${n.toFixed(2)}`;
}

/** Aggregate earnings event study -- surprise vs. forward return, the
 * negative/positive asymmetry, and a scatter. From
 * db.stock_earnings_reaction_study(). n is tiny (one ~21-day rotation so
 * far) -- treat as indicative. */
export function EarningsReaction({ data }: { data: StockEarningsStudy }) {
  if (!data.n) {
    return <div className="py-5 text-center text-[13px] text-muted-foreground">no released reports with a price reaction yet</div>;
  }

  const scatterPts = data.points.filter((p) => p.r_1h !== null) as (StockEarningsStudy['points'][number] & { r_1h: number })[];
  const W = 360;
  const H = 210;
  const m = { l: 40, r: 12, t: 10, b: 30 };
  const xs = scatterPts.map((p) => p.surprise);
  const ys = scatterPts.map((p) => p.r_1h);
  const xMax = Math.max(0.05, ...xs.map(Math.abs));
  const yMax = Math.max(0.02, ...ys.map(Math.abs));
  const X = (v: number) => m.l + ((v + xMax) / (2 * xMax)) * (W - m.l - m.r);
  const Y = (v: number) => m.t + (1 - (v + yMax) / (2 * yMax)) * (H - m.t - m.b);

  return (
    <div className="space-y-4">
      <div className="font-mono text-[12.5px]">
        <span className="text-muted-foreground">corr(surprise, return): </span>
        {HORIZONS.map((h, i) => (
          <span key={h.key}>
            {i > 0 && <span className="text-muted-foreground"> · </span>}
            {h.label}{' '}
            <span style={{ color: heatmapGlow((data.correlations[h.key] ?? 0) * 100).color }}>{coef(data.correlations[h.key])}</span>
          </span>
        ))}
      </div>

      <div className="overflow-x-auto">
        <table className="w-full border-collapse text-[13px]">
          <thead>
            <tr>
              <th className="border-b border-white/10 pb-1.5 pr-2 text-left text-[10.5px] font-medium uppercase tracking-wider text-muted-foreground">Horizon</th>
              <th className="border-b border-white/10 pb-1.5 pr-2 text-right text-[10.5px] font-medium uppercase tracking-wider text-muted-foreground">Neg surprise (n={data.by_sign.negative.n})</th>
              <th className="border-b border-white/10 pb-1.5 text-right text-[10.5px] font-medium uppercase tracking-wider text-muted-foreground">Pos surprise (n={data.by_sign.positive.n})</th>
            </tr>
          </thead>
          <tbody>
            {HORIZONS.map((h) => (
              <tr key={h.key}>
                <td className="border-b border-white/10 py-1.5 pr-2 font-mono text-[12px] text-muted-foreground">{h.label}</td>
                <td className="border-b border-white/10 py-1.5 pr-2 text-right font-mono text-[12.5px] tabular-nums" style={{ color: heatmapGlow((data.by_sign.negative[h.key] ?? 0) * 100).color }}>
                  {pct(data.by_sign.negative[h.key])}
                </td>
                <td className="border-b border-white/10 py-1.5 text-right font-mono text-[12.5px] tabular-nums" style={{ color: heatmapGlow((data.by_sign.positive[h.key] ?? 0) * 100).color }}>
                  {pct(data.by_sign.positive[h.key])}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      <div className="font-mono text-[12px] text-muted-foreground">
        1h volume ratio (post / pre): {data.vol_ratio_1h_mean === null ? 'N/A' : `${data.vol_ratio_1h_mean.toFixed(2)}×`}
      </div>

      {scatterPts.length >= 2 && (
        <div>
          <div className="mb-1 font-mono text-[10px] uppercase tracking-wider text-muted-foreground">earnings surprise (x) vs +1h return (y)</div>
          <div className="overflow-x-auto">
            <svg viewBox={`0 0 ${W} ${H}`} width="100%" height={H} preserveAspectRatio="xMidYMid meet" role="img" aria-label="Earnings surprise vs one-hour return scatter">
              <line x1={X(0)} y1={m.t} x2={X(0)} y2={H - m.b} stroke="currentColor" strokeOpacity={0.15} />
              <line x1={m.l} y1={Y(0)} x2={W - m.r} y2={Y(0)} stroke="currentColor" strokeOpacity={0.15} />
              <text x={m.l} y={H - 8} fontSize={9} fill="currentColor" fillOpacity={0.5} fontFamily="monospace">{`-${(xMax * 100).toFixed(0)}%`}</text>
              <text x={W - m.r} y={H - 8} fontSize={9} textAnchor="end" fill="currentColor" fillOpacity={0.5} fontFamily="monospace">{`+${(xMax * 100).toFixed(0)}%`}</text>
              <text x={4} y={Y(yMax) + 3} fontSize={9} fill="currentColor" fillOpacity={0.5} fontFamily="monospace">{`+${(yMax * 100).toFixed(0)}%`}</text>
              <text x={4} y={Y(-yMax)} fontSize={9} fill="currentColor" fillOpacity={0.5} fontFamily="monospace">{`-${(yMax * 100).toFixed(0)}%`}</text>
              {scatterPts.map((p) => (
                <circle key={`${p.symbol}-${p.report_date}`} cx={X(p.surprise)} cy={Y(p.r_1h)} r={4} fill={heatmapGlow(p.r_1h * 100).color} fillOpacity={0.55} stroke={heatmapGlow(p.r_1h * 100).color}>
                  <title>{`${p.symbol}: surprise ${pct(p.surprise)}, +1h ${pct(p.r_1h)}`}</title>
                </circle>
              ))}
            </svg>
          </div>
        </div>
      )}

      <p className="text-[11.5px] italic text-muted-foreground">
        n = {data.n} released report{data.n === 1 ? '' : 's'} with a computable surprise and price reaction, roughly one rotation cycle. Indicative, not a validated relationship.
      </p>
    </div>
  );
}
