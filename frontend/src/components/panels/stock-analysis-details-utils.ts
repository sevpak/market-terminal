import type { StockAnalysisMetadata } from '@/types/api';

export function formatStockAnalysisMetadata(metadata: StockAnalysisMetadata): string {
  const parts = [
    metadata.interval + ' bars · n=' + metadata.sample_count +
      ' · coverage ' + metadata.coverage_pct.toFixed(1) + '% · ' +
      metadata.readiness + ' · confidence ' + metadata.confidence_label,
  ];
  if (metadata.as_of) {
    parts.push(
      'as of ' + metadata.as_of + ' · window ' + metadata.window_start + '–' +
      metadata.window_end + ' · span ' + (metadata.elapsed_span_seconds ?? 'N/A') + 's',
    );
  }
  if (metadata.warnings.length > 0) parts.push(metadata.warnings.join(' · '));
  return parts.join(' · ');
}
