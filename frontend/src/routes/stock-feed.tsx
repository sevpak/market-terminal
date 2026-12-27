import { useCallback, useEffect, useRef, useState } from 'react';
import { useSearchParams } from 'react-router-dom';
import { useQuery } from '@tanstack/react-query';
import { AnimatePresence, motion, useReducedMotion } from 'motion/react';
import { api, LIVE_REFETCH_MS } from '@/lib/api';
import { useDocumentTitle } from '@/lib/use-document-title';
import { useAuth } from '@/lib/use-auth';
import { ENTER_TRANSITION, ROW_CLASS } from '@/components/panels/trade-feed';
import { StockTradeRowContent, stockTradeItemKey } from '@/components/panels/stock-trade-feed';
import { PageIntro } from '@/components/panels/page-intro';
import { Panel } from '@/components/panels/panel';
import { Reveal } from '@/components/reveal';
import { FeedRangeFilter } from '@/components/panels/date-range-filter';
import { MobileFilterDisclosure } from '@/components/panels/mobile-filter-disclosure';

const PAGE_SIZES = [50, 100, 200, 500];

const TRADER_CLASSES = [
  { value: '', label: 'All traders' },
  { value: 'player', label: 'Players' },
  { value: 'ai', label: 'AI' },
] as const;

/** Full stock-trade history page, mirroring feed.tsx's structure and
 * filter/pagination/live-tail UX exactly, adapted for stock trades' row
 * shape. Stocks-access-gated client-side the same way stock-overview.tsx
 * already is -- the API route is protected server-side
 * server-side, this is UI-scoping only. Symbol, date range, and a
 * players-vs-AI class filter (issue #227, via db.PLAYER_TRADER_TYPES --
 * an exact signal, not a heuristic) -- still no raw per-archetype
 * trader_type filter/badge (see design doc's "Out of scope" section). */
export function StockFeed() {
  useDocumentTitle('Stock Feed');
  const { hasStockAccess, isLoading: authLoading } = useAuth();
  const [searchParams, setSearchParams] = useSearchParams();
  const reduced = useReducedMotion();

  const symbol = searchParams.get('symbol') || '';
  const since = searchParams.get('since') || '';
  const until = searchParams.get('until') || '';
  const totalMin = searchParams.get('totalMin') || '';
  const totalMax = searchParams.get('totalMax') || '';
  const traderClassParam = searchParams.get('traderClass') || '';
  const traderClass = TRADER_CLASSES.some((t) => t.value === traderClassParam) ? traderClassParam : '';
  const page = Math.max(1, parseInt(searchParams.get('page') || '1', 10) || 1);
  const limitParam = parseInt(searchParams.get('limit') || '50', 10);
  const limit = PAGE_SIZES.includes(limitParam) ? limitParam : 50;

  const [localSymbol, setLocalSymbol] = useState(symbol);
  useEffect(() => setLocalSymbol(symbol), [symbol]);
  const [localTotalMin, setLocalTotalMin] = useState(totalMin);
  useEffect(() => setLocalTotalMin(totalMin), [totalMin]);
  const [localTotalMax, setLocalTotalMax] = useState(totalMax);
  useEffect(() => setLocalTotalMax(totalMax), [totalMax]);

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

  const filterTimer = useRef<ReturnType<typeof setTimeout> | undefined>(undefined);
  useEffect(() => () => clearTimeout(filterTimer.current), []);
  function onSymbolChange(value: string) {
    setLocalSymbol(value);
    clearTimeout(filterTimer.current);
    filterTimer.current = setTimeout(() => {
      updateParams({ symbol: value || null, page: 1 });
    }, 300);
  }

  // Same debounce as the symbol box, one shared timer key each so a min/max
  // edit in quick succession doesn't clobber the other's pending update.
  const totalMinTimer = useRef<ReturnType<typeof setTimeout> | undefined>(undefined);
  const totalMaxTimer = useRef<ReturnType<typeof setTimeout> | undefined>(undefined);
  useEffect(() => () => {
    clearTimeout(totalMinTimer.current);
    clearTimeout(totalMaxTimer.current);
  }, []);
  function onTotalMinChange(value: string) {
    setLocalTotalMin(value);
    clearTimeout(totalMinTimer.current);
    totalMinTimer.current = setTimeout(() => {
      updateParams({ totalMin: value || null, page: 1 });
    }, 300);
  }
  function onTotalMaxChange(value: string) {
    setLocalTotalMax(value);
    clearTimeout(totalMaxTimer.current);
    totalMaxTimer.current = setTimeout(() => {
      updateParams({ totalMax: value || null, page: 1 });
    }, 300);
  }

  const isDefaultView = !symbol && !since && !until && !totalMin && !totalMax && !traderClass && page === 1;

  const dataParams = new URLSearchParams({ page: String(page), limit: String(limit) });
  if (symbol) dataParams.set('symbol', symbol);
  if (since) dataParams.set('since', since);
  if (until) dataParams.set('until', until);
  if (totalMin) dataParams.set('totalMin', totalMin);
  if (totalMax) dataParams.set('totalMax', totalMax);
  if (traderClass) dataParams.set('traderClass', traderClass);

  const { data, isLoading, isError } = useQuery({
    queryKey: ['stock-feed-page', dataParams.toString()],
    queryFn: () => api.adminStocksTrades(dataParams),
    enabled: hasStockAccess,
    refetchInterval: isDefaultView ? LIVE_REFETCH_MS : false,
  });

  const items = data?.rows ?? [];
  const total = data?.total ?? 0;
  const start = total === 0 ? 0 : (page - 1) * limit + 1;
  const end = Math.min(page * limit, total);
  const lastPage = Math.max(1, Math.ceil(total / limit));

  if (authLoading) return null;

  return (
    <div>
      <PageIntro eyebrow="Stock Terminal" title="Every stock trade" />
      <Reveal>
        <Panel fullWidth>
          <div className="mb-4 grid grid-cols-2 gap-2 sm:flex sm:flex-wrap sm:items-center sm:gap-3">
            <input
              aria-label="Filter by symbol or trader"
              className="col-span-2 w-full rounded-lg border border-white/10 bg-secondary px-2 py-1.5 font-mono text-xs text-foreground placeholder:text-muted-foreground sm:col-auto sm:w-auto"
              onChange={(e) => onSymbolChange(e.target.value)}
              placeholder="symbol or trader (e.g. VNTR)"
              value={localSymbol}
            />
            <MobileFilterDisclosure activeCount={[since || until, totalMin || totalMax, traderClass].filter(Boolean).length}>
              <FeedRangeFilter
                onChange={(newSince, newUntil) => updateParams({ since: newSince, until: newUntil, page: 1 })}
                since={since}
                until={until}
              />
              {/* Total-value range -- issue #258 (filters on price * quantity, not
                  per-share price; originally per-share only, from issue #246). Two
                  plain debounced number inputs, same commit-on-typing-pause UX as the
                  symbol box, rather than the FeedRangeFilter's multi-step popover --
                  there's no calendar-style selection to make here. */}
              <div className="flex w-full items-center gap-1.5 sm:w-auto">
                <input
                  aria-label="Minimum total"
                  className="w-full min-w-0 rounded-lg border border-white/10 bg-secondary px-2 py-1.5 font-mono text-xs text-foreground placeholder:text-muted-foreground sm:w-20"
                  inputMode="decimal"
                  onChange={(e) => onTotalMinChange(e.target.value)}
                  placeholder="min $"
                  type="number"
                  value={localTotalMin}
                />
                <span className="text-muted-foreground">–</span>
                <input
                  aria-label="Maximum total"
                  className="w-full min-w-0 rounded-lg border border-white/10 bg-secondary px-2 py-1.5 font-mono text-xs text-foreground placeholder:text-muted-foreground sm:w-20"
                  inputMode="decimal"
                  onChange={(e) => onTotalMaxChange(e.target.value)}
                  placeholder="max $"
                  type="number"
                  value={localTotalMax}
                />
              </div>
              {/* Commits immediately on change -- a single discrete choice,
                  not a multi-step selection like the calendar above, so it
                  follows the same pattern as the page-size select rather
                  than needing its own Apply step. */}
              <select
                aria-label="Filter by trader class"
                className="w-full rounded-lg border border-white/10 bg-secondary px-2 py-1.5 font-mono text-xs text-foreground sm:w-auto"
                onChange={(e) => updateParams({ traderClass: e.target.value || null, page: 1 })}
                value={traderClass}
              >
                {TRADER_CLASSES.map((t) => (
                  <option key={t.value} value={t.value}>
                    {t.label}
                  </option>
                ))}
              </select>
              <select
                aria-label="Rows per page"
                className="w-full rounded-lg border border-white/10 bg-secondary px-2 py-1.5 font-mono text-xs text-foreground sm:w-auto"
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
              {items.length ? `showing ${start}-${end} of ${total}` : ''}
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
              {items.map((trade) => (
                <motion.div
                  // Ember, not green -- matches stock-trade-feed.tsx's own
                  // live-panel flash color (issue #227).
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
          ) : (
            <Reveal key={dataParams.toString()}>
              {items.map((trade) => (
                <div className={ROW_CLASS} key={stockTradeItemKey(trade)}>
                  <StockTradeRowContent trade={trade} />
                </div>
              ))}
            </Reveal>
          )}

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
        </Panel>
      </Reveal>
    </div>
  );
}
