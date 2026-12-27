import { useState, type ReactNode } from 'react';
import { ChevronDown } from 'lucide-react';

/** Wraps a feed page's secondary filters (everything past the always-visible
 * search box) behind a mobile-only "Filters" toggle -- on stock-feed.tsx and
 * feed.tsx, that grid of date-range/min-max/trader-class/page-size controls
 * stacked into 3-4 full-width rows on a narrow viewport before a single
 * trade row was visible (issue: mobile filter row "taking up a lot of
 * room"). `sm:contents` makes this wrapper itself disappear from layout at
 * `sm` and up, so its children rejoin the parent's own `sm:flex` row exactly
 * as if this component weren't there -- the toggle only exists below that
 * breakpoint. */
export function MobileFilterDisclosure({ activeCount, children }: { activeCount: number; children: ReactNode }) {
  const [expanded, setExpanded] = useState(false);

  return (
    <>
      <button
        aria-expanded={expanded}
        className="col-span-2 flex w-full items-center justify-between rounded-lg border border-white/10 bg-secondary px-3 py-1.5 font-mono text-xs text-foreground sm:hidden"
        onClick={() => setExpanded((value) => !value)}
        type="button"
      >
        <span className="flex items-center gap-2">
          Filters
          {activeCount > 0 && (
            <span className="rounded-[5px] bg-ember-500/15 px-1.5 py-0.5 text-[10px] font-semibold text-ember-500">{activeCount}</span>
          )}
        </span>
        <ChevronDown aria-hidden className={`h-3.5 w-3.5 transition-transform ${expanded ? 'rotate-180' : ''}`} />
      </button>
      <div className={`col-span-2 ${expanded ? 'grid grid-cols-2 gap-2' : 'hidden'} sm:contents`}>{children}</div>
    </>
  );
}
