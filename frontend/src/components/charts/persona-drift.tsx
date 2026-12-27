import type { PersonaDriftDay, PersonaDriftSummaryRow } from '@/types/api';

const METRIC_LABELS: Record<string, string> = {
  buy_share: 'Buy-share',
  mean_impact_bps: 'Impact (bps)',
  iat_cv: 'Cadence CV',
  symbols: 'Symbols',
};

const FLAG_CLASS: Record<string, string> = {
  ok: 'text-palette-500',
  watch: 'text-ember-500',
  drift: 'text-haze-400',
  insufficient: 'text-muted-foreground',
};

export function PersonaDriftSummary({ personas }: { personas: PersonaDriftSummaryRow[] }) {
  const order = { drift: 0, watch: 1, ok: 2, insufficient: 3 } as const;
  const sorted = [...personas].sort((a, b) => order[a.flag] - order[b.flag]);
  return (
    <div className="overflow-x-auto">
      <table className="w-full border-collapse text-[13px]">
        <thead>
          <tr>
            {['Persona', 'Fade?', 'Status', ...Object.values(METRIC_LABELS)].map((h) => (
              <th key={h} className="border-b border-white/10 pb-2 pr-2 text-left text-[10.5px] font-medium uppercase tracking-wider text-muted-foreground">
                {h}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {sorted.map((p) => (
            <tr key={p.trader_type}>
              <td className="border-b border-white/10 py-2.5 pr-2 font-mono text-[12.5px] text-foreground last:border-b-0">{p.trader_name}</td>
              <td className="border-b border-white/10 py-2.5 pr-2 text-[12px] text-muted-foreground">
                {p.fade == null ? '-' : p.fade ? 'fade' : 'follow'}
              </td>
              <td className={`border-b border-white/10 py-2.5 pr-2 font-mono text-[12px] font-semibold ${FLAG_CLASS[p.flag]}`}>{p.flag}</td>
              {(['buy_share', 'mean_impact_bps', 'iat_cv', 'symbols'] as const).map((m) => {
                const mm = p.metrics[m];
                return (
                  <td key={m} className="border-b border-white/10 py-2.5 pr-2 font-mono text-[12px]">
                    <span className={mm.out_of_band ? 'text-haze-400' : 'text-muted-foreground'}>
                      {mm.latest == null ? '-' : m === 'buy_share' ? mm.latest.toFixed(2) : m === 'mean_impact_bps' ? mm.latest.toFixed(1) : m === 'iat_cv' ? mm.latest.toFixed(1) : String(Math.round(mm.latest))}
                      {mm.z != null && mm.out_of_band && <span className="ml-1 opacity-70">(z {mm.z.toFixed(1)})</span>}
                    </span>
                  </td>
                );
              })}
            </tr>
          ))}
        </tbody>
      </table>
      <p className="mt-3 text-[11px] text-muted-foreground">
        Each metric's latest complete day vs. that persona's own trailing mean ±2σ (~2–3 weeks of
        history). "drift" = 2+ metrics outside the band; "watch" = one. Descriptive band check, not a
        statistical verdict. Fade personas are the ones whose direction a live shadow book copies.
      </p>
    </div>
  );
}

function Sparkline({
  values,
  label,
  format,
  band,
}: {
  values: (number | null)[];
  label: string;
  format: (n: number) => string;
  band?: { mean: number; std: number } | null;
}) {
  const pts = values.map((v, i) => [i, v] as const).filter((p): p is readonly [number, number] => p[1] != null);
  if (pts.length < 2) return <div className="text-[11px] text-muted-foreground">{label}: not enough data</div>;
  const xs = pts.map((p) => p[0]);
  const ys = pts.map((p) => p[1]);
  const minX = Math.min(...xs), maxX = Math.max(...xs);
  // The ±2σ band is only meaningful if it's inside the drawn y-range, so
  // fold its edges into the domain when present.
  const lo = band ? band.mean - 2 * band.std : Infinity;
  const hi = band ? band.mean + 2 * band.std : -Infinity;
  const minY = Math.min(...ys, band ? lo : Infinity);
  const maxY = Math.max(...ys, band ? hi : -Infinity);
  const W = 260, H = 34;
  const sx = (x: number) => ((x - minX) / (maxX - minX || 1)) * (W - 4) + 2;
  const sy = (y: number) => H - 2 - ((y - minY) / (maxY - minY || 1)) * (H - 4);
  const d = pts.map((p, i) => `${i ? 'L' : 'M'}${sx(p[0]).toFixed(1)},${sy(p[1]).toFixed(1)}`).join(' ');
  const outOfBand = band && band.std > 0
    ? pts.filter((p) => Math.abs((p[1] - band.mean) / band.std) > 2)
    : [];
  return (
    <div className="flex items-center gap-3">
      <span className="w-24 shrink-0 text-[10.5px] uppercase tracking-wider text-muted-foreground">{label}</span>
      <svg width={W} height={H} className="overflow-visible">
        {band && band.std > 0 && (
          <rect
            x={2}
            width={W - 4}
            y={sy(hi)}
            height={Math.max(0, sy(lo) - sy(hi))}
            className="fill-ember-500/10"
          />
        )}
        <path d={d} fill="none" stroke="currentColor" strokeWidth={1.25} className="text-ember-500" />
        {outOfBand.map((p) => (
          <circle key={p[0]} cx={sx(p[0])} cy={sy(p[1])} r={2} className="fill-haze-400" />
        ))}
      </svg>
      <span className="font-mono text-[11px] text-muted-foreground">{format(ys[ys.length - 1])}</span>
    </div>
  );
}

const DRIFT_METRICS = [
  { key: 'buy_share', label: 'Buy-share', format: (n: number) => n.toFixed(2) },
  { key: 'mean_impact_bps', label: 'Impact bps', format: (n: number) => n.toFixed(1) },
  { key: 'iat_cv', label: 'Cadence CV', format: (n: number) => n.toFixed(1) },
  { key: 'symbols', label: 'Symbols', format: (n: number) => String(Math.round(n)) },
] as const;

export function PersonaDriftHistory({ rows, summary }: { rows: PersonaDriftDay[]; summary?: PersonaDriftSummaryRow | null }) {
  if (rows.length < 2) {
    return <div className="py-5 text-center text-[13px] text-muted-foreground">not enough daily history yet</div>;
  }
  const sorted = [...rows].sort((a, b) => a.day.localeCompare(b.day));
  return (
    <div className="space-y-2.5">
      {DRIFT_METRICS.map(({ key, label, format }) => {
        const mm = summary?.metrics[key];
        const band = mm && mm.trail_mean != null && mm.trail_std != null
          ? { mean: mm.trail_mean, std: mm.trail_std }
          : null;
        return (
          <Sparkline
            key={key}
            label={label}
            values={sorted.map((r) => r[key])}
            format={format}
            band={band}
          />
        );
      })}
      <p className="mt-2 text-[11px] text-muted-foreground">
        One point per day ({sorted[0].day} → {sorted[sorted.length - 1].day}), known-incomplete
        collection days omitted.{summary ? ' Shaded band is the trailing mean ±2σ; dots mark days outside it.' : ''}
      </p>
    </div>
  );
}
