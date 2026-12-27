import type { StockDataQuality } from '@/types/api';

function staleLabel(seconds: number | null): string {
  if (seconds === null) return 'unknown';
  if (seconds < 60) return `${seconds}s`;
  return `${Math.floor(seconds / 60)}m`;
}

/** Quality disclosure for stock feed-derived panels, shown on demand. */
export function StockDataQualityNote({ quality }: { quality: StockDataQuality }) {
  return (
    <div className="space-y-1 font-mono text-[10px] uppercase tracking-wider text-muted-foreground">
      <div>
        feed quality · {quality.readiness} · confidence {quality.confidence_label} · coverage {quality.coverage_pct.toFixed(1)}% · sweeps {quality.observed_sweeps}/{quality.expected_sweeps} · stale {staleLabel(quality.stale_age_seconds)}
      </div>
      <div className="mt-1">
        as of {quality.as_of ?? 'N/A'} · gaps {quality.gap_warning ? 'detected' : 'none'} · truncation {quality.truncation_warning ? 'possible' : 'none'} · duplicates {quality.duplicate_count}
        {quality.warnings.length > 0 && <span className="text-haze-400"> · {quality.warnings.join(' · ')}</span>}
      </div>
    </div>
  );
}
