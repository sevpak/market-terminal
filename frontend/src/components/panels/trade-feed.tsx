import { AnimatePresence, motion, useReducedMotion } from 'motion/react';
import { EntityLink } from '@/components/panels/entity-link';
import { fmt, timeAgo } from '@/lib/format';
import type { CreationEvent, DexTrade, ElixTrade } from '@/types/api';

export const ENTER_TRANSITION = { duration: 0.45, ease: [0.16, 1, 0.3, 1] as const };
// Column 1 is a flat fixed width (truncated -- not content-sized minmax)
// so column 2's track boundaries are byte-for-byte identical on every
// row, independent of trader-name length -- see "Fix feed's center
// column shifting based on trader name length". A content-sized column 1
// (the old `minmax(0,148px)`) still let each row's own grid size that
// column to its own content up to the cap, since every row is its own
// independent grid container (a separate `motion.div` each) rather than
// rows of one shared grid -- so short names still nudged column 2 a little
// per row. Flat widths remove that per-row jitter entirely.
//
// Mobile gets narrower fixed widths for columns 1/3 than desktop (see
// issue #109: on a ~375px viewport, desktop's 148px name / 60px time
// columns left almost nothing for column 2, so "buy 199.99K TICKER" was
// truncating before the ticker ever appeared) -- both breakpoints still
// need their own MIDDLE_COLUMN_SHIFT (below) since the (col1 - col3) / 2
// asymmetry differs between them.
//
// Column 3 (time-ago) is 56px on mobile, not a tighter 44px -- 44px was
// too narrow for "57m ago"/"12h ago" at this column's font size, so the
// text wrapped onto a second line and doubled the row's height (issue
// #197). 56px comfortably fits every timeAgo() format ("Ns/Nm/Nh/Nd ago")
// without wrapping.
export const ROW_CLASS =
  'grid grid-cols-[96px_1fr_56px] items-center gap-1.5 border-b border-white/10 py-2.5 text-[11.5px] last:border-b-0 sm:grid-cols-[148px_1fr_60px] sm:gap-2 sm:text-[12.5px]';
// Column 2's *text* is centered within its fixed track (on each row's
// middle span, below), then shifted left to land on the row's true
// center rather than column 2's own box-center: box-center sits at
// rowCenter + (col1 - col3) / 2 (the gap between columns cancels out of
// that math regardless of its value). Mobile: (96 - 56) / 2 = 20px.
// Desktop: (148 - 60) / 2 = 44px. If either fixed width above changes,
// these need recomputing to match.
export const MIDDLE_COLUMN_SHIFT = '-translate-x-[20px] sm:-translate-x-[44px]';

export type FeedItem =
  | ({ kind: 'dex' } & DexTrade & { attribution?: 'named' | 'buyback_mechanic' })
  | ({ kind: 'elix' } & ElixTrade)
  | { kind: 'creation'; at: string; ticker: string };

// `CreationEvent.created_at` (the API/DB field name) is mapped to
// `FeedItem`'s `at` here -- every other feed source already uses `at` as
// its timestamp field name, and FeedItem/mergeFeed/feedItemKey below all
// sort and key off that one common field name.
export function mergeFeed(dex: DexTrade[], elix: ElixTrade[], creations: CreationEvent[] = [], limit = 60): FeedItem[] {
  const merged: FeedItem[] = [
    ...dex.map((t): FeedItem => ({ kind: 'dex', ...t })),
    ...elix.map((t): FeedItem => ({ kind: 'elix', ...t })),
    ...creations.map((c): FeedItem => ({ kind: 'creation', at: c.created_at, ticker: c.ticker })),
  ];
  return merged.sort((a, b) => new Date(b.at).getTime() - new Date(a.at).getTime()).slice(0, limit);
}

/** One feed row's inner content (who / side+amount / time-ago) with no
 * wrapping element -- shared between the dashboard's live-scrolling
 * TradeFeed and the full-history /feed page, which wrap it in different
 * containers (an animated motion.div for a live view, a plain div for a
 * static paged/filtered one). */
export function FeedRowContent({ item }: { item: FeedItem }) {
  if (item.kind === 'creation') {
    return (
      <>
        <span className="min-w-0 truncate italic font-semibold text-primary">new token</span>
        <span className={`truncate text-center font-mono text-primary ${MIDDLE_COLUMN_SHIFT}`}>
          created <EntityLink to={`/obsidian/token/${encodeURIComponent(item.ticker)}`}>{item.ticker}</EntityLink>
        </span>
        <span className="whitespace-nowrap text-right font-mono text-muted-foreground">{timeAgo(item.at)}</span>
      </>
    );
  }
  const sideClass = item.side === 'buy' ? 'text-primary' : 'text-haze-400';
  const who =
    item.kind === 'dex' && item.anonymous ? (
      <span className="italic text-muted-foreground">anonymous</span>
    ) : item.trader ? (
      <EntityLink to={`/obsidian/player/${encodeURIComponent(item.trader)}`}>{item.trader}</EntityLink>
    ) : (
      'unknown'
    );
  return (
    <>
      {/* Name truncates alone (its own nested `truncate` span) rather than
          sharing one truncate span with the badge -- text-overflow:ellipsis
          doesn't reliably clip a nested element, which let a long name +
          badge combination visually overflow into column 2 on narrow
          viewports (issue #109). `shrink-0` on the badge keeps it always
          fully visible; the flex row as a whole still can't exceed the
          grid column's width since the name span is the only flexible,
          shrinkable child. */}
      <span className="flex min-w-0 items-center text-foreground">
        <span className="min-w-0 truncate">{who}</span>
        {item.kind === 'dex' && (item.attribution === 'buyback_mechanic' || item.buyback) ? (
          <span className="ml-1.5 shrink-0 rounded-sm border border-primary/30 bg-primary/10 px-1.5 py-px text-[9.5px] uppercase tracking-wide text-primary">
            🔥 Buyback
          </span>
        ) : null}
        {item.kind === 'elix' ? (
          <span className="ml-1.5 shrink-0 rounded-sm border border-white/10 px-1.5 py-px text-[9.5px] uppercase tracking-wide text-muted-foreground">
            elix
          </span>
        ) : null}
      </span>
      {item.kind === 'dex' ? (
        <span className={`truncate text-center font-mono ${sideClass} ${MIDDLE_COLUMN_SHIFT}`}>
          {item.side} {fmt(item.token_amount)}{' '}
          <EntityLink to={`/obsidian/token/${encodeURIComponent(item.ticker)}`}>{item.ticker}</EntityLink>
        </span>
      ) : (
        <span className={`truncate text-center font-mono ${sideClass} ${MIDDLE_COLUMN_SHIFT}`}>
          {item.side} {fmt(item.elix)} elix
        </span>
      )}
      <span className="whitespace-nowrap text-right font-mono text-muted-foreground">{timeAgo(item.at)}</span>
    </>
  );
}

/** Feed item key shared with the /feed page, so both use identical
 * AnimatePresence identity for the same underlying row. */
export function feedItemKey(item: FeedItem): string {
  if (item.kind === 'dex') return `dex-${item.at}-${item.trader ?? 'x'}-${item.ticker}-${item.token_amount}`;
  if (item.kind === 'elix') return `elix-${item.at}-${item.trader ?? 'x'}-${item.elix}`;
  return `creation-${item.at}-${item.ticker}`;
}

export function TradeFeed({ items, emptyLabel = 'no trades yet' }: { items: FeedItem[]; emptyLabel?: string }) {
  const reduced = useReducedMotion();
  if (!items.length) {
    return <div className="py-5 text-center text-[13px] text-muted-foreground">{emptyLabel}</div>;
  }
  return (
    <div className="max-h-[420px] overflow-y-auto">
      <AnimatePresence initial={false}>
        {items.map((t) => (
          <motion.div
            animate={reduced ? undefined : { opacity: 1, y: 0, backgroundColor: 'hsl(137 65% 55% / 0)' }}
            className={ROW_CLASS}
            exit={reduced ? undefined : { opacity: 0 }}
            initial={reduced ? undefined : { opacity: 0, y: -10, backgroundColor: 'hsl(137 65% 55% / 0.16)' }}
            key={feedItemKey(t)}
            layout={!reduced}
            transition={ENTER_TRANSITION}
          >
            <FeedRowContent item={t} />
          </motion.div>
        ))}
      </AnimatePresence>
    </div>
  );
}
