import type { CoverageDay, CoverageResponse } from '@/types/api';

function cellColor(completeness: number | null): string {
  if (completeness == null) return 'hsl(220 10% 30%)';
  // Single green hue, lightness ramped on completeness (30% sparse -> 60%
  // full). Deliberately green-only: red/green already means price direction
  // everywhere else in this terminal, so a red end here would be a false cue.
  const clamped = Math.max(0, Math.min(1, completeness));
  return `hsl(137 55% ${(30 + clamped * 30).toFixed(1)}%)`;
}

function Row({ label, days }: { label: string; days: CoverageDay[] }) {
  return (
    <div className="flex items-center gap-2">
      <span className="w-14 shrink-0 text-[10.5px] uppercase tracking-wider text-muted-foreground">{label}</span>
      <div className="flex flex-1 gap-[2px] overflow-x-auto">
        {[...days].reverse().map((d) => (
          <div
            key={d.day}
            className="h-5 min-w-[8px] flex-1 rounded-[2px]"
            style={{ backgroundColor: cellColor(d.completeness) }}
            title={`${d.day}\n${d.runs} sweeps (${d.ok} ok)\n${d.gaps} id-gaps, ${d.truncated} truncated\ncompleteness ${d.completeness == null ? 'n/a' : `${(d.completeness * 100).toFixed(0)}%`}`}
          >
            {(d.gaps > 0 || d.truncated > 0) && (
              <div className="mx-auto mt-[1px] h-[3px] w-[3px] rounded-full bg-haze-400" />
            )}
          </div>
        ))}
      </div>
    </div>
  );
}

export function CoverageStrip({ data }: { data: CoverageResponse }) {
  if (!data.trades.length && !data.prices.length) {
    return <div className="py-5 text-center text-[13px] text-muted-foreground">no poll history yet</div>;
  }
  return (
    <div className="space-y-2">
      <Row label="Trades" days={data.trades} />
      <Row label="Prices" days={data.prices} />
      <p className="mt-2 text-[11px] text-muted-foreground">
        Each cell is one day (oldest left). Brighter green = the poller ran closer to
        its expected cadence that day; darker = fewer sweeps landed. A small dot marks a
        day with id-gaps or a truncated sweep. Darker days mean the analyses below
        under-count that day.
      </p>
    </div>
  );
}
