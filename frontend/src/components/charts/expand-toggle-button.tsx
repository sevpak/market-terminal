import { ChevronDown } from 'lucide-react';

/** Shared "show top N / show all" toggle for the Structure tab's
 * per-ticker tables (issue #314) -- same --mode-accent pill (ember on Stocks) as
 * CorrelationMatrix's own "Show full matrix" button, so all four
 * Structure cards default to a short, most-notable-first slice instead
 * of dumping all 21 tickers. */
export function ExpandToggleButton({ expanded, onToggle, expandLabel, collapseLabel }: { expanded: boolean; onToggle: () => void; expandLabel: string; collapseLabel: string }) {
  return (
    <button
      aria-expanded={expanded}
      className="mx-auto mt-3 flex w-fit items-center gap-1.5 rounded-[10px] border border-[hsl(var(--mode-accent)/0.3)] bg-[hsl(var(--mode-accent)/0.1)] px-4 py-2 font-mono text-[10.5px] uppercase tracking-wider text-[hsl(var(--mode-accent))] transition-colors hover:bg-[hsl(var(--mode-accent)/0.15)]"
      onClick={onToggle}
      type="button"
    >
      {expanded ? collapseLabel : expandLabel}
      <ChevronDown aria-hidden className={`h-3 w-3 transition-transform ${expanded ? 'rotate-180' : ''}`} />
    </button>
  );
}
