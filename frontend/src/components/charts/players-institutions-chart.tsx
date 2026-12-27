import { useMemo, useState } from 'react';
import { bucketFlow, bucketHoursFor, signedCash, type FlowPoint } from './players-institutions-utils';

const PLAYER_COLOR = 'hsl(var(--mode-accent))';
const INST_COLOR = 'hsl(var(--haze-400))';
const BAND = 84;

function bucketLabel(d: Date, hours: number): string {
  return hours >= 24
    ? d.toLocaleDateString(undefined, { month: 'short', day: 'numeric' })
    : d.toLocaleString(undefined, { month: 'short', day: 'numeric', hour: 'numeric' });
}

function Band({
  buckets, label, color, pick, hover, setHover,
}: {
  buckets: FlowPoint[];
  label: string;
  color: string;
  pick: (b: FlowPoint) => number | null;
  hover: number | null;
  setHover: (i: number) => void;
}) {
  const max = Math.max(1e-9, ...buckets.map((b) => Math.abs(pick(b) ?? 0)));
  const half = BAND / 2;
  return (
    <div className="flex items-stretch gap-3">
      <div className="flex w-20 shrink-0 flex-col justify-between font-mono text-[9.5px] text-muted-foreground">
        <span>{signedCash(max)}</span>
        <span className="text-[11px] text-foreground">{label}</span>
        <span>{signedCash(-max)}</span>
      </div>
      {/* x unit = one bucket; stretched to the panel width (bars only, no
          text inside the SVG, so the non-uniform scale never distorts type). */}
      <svg className="block min-w-0 flex-1" height={BAND} preserveAspectRatio="none" viewBox={`0 0 ${buckets.length} ${BAND}`}>
        <line stroke="currentColor" strokeOpacity={0.2} vectorEffect="non-scaling-stroke" x1={0} x2={buckets.length} y1={half} y2={half} />
        {buckets.map((b, i) => {
          const v = pick(b);
          const h = v ? Math.max(0.5, (Math.abs(v) / max) * (half - 2)) : 0;
          return (
            <g key={i} onMouseEnter={() => setHover(i)}>
              <rect fill="transparent" height={BAND} width={1} x={i} y={0} />
              {h > 0 && (
                <rect
                  height={h}
                  style={{ fill: color, fillOpacity: hover === i ? 1 : 0.8 }}
                  width={0.72}
                  x={i + 0.14}
                  y={(v as number) > 0 ? half - h : half}
                />
              )}
            </g>
          );
        })}
      </svg>
    </div>
  );
}

/** Game-reported net cash flow per hour, players vs institutions (AI).
 *
 * Design: two stacked diverging bands sharing one time axis, each with its
 * own symmetric y scale -- institutional flow is routinely ~100x player flow,
 * so a shared scale would flatten the player bars to nothing, and a toggle
 * would hide the comparison. Each band labels its own ±max so the scale
 * difference stays explicit. Long windows are summed into 4h (≤30d) or daily
 * buckets so ~720 hourly bars stay legible. `points` must be ascending. */
export function PlayersInstitutionsChart({ points }: { points: FlowPoint[] }) {
  const hours = bucketHoursFor(points.length);
  const buckets = useMemo(() => bucketFlow(points, hours), [points, hours]);
  const [hover, setHover] = useState<number | null>(null);

  if (!buckets.length) {
    return <div className="py-5 text-center text-[13px] text-muted-foreground">no hourly bars yet</div>;
  }
  // hover can outlive a refetch/bucket-size change that shrinks the list
  const shown = buckets[hover ?? -1] ?? buckets[buckets.length - 1];

  return (
    <div>
      <div className="mb-3 flex flex-wrap items-baseline gap-x-5 gap-y-1 font-mono text-[11.5px] text-muted-foreground">
        <span className="text-foreground">{bucketLabel(shown.date, hours)}{hours > 1 ? ` · ${hours}h bucket` : ''}</span>
        <span>
          <span className="mr-1.5 inline-block h-2 w-2 rounded-full" style={{ background: PLAYER_COLOR }} />
          Players <span className="text-foreground">{signedCash(shown.player)}</span>
        </span>
        <span>
          <span className="mr-1.5 inline-block h-2 w-2 rounded-full" style={{ background: INST_COLOR }} />
          Institutions <span className="text-foreground">{signedCash(shown.institutional)}</span>
        </span>
      </div>
      <div className="space-y-4" onMouseLeave={() => setHover(null)} role="img" aria-label="Players vs institutions net flow">
        <Band buckets={buckets} color={PLAYER_COLOR} hover={hover} label="Players" pick={(b) => b.player} setHover={setHover} />
        <Band buckets={buckets} color={INST_COLOR} hover={hover} label="Institutions" pick={(b) => b.institutional} setHover={setHover} />
      </div>
      <div className="mt-1.5 flex justify-between pl-[92px] font-mono text-[9.5px] text-muted-foreground">
        <span>{bucketLabel(buckets[0].date, hours)}</span>
        <span>{bucketLabel(buckets[buckets.length - 1].date, hours)}</span>
      </div>
    </div>
  );
}
