import { describe, expect, it } from 'vitest';
import { formatStockAnalysisMetadata } from './stock-analysis-details-utils';

describe('formatStockAnalysisMetadata', () => {
  it('keeps the complete analysis disclosure in one compact detail string', () => {
    expect(formatStockAnalysisMetadata({
      interval: '1d',
      sample_count: 40,
      expected_intervals: 93,
      coverage_pct: 43,
      as_of: '2026-08-15T18:36:33Z',
      window_start: '2026-07-07T20:39:16Z',
      window_end: '2026-08-15T18:36:33Z',
      elapsed_span_seconds: 3362236,
      readiness: 'ready',
      confidence_label: 'observational',
      warnings: ['missing calendar days'],
    })).toBe(
      '1d bars · n=40 · coverage 43.0% · ready · confidence observational · as of 2026-08-15T18:36:33Z · window 2026-07-07T20:39:16Z–2026-08-15T18:36:33Z · span 3362236s · missing calendar days',
    );
  });
});
