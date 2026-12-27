import { useState } from 'react';
import { ExpandToggleButton } from '@/components/charts/expand-toggle-button';
import type { StockBaselinesResponse, StockBaselineRow } from '@/types/api';

const DEFAULT_ROWS_SHOWN = 8;
const BUCKET_ORDER = ['A', 'B', 'C'] as const;

const RED = 'hsl(4 65% 57%)';       // breach -- same literal heatmapGlow() uses
const EMBER = 'hsl(32 96% 57%)';    // --ember-500
const GREEN = 'hsl(137 65% 55%)';   // --palette-500
const TEXT = 'hsl(228 38% 95%)';    // --parchment-100
const RULE = 'hsl(225 15% 58%)';    // --haze-400

const STATUS_CHIP: Record<StockBaselineRow['status'], { label: string; className: string }> = {
  ok: { label: 'OK', className: 'bg-white/5 text-muted-foreground' },
  warn: { label: 'Warn', className: 'bg-ember-500/15 text-ember-500' },
  breach: { label: 'Breach', className: 'bg-ember-500/25 text-ember-300' },
};

const BUCKET_META: Record<StockBaselineRow['bucket'], { name: string; note: string }> = {
  A: { name: 'Invariant', note: 'frozen game constant, a breach is an incident' },
  B: { name: 'Statistical', note: 'mean ± 3σ, re-estimated weekly from clean days' },
  C: { name: 'Trend', note: 'rolling reference, the value is the signal, never alarms' },
};

/** Compact enough for a hover title across a range that runs from an
 * autocorrelation (~0.3) to a total market cap (~1e11). */
function fmt(n: number | null): string {
  if (n === null || !Number.isFinite(n)) return 'N/A';
  const abs = Math.abs(n);
  if (abs >= 1e6) return n.toExponential(2);
  if (abs >= 100) return n.toFixed(1);
  if (abs >= 1) return n.toFixed(3);
  return n.toFixed(5);
}

function markColor(status: StockBaselineRow['status']): string {
  return status === 'breach' ? RED : status === 'warn' ? EMBER : TEXT;
}

/** Deviation strip: the observation's distance from baseline in half-bands,
 * against the in-band box and (for alarming buckets) the warn zone. */
function DeviationStrip({ row }: { row: StockBaselineRow }) {
  const u = 20; // user-units per half-band
  const cx = 50;
  const alarms = row.bucket !== 'C';
  const ratio = row.ratio;
  const clamped = ratio === null ? 0 : Math.max(-2.4, Math.min(2.4, ratio));
  const x = cx + clamped * u;
  const color = markColor(row.status);
  const title = `observed ${fmt(row.observed)} · baseline ${fmt(row.baseline)} · band ${
    row.lower === null || row.upper === null ? 'not baselined' : `${fmt(row.lower)} – ${fmt(row.upper)}`
  }${ratio === null ? '' : ` · ${ratio > 0 ? '+' : ''}${ratio.toFixed(2)}× half-bands`}`;

  return (
    <svg
      className="h-[22px] w-full overflow-visible"
      preserveAspectRatio="none"
      role="img"
      viewBox="0 0 100 22"
    >
      <title>{title}</title>
      {alarms && (
        <rect fill="hsl(32 96% 57% / .07)" height={22} width={3 * u} x={cx - 1.5 * u} y={0} />
      )}
      <rect fill="hsl(225 15% 58% / .16)" height={22} width={2 * u} x={cx - u} y={0} />
      <line stroke="hsl(225 15% 58% / .35)" strokeWidth={0.6} x1={cx - u} x2={cx - u} y1={0} y2={22} />
      <line stroke="hsl(225 15% 58% / .35)" strokeWidth={0.6} x1={cx + u} x2={cx + u} y1={0} y2={22} />
      <line
        stroke="hsl(225 15% 58% / .55)"
        strokeDasharray="2 2"
        strokeWidth={0.6}
        x1={cx}
        x2={cx}
        y1={2}
        y2={20}
      />
      {ratio !== null && (
        Math.abs(ratio) <= 2.4 ? (
          <circle cx={x} cy={11} fill={color} r={4} />
        ) : (
          <polygon
            fill={color}
            points={ratio > 0 ? `${x},11 ${x - 5},6 ${x - 5},16` : `${x},11 ${x + 5},6 ${x + 5},16`}
          />
        )
      )}
    </svg>
  );
}

/** Trailing-30 observations against the current band, drawn flat (the band's
 * own history isn't stored). */
function Sparkline({ row }: { row: StockBaselineRow }) {
  const h = row.history;
  if (h.length < 2) return null;

  const banded = row.lower !== null && row.upper !== null;
  const lo = Math.min(...h, banded ? row.lower! : Infinity);
  const hi = Math.max(...h, banded ? row.upper! : -Infinity);
  const span = hi - lo || 1;
  const y = (v: number) => 30 - ((v - lo) / span) * 30;
  const x = (i: number) => (i / (h.length - 1)) * 132;
  const points = h.map((v, i) => `${x(i)},${y(v)}`).join(' ');
  const endColor = row.status === 'breach' ? RED : row.status === 'warn' ? EMBER : GREEN;

  return (
    <svg
      className="h-[30px] w-full overflow-visible"
      preserveAspectRatio="none"
      role="img"
      viewBox="0 0 132 30"
    >
      <title>{`${h.length} checks · latest ${fmt(h[h.length - 1])}`}</title>
      {banded && (
        <rect
          fill="hsl(225 15% 58% / .12)"
          height={Math.abs(y(row.lower!) - y(row.upper!))}
          width={132}
          x={0}
          y={y(row.upper!)}
        />
      )}
      <polyline fill="none" points={points} stroke="hsl(228 38% 95% / .55)" strokeWidth={1.3} />
      <circle cx={x(h.length - 1)} cy={y(h[h.length - 1])} fill={endColor} r={2.4} />
    </svg>
  );
}

function MetricRow({ row }: { row: StockBaselineRow }) {
  return (
    <div className="grid grid-cols-1 items-center gap-2 border-b border-white/10 py-2.5 last:border-b-0 sm:grid-cols-[200px_1fr_132px_96px] sm:gap-[18px]">
      <div className="font-mono text-[12.5px]">
        {row.metric}
        {row.scope !== 'market' && <span className="text-muted-foreground"> · {row.scope}</span>}
      </div>
      {row.ratio === null ? (
        <div className="font-mono text-[11px] text-muted-foreground">not baselined</div>
      ) : (
        <DeviationStrip row={row} />
      )}
      <div className="hidden sm:block">
        <Sparkline row={row} />
      </div>
      <div className="flex items-center gap-2 sm:justify-end">
        {row.ratio !== null && (
          <span className="font-mono text-[11px] tabular-nums text-muted-foreground">
            {row.ratio > 0 ? '+' : ''}
            {row.ratio.toFixed(2)}×
          </span>
        )}
        <span
          className={`rounded-[5px] px-2 py-0.5 font-mono text-[10px] uppercase tracking-wider ${STATUS_CHIP[row.status].className}`}
        >
          {STATUS_CHIP[row.status].label}
        </span>
      </div>
    </div>
  );
}

function Bucket({ bucket, rows }: { bucket: StockBaselineRow['bucket']; rows: StockBaselineRow[] }) {
  const [expanded, setExpanded] = useState(false);
  const meta = BUCKET_META[bucket];
  const shown = expanded ? rows : rows.slice(0, DEFAULT_ROWS_SHOWN);

  return (
    <section className="mt-6 first:mt-0">
      <div className="mb-1.5 flex items-center gap-2">
        <span className="rounded border border-white/15 px-1.5 py-0.5 font-mono text-[10.5px] text-muted-foreground">
          {bucket}
        </span>
        <span className="font-display text-[13px]">{meta.name}</span>
        <span className="ml-auto hidden text-[11px] text-muted-foreground sm:block">{meta.note}</span>
      </div>
      {shown.map((r) => (
        <MetricRow key={`${r.metric}:${r.scope}`} row={r} />
      ))}
      {rows.length > DEFAULT_ROWS_SHOWN && (
        <ExpandToggleButton
          collapseLabel={`Show top ${DEFAULT_ROWS_SHOWN}`}
          expandLabel={`Show all ${rows.length}`}
          expanded={expanded}
          onToggle={() => setExpanded((v) => !v)}
        />
      )}
    </section>
  );
}

/** Statistical process control over the stock economy, as a visual board:
 * each tracked metric's latest daily observation plotted as a deviation from
 * the baseline that was live when it was checked, grouped by bucket. Rows
 * arrive worst-first from db.stock_baselines_status() and keep that order.
 * See the internal design notes. */
export function Baselines({ data }: { data: StockBaselinesResponse }) {
  if (!data.rows.length) {
    return (
      <div className="py-5 text-center text-[13px] text-muted-foreground">
        no checks recorded yet, the daily job seeds the first ones
      </div>
    );
  }

  const total = data.rows.length;
  const ok = total - data.breach_count - data.warn_count;

  return (
    <div>
      <div className="flex h-2 w-full overflow-hidden rounded-full bg-white/5">
        <div style={{ flexGrow: data.breach_count, background: RED }} />
        <div style={{ flexGrow: data.warn_count, background: EMBER }} />
        <div style={{ flexGrow: ok, background: 'hsl(225 15% 58% / .35)' }} />
      </div>
      <div className="mb-5 mt-2 flex items-center gap-4 font-mono text-[10.5px] uppercase tracking-wider text-muted-foreground">
        <span style={{ color: data.breach_count ? RED : undefined }}>● {data.breach_count} breach</span>
        <span style={{ color: data.warn_count ? EMBER : undefined }}>● {data.warn_count} warn</span>
        <span>● {ok} ok</span>
        {data.as_of && <span className="ml-auto normal-case tracking-normal">{data.as_of.slice(0, 10)}</span>}
      </div>

      {BUCKET_ORDER.map((b) => {
        const rows = data.rows.filter((r) => r.bucket === b);
        return rows.length ? <Bucket bucket={b} key={b} rows={rows} /> : null;
      })}

      <div className="mt-6 flex flex-wrap items-center gap-x-4 gap-y-1 border-t border-white/10 pt-3 font-mono text-[10.5px] text-muted-foreground">
        <span style={{ color: RULE }}>■ in-band (±1)</span>
        <span style={{ color: EMBER }}>■ warn zone (±1.5)</span>
        <span>● latest observation</span>
        <span className="ml-auto">strip = deviation in half-bands · spark = trailing 30 checks vs current band</span>
      </div>
    </div>
  );
}
