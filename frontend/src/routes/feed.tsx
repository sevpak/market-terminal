import { useCallback, useEffect, useRef, useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { useSearchParams } from 'react-router-dom';
import { AnimatePresence, motion, useReducedMotion } from 'motion/react';
import { api, LIVE_REFETCH_MS } from '@/lib/api';
import { useDocumentTitle } from '@/lib/use-document-title';
import type { FeedApiRow } from '@/types/api';
import {
  ENTER_TRANSITION, FeedRowContent, ROW_CLASS, feedItemKey, type FeedItem,
} from '@/components/panels/trade-feed';
import { PageIntro } from '@/components/panels/page-intro';
import { Panel } from '@/components/panels/panel';
import { ProLock } from '@/components/panels/pro-lock';
import { Reveal } from '@/components/reveal';
import { FeedRangeFilter } from '@/components/panels/date-range-filter';
import { MobileFilterDisclosure } from '@/components/panels/mobile-filter-disclosure';

const PAGE_SIZES = [50, 100, 200, 500];

function toFeedItem(row: FeedApiRow): FeedItem {
  if (row.kind === 'creation') return { kind: 'creation', at: row.at, ticker: row.ticker };
  // Backend guarantees `side` is non-null for dex/elix rows -- only
  // 'creation' rows (handled above) ever carry a null side.
  return row.kind === 'dex'
    ? {
        kind: 'dex', at: row.at, trader: row.trader, anonymous: row.anonymous, buyback: row.buyback,
        side: row.side as 'buy' | 'sell', ticker: row.ticker, token_amount: row.token_amount,
        elix_amount: row.elix_amount, price: row.price,
      }
    : { kind: 'elix', at: row.at, trader: row.trader, side: row.side as 'buy' | 'sell', elix: row.elix, cash: row.cash };
}

export function Feed() {
  useDocumentTitle('Feed');
  const [searchParams, setSearchParams] = useSearchParams();
  const reduced = useReducedMotion();

  const ticker = searchParams.get('ticker') || '';
  const trader = searchParams.get('trader') || '';
  const since = searchParams.get('since') || '';
  const until = searchParams.get('until') || '';
  const page = Math.max(1, parseInt(searchParams.get('page') || '1', 10) || 1);
  const limitParam = parseInt(searchParams.get('limit') || '50', 10);
  const limit = PAGE_SIZES.includes(limitParam) ? limitParam : 50;

  const [localFilters, setLocalFilters] = useState({ ticker, trader });
  useEffect(() => setLocalFilters({ ticker, trader }), [ticker, trader]);

  const updateParams = useCallback(
    (patch: Record<string, string | number | null>) => {
      const next = new URLSearchParams(searchParams);
      for (const [k, v] of Object.entries(patch)) {
        if (v === null || v === '') next.delete(k);
        else next.set(k, String(v));
      }
      setSearchParams(next, { replace: false });
    },
    [searchParams, setSearchParams],
  );

  const filterTimers = useRef<Record<string, ReturnType<typeof setTimeout>>>({});
  useEffect(() => {
    return () => {
      Object.values(filterTimers.current).forEach(clearTimeout);
    };
  }, []);
  function onFilterChange(key: 'ticker' | 'trader', value: string) {
    setLocalFilters((f) => ({ ...f, [key]: value }));
    clearTimeout(filterTimers.current[key]);
    filterTimers.current[key] = setTimeout(() => {
      updateParams({ [key]: value || null, page: 1 });
    }, 300);
  }

  // A since/until range is a look at a slice of history, same as a
  // ticker/trader filter -- it shouldn't live-tail (LIVE_REFETCH_MS below)
  // or use the enter/exit row animation built for a growing live list.
  const isDefaultView = !ticker && !trader && !since && !until && page === 1;

  const dataParams = new URLSearchParams({ page: String(page), limit: String(limit) });
  if (ticker) dataParams.set('ticker', ticker);
  if (trader) dataParams.set('trader', trader);
  if (since) dataParams.set('since', since);
  if (until) dataParams.set('until', until);

  const { data, isLoading, isError } = useQuery({
    queryKey: ['feed-page', dataParams.toString()],
    queryFn: () => api.feedPage(dataParams),
    refetchInterval: isDefaultView ? LIVE_REFETCH_MS : false,
  });

  const items = (data?.rows ?? []).map(toFeedItem);
  const locked = data?.locked ?? false;
  const total = data?.total ?? 0;
  const start = total === 0 ? 0 : (page - 1) * limit + 1;
  const end = locked ? items.length : Math.min(page * limit, total);
  const lastPage = Math.max(1, Math.ceil(total / limit));

  return (
    <div>
      <PageIntro eyebrow="Full history" title="Every dex trade and elix transfer" />
      <Reveal>
        <Panel fullWidth>
          {/* Grid on mobile (two tidy rows: ticker/player, then
              timeframe/page-size) instead of `flex-wrap`, which let each
              control wrap onto its own line in an unpredictable order and
              ate more vertical space than the controls actually needed
              (issue #197). `w-full` on the two text inputs and the select
              is needed alongside the grid -- native form controls don't
              stretch to fill a grid track on their own the way a plain
              `div` does. Reverts to the original single-row flex layout
              at `sm` and up, where there's room for everything inline. */}
          <div className="mb-4 grid grid-cols-2 gap-2 sm:flex sm:flex-wrap sm:items-center sm:gap-3">
            <input
              aria-label="Filter by ticker"
              className="w-full rounded-lg border border-white/10 bg-secondary px-2 py-1.5 font-mono text-base sm:text-xs text-foreground placeholder:text-muted-foreground sm:w-auto"
              onChange={(e) => onFilterChange('ticker', e.target.value)}
              placeholder="ticker (e.g. ORBIT or ELIX)"
              value={localFilters.ticker}
            />
            <input
              aria-label="Filter by player"
              className="w-full rounded-lg border border-white/10 bg-secondary px-2 py-1.5 font-mono text-base sm:text-xs text-foreground placeholder:text-muted-foreground sm:w-auto"
              onChange={(e) => onFilterChange('trader', e.target.value)}
              placeholder="player"
              value={localFilters.trader}
            />
            <MobileFilterDisclosure activeCount={since || until ? 1 : 0}>
              <FeedRangeFilter
                onChange={(newSince, newUntil) => updateParams({ since: newSince, until: newUntil, page: 1 })}
                since={since}
                until={until}
              />
              <select
                aria-label="Rows per page"
                className="w-full rounded-lg border border-white/10 bg-secondary px-2 py-1.5 font-mono text-base sm:text-xs text-foreground sm:w-auto"
                onChange={(e) => updateParams({ limit: e.target.value, page: 1 })}
                value={limit}
              >
                {PAGE_SIZES.map((n) => (
                  <option key={n} value={n}>
                    {n} / page
                  </option>
                ))}
              </select>
            </MobileFilterDisclosure>
            <span
              aria-live="polite"
              className="col-span-2 font-mono text-[10.5px] uppercase tracking-wider text-muted-foreground sm:col-auto"
            >
              {!items.length ? '' : locked ? `free preview · ${end} of ${total}` : `showing ${start}-${end} of ${total}`}
            </span>
          </div>

          {isLoading ? (
            <div className="py-5 text-center italic text-muted-foreground">loading…</div>
          ) : isError ? (
            <div className="py-5 text-center text-muted-foreground">couldn't load the feed</div>
          ) : !items.length ? (
            <div className="py-5 text-center text-muted-foreground">no trades yet</div>
          ) : isDefaultView ? (
            <AnimatePresence initial={false}>
              {items.map((item) => (
                <motion.div
                  animate={reduced ? undefined : { opacity: 1, y: 0, backgroundColor: 'hsl(137 65% 55% / 0)' }}
                  className={ROW_CLASS}
                  exit={reduced ? undefined : { opacity: 0 }}
                  initial={reduced ? undefined : { opacity: 0, y: -10, backgroundColor: 'hsl(137 65% 55% / 0.16)' }}
                  key={feedItemKey(item)}
                  layout={!reduced}
                  transition={ENTER_TRANSITION}
                >
                  <FeedRowContent item={item} />
                </motion.div>
              ))}
            </AnimatePresence>
          ) : (
            <Reveal key={dataParams.toString()}>
              {items.map((item) => (
                <div className={ROW_CLASS} key={feedItemKey(item)}>
                  <FeedRowContent item={item} />
                </div>
              ))}
            </Reveal>
          )}

          {locked && items.length > 0 && (
            <ProLock label="Pro required for full history">
              {Array.from({ length: 6 }).map((_, i) => (
                <div className={ROW_CLASS} key={i}>
                  <div className="h-4 w-full rounded bg-white/5" />
                </div>
              ))}
            </ProLock>
          )}

          {!locked && (
          <div className="mt-4 flex items-center justify-center gap-4">
            <button
              className="rounded-lg border border-white/10 bg-secondary px-3 py-1.5 font-mono text-xs text-foreground disabled:cursor-default disabled:opacity-40"
              disabled={page <= 1}
              onClick={() => updateParams({ page: page - 1 })}
              type="button"
            >
              ← Prev
            </button>
            <span className="font-mono text-xs text-muted-foreground">
              page {page} of {lastPage}
            </span>
            <button
              className="rounded-lg border border-white/10 bg-secondary px-3 py-1.5 font-mono text-xs text-foreground disabled:cursor-default disabled:opacity-40"
              disabled={page >= lastPage}
              onClick={() => updateParams({ page: page + 1 })}
              type="button"
            >
              Next →
            </button>
          </div>
          )}
        </Panel>
      </Reveal>
    </div>
  );
}
