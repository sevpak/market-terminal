import NumberFlow from '@number-flow/react';
import { useEffect, useState, type CSSProperties } from 'react';
import { fmt } from '@/lib/format';

function useNumberFlowReady(): boolean {
  const [ready, setReady] = useState(
    () => typeof customElements !== 'undefined' && Boolean(customElements.get('number-flow-react')),
  );
  useEffect(() => {
    if (ready) return;
    let cancelled = false;
    customElements.whenDefined('number-flow-react').then(() => {
      if (!cancelled) setReady(true);
    });
    return () => {
      cancelled = true;
    };
  }, [ready]);
  return ready;
}

/**
 * Digit-roll number readout for the app's own price/stat displays (hero,
 * stat ledger) -- the same NumberFlow primitive the vendored Bklit charts
 * already use for ring/pie center labels, wired up at the page level.
 *
 * Mirrors `fmt()`'s abbreviation rule exactly (>= 1000 -> compact K/M/B,
 * fixed 2 decimals) so the animated and static renders never disagree.
 * Values under the 0.001 exponential-notation threshold fall back to the
 * plain static `fmt()` string, since Intl has no equivalent of
 * `toExponential()` to animate toward.
 */
export function AnimatedValue({
  value,
  decimals = 2,
  className,
  style,
}: {
  value: number | null | undefined;
  decimals?: number;
  className?: string;
  /** Applied directly to whichever element renders (fallback span or the
   * NumberFlow custom element) -- NOT just inherited from an ancestor.
   * NumberFlow renders into its own shadow root, so an ancestor's
   * `background-clip: text` gradient can't clip through it; the gradient
   * has to be set on this element's own box instead. */
  style?: CSSProperties;
}) {
  const ready = useNumberFlowReady();

  if (value === null || value === undefined || Number.isNaN(value)) {
    return <span className={className} style={style}>N/A</span>;
  }

  const abs = Math.abs(value);
  if (abs < 0.001 && abs > 0) {
    return <span className={className} style={style}>{fmt(value, decimals)}</span>;
  }
  if (!ready) {
    return <span className={className} style={style}>{fmt(value, decimals)}</span>;
  }

  const format = abs >= 1000
    ? { notation: 'compact' as const, minimumFractionDigits: 2, maximumFractionDigits: 2 }
    : { minimumFractionDigits: decimals, maximumFractionDigits: decimals };

  return <NumberFlow className={className} format={format} style={style} value={value} willChange />;
}
