import { useEffect, useMemo, useState } from 'react';
import { Link } from 'react-router-dom';
import { useQuery } from '@tanstack/react-query';
import { api, LIVE_REFETCH_MS } from '@/lib/api';
import { useDocumentTitle } from '@/lib/use-document-title';
import { useAuth } from '@/lib/use-auth';
import { useDefaultTimeframe } from '@/lib/use-settings';
import { fmt, pctLabel } from '@/lib/format';
import { greetingFor } from '@/lib/greeting';
import { stockMarketCapHeroValue } from '@/lib/hero-value';
import { heatmapGlow } from '@/lib/theme';
import { filterByWindow, windowShortLabel } from '@/lib/timeframe';
import { useSortableRows } from '@/lib/use-sortable-rows';
import { BarsMark, NestedFacetMark } from '@/components/marks';
import { Panel } from '@/components/panels/panel';
import { SortableTh } from '@/components/panels/sortable-th';
import { EntityLink } from '@/components/panels/entity-link';
import { EntityChip } from '@/components/panels/entity-chip';
import { EarningsUpcoming } from '@/components/panels/earnings-upcoming';
import { InstrumentHero } from '@/components/panels/instrument-hero';
import { HeroStatsRow } from '@/components/panels/hero-stats-row';
import { StatLedger, type LedgerStat } from '@/components/panels/stat-ledger';
import { ShimmeringText } from '@/components/shimmering-text';
import { LiveDot } from '@/components/live-dot';
import { StockTradeFeed } from '@/components/panels/stock-trade-feed';
import { PriceGlowChart, type PriceGlowWindow } from '@/components/charts/price-glow-chart';
import type { ChartEvent } from '@/charts/event-markers';
import { MarketHeatmap } from '@/components/charts/market-heatmap';
import { EarningsReaction } from '@/components/charts/earnings-reaction';
import { MarketSituation } from '@/components/panels/market-situation';
import { Reveal } from '@/components/reveal';
import type { EarningsReport, StockPrice } from '@/types/api';

function validDate(value: string | null | undefined): Date | null {
  if (!value) return null;
  const date = new Date(value);
  return Number.isFinite(date.getTime()) ? date : null;
}

/** Stocks-access-gated dashboard -- mirrors Dashboard.tsx's own structure
 * (hero, full-history chart, heatmap, supporting panels) rather than the
 * simpler heatmap-plus-table page sub-project #4 originally shipped.
 * Guards client-side on the effective Stocks grant, so a user without page
 * access never sees a flash of content before being redirected. */
export function StockOverview() {
  useDocumentTitle('Stock Terminal');
  const { hasStockAccess, isLoading, isLoggedIn, displayName } = useAuth();
  // Same one-shot-shimmer greeting as Dashboard (issue #230) -- see that
  // component's own comment for why this isn't left looping indefinitely.
  const [greetingSettled, setGreetingSettled] = useState(false);
  useEffect(() => {
    const id = setTimeout(() => setGreetingSettled(true), 1400);
    return () => clearTimeout(id);
  }, []);
  const stocks = useQuery({ queryKey: ['admin-stocks'], queryFn: api.adminStocks, enabled: hasStockAccess, refetchInterval: LIVE_REFETCH_MS });
  const index = useQuery({ queryKey: ['admin-stocks-index'], queryFn: api.adminStocksIndex, enabled: hasStockAccess, refetchInterval: LIVE_REFETCH_MS });
  const heatmap = useQuery({ queryKey: ['admin-stocks-heatmap'], queryFn: api.adminStocksHeatmap, enabled: hasStockAccess, refetchInterval: LIVE_REFETCH_MS });
  // Heavier composite endpoint (heatmap + volatility + short-interest +
  // index) and a slow-moving summary -- refetch on a long interval, not
  // the live cadence the price panels use.
  const situation = useQuery({ queryKey: ['admin-stocks-situation'], queryFn: api.adminStocksSituation, enabled: hasStockAccess, refetchInterval: 120_000 });
  const trades = useQuery({
    queryKey: ['admin-stocks-trades-live'],
    queryFn: () => api.adminStocksTrades(new URLSearchParams({ page: '1', limit: '20' })),
    enabled: hasStockAccess,
    refetchInterval: LIVE_REFETCH_MS,
  });
  const earningsUpcoming = useQuery({
    queryKey: ['admin-stocks-earnings-upcoming'],
    queryFn: api.adminStocksEarningsUpcoming,
    enabled: hasStockAccess,
    refetchInterval: LIVE_REFETCH_MS,
  });
  const earningsStudy = useQuery({
    queryKey: ['admin-stocks-earnings-study'],
    queryFn: api.adminStocksEarningsStudy,
    enabled: hasStockAccess,
  });
  const earningsHistory = useQuery({
    queryKey: ['admin-stocks-earnings-history-all'],
    queryFn: api.adminStocksEarningsHistoryAll,
    enabled: hasStockAccess,
  });
  // Same memoization requirement as every other PriceGlowChart caller in
  // this codebase -- an unmemoized array causes a confirmed-live
  // infinite re-render loop (docs/frontend-design-notes.md).
  const chartData = useMemo(
    () => (index.data ?? []).map((p) => ({ date: new Date(p.fetched_at), value: p.total_market_cap ?? 0 })),
    [index.data],
  );
  // Same shape as stock-detail.tsx's own earnings markers, aggregated
  // across every ticker instead of one symbol -- href routes to that
  // ticker's own detail page (there's no single earnings-history section
  // on this aggregate page to anchor to).
  const chartEvents = useMemo<ChartEvent[]>(() => {
    const result: ChartEvent[] = [];
    for (const row of (earningsHistory.data ?? []) as EarningsReport[]) {
      const timestamp = validDate(row.released_at);
      if (!timestamp) continue;
      const metrics = [
        row.revenue != null && `Revenue ${fmt(row.revenue)}${row.revenue_previous != null ? ` vs ${fmt(row.revenue_previous)} prior` : ''}`,
        row.earnings != null && `Earnings ${fmt(row.earnings)}${row.earnings_previous != null ? ` vs ${fmt(row.earnings_previous)} prior` : ''}`,
        row.eps != null && `EPS ${fmt(row.eps, 4)}${row.eps_previous != null ? ` vs ${fmt(row.eps_previous, 4)} prior` : ''}`,
      ].filter((value): value is string => Boolean(value));
      result.push({
        timestamp,
        kind: 'earnings',
        label: `${row.symbol} ${row.period_label ?? 'Earnings'} release · observed`,
        detail: metrics.join(' · ') || 'Observed earnings release',
        href: `/stocks/${encodeURIComponent(row.symbol)}`,
      });
    }
    return result.sort((left, right) => left.timestamp.getTime() - right.timestamp.getTime());
  }, [earningsHistory.data]);

  const defaultTimeframe = useDefaultTimeframe();
  const [chartWindow, setChartWindow] = useState<PriceGlowWindow>(() => ({
    kind: 'preset',
    timeframe: defaultTimeframe,
    pctChange: null,
  }));
  const momentum = heatmapGlow(chartWindow.pctChange);
  const heroMeta = `${windowShortLabel(chartWindow)} window`;

  const visibleCaps = filterByWindow(chartData, chartWindow).map((p) => p.value);
  const latestStocks = stocks.data ?? [];
  const latestIndex = index.data?.length ? index.data[index.data.length - 1] : null;
  // The hero's displayed "current" total market cap deliberately sums
  // latestStocks' exact-current market_cap rather than reading
  // latestIndex.total_market_cap -- stock_index_history()'s downsampling
  // can drop the true final point once striding engages (same property as
  // the _downsampled SQL helper elsewhere in db.py), so latestIndex can lag
  // a few samples behind. latestStocks comes from the separate, unsampled
  // /api/admin/stocks query, so it's always exactly current. The chart
  // series (chartData) and its timeframe-based delta/HIGH/LOW keep using
  // the index history as before -- those only need the historical shape,
  // not the single freshest point.
  const heroValue = stockMarketCapHeroValue(latestStocks);
  // Index members only, like the hero cap (owner decision 2026-12-09).
  const totalVolume = latestStocks.reduce((sum, s) => sum + (s.in_index ? (s.volume ?? 0) : 0), 0);
  const heroStats = [
    visibleCaps.length > 0 && { label: `${windowShortLabel(chartWindow)} HIGH`, value: fmt(Math.max(...visibleCaps)) },
    visibleCaps.length > 0 && { label: `${windowShortLabel(chartWindow)} LOW`, value: fmt(Math.min(...visibleCaps)) },
    totalVolume > 0 && { label: '24H VOL', value: fmt(totalVolume) },
  ].filter((s): s is { label: string; value: string } => Boolean(s));

  // Index members only, like the hero and the index chart.
  const gainers = latestStocks.filter((s) => s.in_index && (s.change_percent ?? 0) > 0).length;
  const losers = latestStocks.filter((s) => s.in_index && (s.change_percent ?? 0) < 0).length;
  const ledgerStats: LedgerStat[] = latestStocks.length
    ? [
        { key: 'avg_change', label: 'Avg Change', value: latestIndex?.avg_change_percent ?? null, decimals: 2, suffix: '%' },
        { key: 'gainers', label: 'Gainers', value: gainers, decimals: 0 },
        { key: 'losers', label: 'Losers', value: losers, decimals: 0 },
        { key: 'tickers', label: 'Tickers', value: latestStocks.length, decimals: 0 },
      ]
    : [];

  if (isLoading) return null;

  return (
    <div>
      <Reveal>
        {isLoggedIn && displayName && (
          <div className="mt-2 mb-[24px] text-center sm:mt-0 sm:mb-[46px]">
            <ShimmeringText
              className="font-mono text-[11.5px] uppercase tracking-[0.1em] text-dust-500"
              duration={1.2}
              paused={greetingSettled}
              text={greetingFor(displayName)}
            />
          </div>
        )}
        {/* Matches Dashboard's hero layout exactly (framed field + full-bleed
         * watermark, HeroStatsRow stacked below) -- the previous side-by-side
         * mini-hero (price left, stats right) couldn't carry the framed
         * treatment without either the field's own padding breaking the
         * `-mb-10` bottom-alignment hack that row depended on, or the
         * full-viewport watermark running under HeroStatsRow's numbers.
         * Owner's call: consistency with Dashboard over the old layout's
         * compactness. */}
        <InstrumentHero
          decimals={0}
          delta={pctLabel(chartWindow.pctChange)}
          deltaColor={momentum.color}
          digitColor="ember"
          // Folded the old standalone caption ("total market cap across
          // every tracked stock") into the eyebrow row itself, shortened
          // to fit that row's register -- issue #231. Still clarifies
          // what the huge number measures ("$801.37B" alone doesn't say
          // total market cap vs. some other aggregate) without a separate
          // line of its own.
          eyebrow="Stock Market · Total Market Cap"
          lastTickAt={stocks.dataUpdatedAt}
          meta={heroMeta}
          prefix="$"
          value={heroValue}
          watermark="WINSTON"
          watermarkStretch={0.92}
        />
        <HeroStatsRow stats={heroStats} />
      </Reveal>

      <Reveal className="section" delay={0.07}>
        <div className="section-head">
          <div className="lead">
            <h2 className="h-section">
              Total <span className="text-dust-500">Market Cap</span>
            </h2>
          </div>
        </div>
        <div className="glass rounded-3xl px-2 py-4 sm:p-6">
          <PriceGlowChart
            aspectRatio="3.2 / 1"
            colorMode="heatmap"
            data={chartData}
            defaultTimeframe={defaultTimeframe}
            events={chartEvents}
            onWindowChange={setChartWindow}
            showRangeFooter={false}
            valueLabel="$"
          />
        </div>
      </Reveal>

      <Reveal className="section" delay={0.14}>
        <div className="section-head">
          <div className="lead">
            <h2 className="h-section">Market Heatmap</h2>
          </div>
          <span className="eyebrow">size · cap / movers</span>
        </div>
        <Panel>
          {heatmap.isError ? (
            <div className="py-5 text-center text-[13px] text-haze-400">Couldn't load the heatmap. Try refreshing.</div>
          ) : (
            <MarketHeatmap
              defaultTimeframe={defaultTimeframe}
              linkBase="/stocks"
              sizeLabel="market cap"
              tiles={heatmap.data ?? []}
            />
          )}
        </Panel>
      </Reveal>

      {situation.data && (
        <Reveal className="section" delay={0.18}>
          <MarketSituation data={situation.data} />
        </Reveal>
      )}

      <Reveal className="section" delay={0.21}>
        <StatLedger stats={ledgerStats} />
      </Reveal>

      <Reveal className="section grid grid-cols-1 gap-6 sm:grid-cols-2" delay={0.24}>
        <Panel
          description="The 21 tickers ranked by trading volume in the last 24 hours."
          mark={<BarsMark className="h-[26px] w-[26px]" />}
          seal="by volume"
          title="Top Stocks"
        >
          <TopStocksTable rows={latestStocks} />
        </Panel>

        <Panel
          description="Total market cap across all tickers, grouped by sector. Historical points are reconstructed from price × latest observed shares; live points use upstream market-cap fields."
          mark={<NestedFacetMark className="h-[26px] w-[26px]" />}
          seal="live + reconstructed market cap"
          title="Sector Breakdown"
        >
          <SectorBreakdown stocks={latestStocks} />
        </Panel>
      </Reveal>

      <Reveal className="section">
        <div className="section-head">
          <div className="lead">
            <h2 className="h-section">All Stocks</h2>
          </div>
          <span className="eyebrow">{latestStocks.length} shown</span>
        </div>
        <Panel>
          {stocks.isError ? (
            <div className="py-5 text-center text-[13px] text-haze-400">Couldn't load stock prices. Try refreshing.</div>
          ) : stocks.isLoading ? (
            <div className="py-5 text-center text-[13px] text-muted-foreground">loading…</div>
          ) : (
            <StockTable rows={latestStocks} />
          )}
        </Panel>
      </Reveal>

      <Reveal className="section">
        <div className="section-head">
          <div className="lead">
            <h2 className="h-section">Upcoming Earnings</h2>
          </div>
          <div className="flex items-center gap-4">
            <span className="eyebrow">next known report per ticker</span>
          </div>
        </div>
        <Panel>
          {earningsUpcoming.isError ? (
            <div className="py-5 text-center text-[13px] text-haze-400">Couldn't load upcoming earnings. Try refreshing.</div>
          ) : (
            <EarningsUpcoming rows={earningsUpcoming.data ?? []} />
          )}
        </Panel>
      </Reveal>

      <Reveal className="section">
        <Panel
          description="Aggregate event study across every released report: does the earnings surprise predict the forward return, and is the reaction asymmetric? Fully separate fetch from the panels above."
          seal="surprise vs +1h / +24h / +72h return · 1 rotation cycle"
          title="Earnings Reaction"
        >
          {earningsStudy.isError ? (
            <div className="py-5 text-center text-[13px] text-haze-400">Couldn't load the earnings study. Try refreshing.</div>
          ) : earningsStudy.isLoading || !earningsStudy.data ? (
            <div className="py-5 text-center text-[13px] text-muted-foreground">loading…</div>
          ) : (
            <EarningsReaction data={earningsStudy.data} />
          )}
        </Panel>
      </Reveal>

      <Reveal className="section">
        <div className="section-head">
          <div className="lead">
            <h2 className="h-section">
              <Link className="text-inherit no-underline hover:text-ember-500" to="/stocks/feed">
                Live Feed
              </Link>
            </h2>
            <LiveDot />
          </div>
          <span className="eyebrow">
            <Link className="text-inherit no-underline hover:text-ember-500" to="/stocks/traders">
              AI Trading Desks →
            </Link>
          </span>
        </div>
        <Panel>
          <StockTradeFeed items={trades.data?.rows ?? []} />
        </Panel>
      </Reveal>
    </div>
  );
}

// Record<string, ...> constraint workaround -- same reasoning as
// admin-tracking.tsx's TrackedTokenRow/TrackedPlayerRow.
type StockRow = {
  symbol: string;
  name: string | null;
  sector: string | null;
  price: number | null;
  change_percent: number | null;
  volume: number | null;
  spread: number | null;
};

const STOCK_COLUMNS: { label: string; col: keyof StockRow }[] = [
  { label: 'Symbol', col: 'symbol' },
  { label: 'Name', col: 'name' },
  { label: 'Sector', col: 'sector' },
  { label: 'Price', col: 'price' },
  { label: 'Change', col: 'change_percent' },
  { label: 'Volume', col: 'volume' },
  { label: 'Spread', col: 'spread' },
];

function StockTable({ rows }: { rows: StockPrice[] }) {
  const { sorted, sort, toggleSort } = useSortableRows(rows as StockRow[], 'symbol');

  if (!rows.length) {
    return <div className="py-5 text-center text-[13px] text-muted-foreground">no stocks tracked yet</div>;
  }

  return (
    <div className="max-h-[560px] overflow-auto">
      <table className="panel-table w-full border-collapse">
        <thead>
          <tr>
            {STOCK_COLUMNS.map(({ label, col }) => (
              <SortableTh key={col} label={label} col={col} sort={sort} toggleSort={toggleSort} />
            ))}
          </tr>
        </thead>
        <tbody>
          {sorted.map((s) => (
            <tr key={s.symbol}>
              <td className="tk-cell">
                <EntityChip hue={32} ticker={s.symbol} />
                <EntityLink accent="ember" to={`/stocks/${encodeURIComponent(s.symbol)}`}>
                  <span className="tk block">{s.symbol}</span>
                </EntityLink>
              </td>
              <td className="text-dust-500">{s.name ?? 'N/A'}</td>
              <td className="text-dust-500">{s.sector ?? 'N/A'}</td>
              <td>{fmt(s.price)}</td>
              <td className={s.change_percent !== null && s.change_percent >= 0 ? 'text-palette-500' : 'text-haze-400'}>
                {s.change_percent !== null ? `${s.change_percent >= 0 ? '+' : ''}${s.change_percent.toFixed(2)}%` : 'N/A'}
              </td>
              <td>{fmt(s.volume, 0)}</td>
              <td className="text-dust-500">{s.spread !== null ? `${fmt(s.spread, 2)}%` : 'N/A'}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

const TOP_STOCKS_HEADERS = ['Symbol', 'Name', 'Volume', 'Change'];

// Deliberately NOT sortable (unlike StockTable above) -- mirrors
// dashboard.tsx's TopTokensTable, which renders an already-ordered slice
// with no interactive sort. Feeding a pre-sorted-descending-by-volume
// slice through useSortableRows (which defaults to ascending) would just
// re-sort it back to ascending on every render, defeating the point of
// "Top Stocks · by volume" (confirmed bug, final-review fix wave).
function TopStocksTable({ rows }: { rows: StockPrice[] }) {
  const byVolume = [...rows].sort((a, b) => (b.volume ?? 0) - (a.volume ?? 0)).slice(0, 10);

  if (!rows.length) return <div className="py-5 text-center text-[13px] text-muted-foreground">no data yet</div>;

  return (
    <div className="max-h-[560px] overflow-auto">
      <table className="panel-table w-full border-collapse">
        <thead>
          <tr>
            {TOP_STOCKS_HEADERS.map((h) => (
              <th key={h}>{h}</th>
            ))}
          </tr>
        </thead>
        <tbody>
          {byVolume.map((s) => (
            <tr key={s.symbol}>
              <td className="tk-cell">
                <EntityChip hue={32} ticker={s.symbol} />
                <EntityLink accent="ember" to={`/stocks/${encodeURIComponent(s.symbol)}`}>
                  <span className="tk block">{s.symbol}</span>
                </EntityLink>
              </td>
              <td className="text-dust-500">{s.name ?? 'N/A'}</td>
              <td>{fmt(s.volume, 0)}</td>
              <td className={s.change_percent !== null && s.change_percent >= 0 ? 'text-palette-500' : 'text-haze-400'}>
                {s.change_percent !== null ? `${s.change_percent >= 0 ? '+' : ''}${s.change_percent.toFixed(2)}%` : 'N/A'}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

/** Market cap by sector, computed client-side from the same
 * /api/admin/stocks list already fetched for the table below -- no new
 * endpoint. Substitutes for Dashboard.tsx's Concentration Rings, which
 * has no stock-side equivalent (there's no per-stock holder data). */
function SectorBreakdown({ stocks }: { stocks: StockPrice[] }) {
  if (!stocks.length) return <div className="py-5 text-center text-[13px] text-muted-foreground">no data yet</div>;

  const bySector = new Map<string, number>();
  let total = 0;
  for (const s of stocks) {
    const sector = s.sector ?? 'unknown';
    const cap = s.market_cap ?? 0;
    bySector.set(sector, (bySector.get(sector) ?? 0) + cap);
    total += cap;
  }
  const sorted = [...bySector.entries()].sort((a, b) => b[1] - a[1]);

  return (
    <div className="space-y-3">
      {sorted.map(([sector, cap]) => {
        const pct = total > 0 ? (cap / total) * 100 : 0;
        return (
          <div key={sector}>
            <div className="mb-1 flex items-center justify-between font-mono text-[11px] text-muted-foreground">
              <span className="uppercase tracking-wider text-ember-500">{sector}</span>
              <span>{pct.toFixed(1)}%</span>
            </div>
            <div className="h-1.5 overflow-hidden rounded-full bg-white/5">
              <div className="h-full rounded-full bg-ember-500" style={{ width: `${pct}%` }} />
            </div>
          </div>
        );
      })}
    </div>
  );
}
