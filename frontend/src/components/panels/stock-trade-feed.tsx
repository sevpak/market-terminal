import { AnimatePresence, motion, useReducedMotion } from 'motion/react';
import { EntityLink } from '@/components/panels/entity-link';
import { ENTER_TRANSITION, MIDDLE_COLUMN_SHIFT, ROW_CLASS } from '@/components/panels/trade-feed';
import { fmt, localTimeLabel, timeAgo } from '@/lib/format';
import type { StockTrade } from '@/types/api';

/** One stock-trade row's inner content (trader name / side+qty+symbol+price
 * plus a smaller $ value + % impact line / time-ago), no wrapping element --
 * shared between the live-scrolling StockTradeFeed (Stock Terminal overview
 * panel) and the full-history /stocks/feed page, which wrap it in different
 * containers (an animated motion.div for a live view, a plain div for a
 * static paged/filtered one) -- same split as trade-feed.tsx's
 * FeedRowContent. trader_name links to a player page for real-player rows
 * (trader_type in PLAYER_TRADER_TYPES) or to an AI trader detail page for
 * genuine AI personas; `liquidation` rows (issue #250 -- not a real AI
 * persona) stay plain text. trader_type itself is still not shown as its own
 * badge/column (see design doc's "Out of scope" section) -- only used to
 * decide the name's link vs. plain-text treatment. */
const PLAYER_TRADER_TYPES = new Set(['player', 'short_open', 'short_close']);
const AI_PERSONA_EXCLUDED_TYPES = new Set(['liquidation']);

export function StockTradeRowContent({ trade }: { trade: StockTrade }) {
  // Buy reads ember (this mode's own accent) instead of the site-wide
  // green -- issue #227, scoped to this component only (the crypto
  // feed's FeedRowContent keeps its green buy color).
  const sideClass = trade.side === 'buy' ? 'text-ember-500' : 'text-haze-400';
  const isPlayer = trade.trader_type != null && PLAYER_TRADER_TYPES.has(trade.trader_type);
  const value = trade.price != null && trade.quantity != null ? trade.price * trade.quantity : null;
  return (
    <>
      <span className="min-w-0 truncate text-foreground">
        {trade.trader_name ? (
          isPlayer ? (
            <EntityLink accent="ember" to={`/obsidian/player/${encodeURIComponent(trade.trader_name)}`}>{trade.trader_name}</EntityLink>
          ) : trade.trader_type && !AI_PERSONA_EXCLUDED_TYPES.has(trade.trader_type) ? (
            <EntityLink accent="ember" to={`/stocks/traders/${encodeURIComponent(trade.trader_type)}`}>{trade.trader_name}</EntityLink>
          ) : (
            trade.trader_name
          )
        ) : (
          'unknown'
        )}
      </span>
      <span className={`flex min-w-0 flex-col items-center text-center font-mono ${MIDDLE_COLUMN_SHIFT}`}>
        <span className={`truncate ${sideClass}`}>
          {trade.side ?? '-'} {fmt(trade.quantity)}{' '}
          {trade.symbol ? (
            <EntityLink accent="ember" to={`/stocks/${encodeURIComponent(trade.symbol)}`}>{trade.symbol}</EntityLink>
          ) : (
            'N/A'
          )}{' '}
          @ {fmt(trade.price, 4)}
        </span>
        {/* Smaller, muted second line -- keeps the new info from crowding
            the main trade description or forcing any column wider (issue
            #227's own "don't let it overlap/clutter" constraint). */}
        {value !== null && (
          <span className="truncate text-[10px] font-normal text-muted-foreground">
            ${fmt(value)}
            {trade.price_impact != null && (
              <> · {trade.price_impact >= 0 ? '+' : ''}{(trade.price_impact * 100).toFixed(2)}%</>
            )}
          </span>
        )}
      </span>
      <span className="flex flex-col items-end whitespace-nowrap text-right font-mono text-muted-foreground">
        <span>{timeAgo(trade.at)}</span>
        {/* Stacked absolute timestamp, same smaller-muted-second-line
            convention as the middle column's $ value line above (#245). */}
        {localTimeLabel(trade.at) && <span className="text-[10px] font-normal">{localTimeLabel(trade.at)}</span>}
      </span>
    </>
  );
}

/** Keyed on upstream's own trade id -- stock_trade_feed.id is a stable,
 * globally unique trade id (no rename-collision problem to work around,
 * unlike feedItemKey's composite key in trade-feed.tsx). */
export function stockTradeItemKey(trade: StockTrade): string {
  return `stock-trade-${trade.id}`;
}

/** Live-scrolling stock trade tape -- same max-height/overflow/
 * AnimatePresence pattern as trade-feed.tsx's TradeFeed, for the Stock
 * Terminal overview page's "Live Feed" panel. */
export function StockTradeFeed({ items, emptyLabel = 'no trades yet' }: { items: StockTrade[]; emptyLabel?: string }) {
  const reduced = useReducedMotion();
  if (!items.length) {
    return <div className="py-5 text-center text-[13px] text-muted-foreground">{emptyLabel}</div>;
  }
  return (
    <div className="max-h-[420px] overflow-y-auto">
      <AnimatePresence initial={false}>
        {items.map((trade) => (
          <motion.div
            // Ember, not green -- this feed's own accent (issue #227).
            // Framer Motion can't animate a CSS var() color prop directly
            // (docs/frontend-design-notes.md), hence the literal hsl() copy of --ember-500
            // rather than referencing the token.
            animate={reduced ? undefined : { opacity: 1, y: 0, backgroundColor: 'hsl(32 96% 57% / 0)' }}
            className={ROW_CLASS}
            exit={reduced ? undefined : { opacity: 0 }}
            initial={reduced ? undefined : { opacity: 0, y: -10, backgroundColor: 'hsl(32 96% 57% / 0.16)' }}
            key={stockTradeItemKey(trade)}
            layout={!reduced}
            transition={ENTER_TRANSITION}
          >
            <StockTradeRowContent trade={trade} />
          </motion.div>
        ))}
      </AnimatePresence>
    </div>
  );
}
