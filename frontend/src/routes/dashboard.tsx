import { Link } from 'react-router-dom';
import { useEffect, useMemo, useRef, useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { api, HEATMAP_REFETCH_MS, LIVE_REFETCH_MS, SPARKLINE_REFETCH_MS, TOKEN_LIST_REFETCH_MS } from '@/lib/api';
import { useDocumentTitle } from '@/lib/use-document-title';
import { useAuth } from '@/lib/use-auth';
import { useDefaultTimeframe } from '@/lib/use-settings';
import { fmt, pctLabel } from '@/lib/format';
import { greetingFor } from '@/lib/greeting';
import { HEATMAP_LINE_ABOVE, HEATMAP_LINE_BELOW, heatmapGlow } from '@/lib/theme';
import { useSortableRows } from '@/lib/use-sortable-rows';
import { Panel } from '@/components/panels/panel';
import { SortableTh } from '@/components/panels/sortable-th';
import { StatLedger, type LedgerStat } from '@/components/panels/stat-ledger';
import { EntityLink } from '@/components/panels/entity-link';
import { EntityChip } from '@/components/panels/entity-chip';
import { NestedFacetMark, RingMark } from '@/components/marks';
import { TradeFeed, mergeFeed } from '@/components/panels/trade-feed';
import { InstrumentHero } from '@/components/panels/instrument-hero';
import { HeroStatsRow } from '@/components/panels/hero-stats-row';
import { BreadthStrip } from '@/components/panels/breadth-strip';
import { ELIX_INTRO_LAYOUT_ID, consumeIntroJustCompleted } from '@/components/intro/loading-intro';
import type { PriceGlowWindow } from '@/components/charts/price-glow-chart';
import { PriceHistoryChart } from '@/components/charts/price-history-chart';
import { filterByTimeframe, filterByWindow, windowShortLabel } from '@/lib/timeframe';
import { WealthTiersChart } from '@/components/charts/wealth-tiers-chart';
import { LiquidityAreaChart } from '@/components/charts/liquidity-area-chart';
import { ConcentrationRings } from '@/components/charts/concentration-rings';
import { MarketHeatmap } from '@/components/charts/market-heatmap';
import { Reveal } from '@/components/reveal';
import { ShimmeringText } from '@/components/shimmering-text';
import { LiveDot } from '@/components/live-dot';
import { useNearViewport } from '@/lib/use-near-viewport';
import type { ElixHoldersResponse } from '@/types/api';

function DeferredPlaceholder({ className = 'h-[220px]' }: { className?: string }) {
  return <div className={`flex items-center justify-center text-[13px] text-muted-foreground ${className}`}>loading…</div>;
}

/** Ticker chip hue for a table row: 142 up / 4 down, mirroring
 * `heatmapGlow`'s own flat-momentum convention (its `HEAT_NEUTRAL`, h210)
 * when there's no pct-change to key off of -- rather than defaulting to
 * green for a ticker outside the heatmap universe. */
function chipHue(pctChange: number | null | undefined): number {
  const { direction } = heatmapGlow(pctChange);
  if (direction === 'up') return 142;
  if (direction === 'down') return 4;
  return 210;
}

const ELIX_CANDLES = { name: 'ELIX', load: api.elixCandles };

export function Dashboard() {
  useDocumentTitle('Dashboard');
  // useRef, not useState's lazy initializer: React 18 StrictMode
  // double-invokes state initializers on mount and discards the first
  // call's result, but `consumeIntroJustCompleted()` clears the flag as a
  // side effect of being called -- so the *second* invocation would always
  // see it already cleared, silently breaking the one-shot guarantee in
  // dev (StrictMode double-invoke is dev-only; the production build
  // doesn't do this, which is why testing only against a prod build
  // wouldn't catch it). A ref persists across that double-render -- it's
  // tied to the fiber, not to how many times the render function has been
  // called -- so guarding on `.current === undefined` here correctly reads
  // the flag exactly once even when the surrounding render runs twice.
  const skipHeroCountUpRef = useRef<boolean | undefined>(undefined);
  if (skipHeroCountUpRef.current === undefined) {
    skipHeroCountUpRef.current = consumeIntroJustCompleted();
  }
  const skipHeroCountUp = skipHeroCountUpRef.current;
  const { isLoggedIn, displayName } = useAuth();
  const [heatmapRef, heatmapNear] = useNearViewport<HTMLDivElement>();
  const [historyRef, historyNear] = useNearViewport<HTMLDivElement>();
  const [feedRef, feedNear] = useNearViewport<HTMLDivElement>();
  const [allTokensRef, allTokensNear] = useNearViewport<HTMLDivElement>();
  // ShimmeringText loops indefinitely by default (right for a "· live"
  // indicator, wrong for a greeting seen every visit -- a permanent
  // shimmer would wear out fast). Pause it after one sweep instead.
  const [greetingSettled, setGreetingSettled] = useState(false);
  useEffect(() => {
    const id = setTimeout(() => setGreetingSettled(true), 1400);
    return () => clearTimeout(id);
  }, []);
  // Reverted from the brief #139 aggregate-endpoint experiment: bundling
  // price_history/elix_tiers/liquidity_security (each unbounded -- every
  // snapshot ever collected, no limit) into one blocking response made a
  // single /api/dashboard call take ~29s and ~12MB in production, and
  // blocked the *entire* page on it instead of just one slow panel.
  // Separate parallel requests -- slower individually, much better in
  // aggregate and far less blast radius when one of them is slow.
  const status = useQuery({ queryKey: ['status'], queryFn: api.status, refetchInterval: LIVE_REFETCH_MS });
  const priceHistory = useQuery({ queryKey: ['history-price'], queryFn: api.historyPrice, refetchInterval: LIVE_REFETCH_MS });
  const tokensLatest = useQuery({ queryKey: ['tokens-latest'], queryFn: api.tokensLatest, refetchInterval: LIVE_REFETCH_MS });
  const tokensAll = useQuery({ queryKey: ['tokens-all'], queryFn: api.tokensAll, refetchInterval: TOKEN_LIST_REFETCH_MS, staleTime: TOKEN_LIST_REFETCH_MS, enabled: allTokensNear });
  const feedDex = useQuery({ queryKey: ['feed-dex'], queryFn: api.feedDex, refetchInterval: LIVE_REFETCH_MS, enabled: feedNear });
  const feedElix = useQuery({ queryKey: ['feed-elix'], queryFn: api.feedElix, refetchInterval: LIVE_REFETCH_MS, enabled: feedNear });
  const feedCreations = useQuery({ queryKey: ['feed-creations'], queryFn: api.feedCreations, refetchInterval: LIVE_REFETCH_MS, enabled: feedNear });
  const elixHolders = useQuery({ queryKey: ['elix-holders'], queryFn: api.elixHolders, refetchInterval: TOKEN_LIST_REFETCH_MS, staleTime: TOKEN_LIST_REFETCH_MS, enabled: historyNear });
  const elixTiers = useQuery({ queryKey: ['elix-tiers'], queryFn: api.historyElixTiers, refetchInterval: LIVE_REFETCH_MS, enabled: historyNear });
  const liquiditySecurity = useQuery({ queryKey: ['liquidity-security'], queryFn: api.historyLiquiditySecurity, refetchInterval: LIVE_REFETCH_MS, enabled: historyNear });
  const marketHeatmap = useQuery({ queryKey: ['market-heatmap'], queryFn: api.marketHeatmap, refetchInterval: HEATMAP_REFETCH_MS, staleTime: HEATMAP_REFETCH_MS, enabled: heatmapNear });

  const latest = status.data?.latest ?? null;
  // Memoized on `priceHistory.data` (not a `?? []` fallback bound to a local,
  // which is a fresh array on every render) -- PriceGlowChart's
  // onWindowChange effect depends on this array's identity via its own
  // `visible` memo, so a fresh reference here on every render (regardless
  // of whether the data actually changed) fed straight back into a
  // setChartWindow call below, which re-renders Dashboard, which made a
  // new chartData reference again: an infinite render loop, specific to
  // this page since it's the only PriceGlowChart caller wired to
  // onWindowChange. Memoizing on the query's own data reference breaks the
  // cycle -- chartData only gets a new reference when the data itself changes
  // (i.e. an actual poll update), including the undefined-forever case where
  // the query never resolves.
  const chartData = useMemo(
    () => (priceHistory.data ?? []).map((p) => ({ date: new Date(p.t), value: p.p })),
    [priceHistory.data],
  );

  // Populated by PriceGlowChart's onWindowChange, so the Hero's delta/meta
  // text always matches whichever timeframe is selected in the chart below
  // it, rather than always showing the full-history change.
  const defaultTimeframe = useDefaultTimeframe();
  const [chartWindow, setChartWindow] = useState<PriceGlowWindow>(() => ({
    kind: 'preset',
    timeframe: defaultTimeframe,
    pctChange: null,
  }));
  const momentum = heatmapGlow(chartWindow.pctChange);
  const heroMeta = `${windowShortLabel(chartWindow)} window`;

  // Reuses the exact same `filterByWindow` slice PriceGlowChart itself
  // computed for `chartWindow` -- so HIGH/LOW always match whatever
  // timeframe tab (or drag-committed custom range) is selected below, not
  // a fixed 24h window. `dex_volume_elix_24h` stays a fixed 24h backend
  // aggregate regardless (also used in `ledgerStats` below as "24h Dex
  // Vol") -- there's no per-arbitrary-timeframe volume figure to switch it
  // to, so it's labeled "24H VOL" rather than following the timeframe like
  // the other two.
  const visiblePrices = filterByWindow(chartData, chartWindow).map((p) => p.value);
  const heroStats = [
    // 4 decimals, matching the hero price above (decimals=4).
    visiblePrices.length > 0 && { label: `${windowShortLabel(chartWindow)} HIGH`, value: fmt(Math.max(...visiblePrices), 4) },
    visiblePrices.length > 0 && { label: `${windowShortLabel(chartWindow)} LOW`, value: fmt(Math.min(...visiblePrices), 4) },
    latest?.dex_volume_elix_24h != null && { label: '24H VOL', value: fmt(latest.dex_volume_elix_24h) },
  ].filter((s): s is { label: string; value: string } => Boolean(s));

  const ledgerStats: LedgerStat[] = latest
    ? [
        { key: 'elix_holders', label: 'Holders', value: latest.elix_holders, decimals: 0 },
        { key: 'elix_top10_pct', label: 'Top 10%', value: latest.elix_top10_pct, decimals: 1, suffix: '%' },
        { key: 'elix_gini', label: 'Gini', value: latest.elix_gini, decimals: 3 },
        { key: 'pool_elix', label: 'Pool Elix', value: latest.pool_elix },
        { key: 'pool_cash', label: 'Pool Cash', value: latest.pool_cash },
        { key: 'dex_volume_elix_24h', label: '24h Dex Vol', value: latest.dex_volume_elix_24h },
      ]
    : [];

  const latestLiquidity = (liquiditySecurity.data ?? []).at(-1);
  const latestTiers = (elixTiers.data ?? []).at(-1);

  // Neither TopTokensTable's nor AllTokensTable's row shape carries a
  // pct-change field of its own, but the heatmap tiles fetched above for
  // the Market heatmap section do -- reuse them so the ticker chips reflect
  // real momentum instead of a hardcoded green hue. Tickers outside the
  // heatmap universe simply miss the lookup and fall back to neutral.
  const pctByTicker = useMemo(() => {
    const map = new Map<string, number | null>();
    for (const tile of marketHeatmap.data?.tokens ?? []) map.set(tile.ticker, tile.pct_change_1d);
    return map;
  }, [marketHeatmap.data]);

  return (
    <div>
      <Reveal>
        {isLoggedIn && displayName && (
          /* The mockup's `.greeting`: mono 11.5px, .1em tracking, uppercase,
             dust, centered, 46px of air before the hero. Shimmer is a
             one-shot sweep on mount (same ShimmeringText used for "· live"
             labels elsewhere), not a looping effect -- a permanent shimmer
             on a greeting you see every visit would wear out fast. The
             mockup bolds the name in `--ash`; ShimmeringText animates a
             single flat string, so the whole line stays one color. */
          <div className="mt-2 mb-[24px] text-center sm:mt-0 sm:mb-[46px]">
            <ShimmeringText
              className="font-mono text-[11.5px] uppercase tracking-[0.1em] text-dust-500"
              duration={1.2}
              paused={greetingSettled}
              text={greetingFor(displayName)}
            />
          </div>
        )}
        {/* layoutId is only for the one mount that's actually taking a
            hand-off from the intro (skipHeroCountUp true). Passing it on
            every mount (as this used to) meant a plain re-navigation back
            to "/" (e.g. Browse -> Dashboard) still had a *previous*
            elix-hero position in Framer Motion's memory to transition
            from, so it ran a real (if visually a no-op) shared-layout
            transform -- unlike a true first load, which has no prior
            instance to animate from and so never applies one. Confirmed
            via screen recording: that transform is enough to trip the same
            "background-clip: text won't repaint through an active
            ancestor transform" bug already hit once for a different
            transform boundary (see GradientDigitRoll's own comment,
            commit 3c8a2cd) -- one digit (observed: the tens digit of
            "20.1647") renders fully blank and stays that way, even though
            the underlying value is correct throughout. Scoping layoutId to
            only the real hand-off mount removes that stray transform on
            ordinary navigation. */}
        <InstrumentHero
          decimals={4}
          delta={pctLabel(chartWindow.pctChange)}
          deltaColor={momentum.color}
          eyebrow="Elix"
          lastTickAt={status.dataUpdatedAt}
          layoutId={skipHeroCountUp ? ELIX_INTRO_LAYOUT_ID : undefined}
          meta={heroMeta}
          prefix="$"
          skipCountUp={skipHeroCountUp}
          value={latest?.elix_price ?? null}
          watermark="OBSIDIAN"
          watermarkStretch={0.92}
        />
        <HeroStatsRow stats={heroStats} />
        {marketHeatmap.data?.breadth && <BreadthStrip breadth={marketHeatmap.data.breadth} />}
      </Reveal>
      {/* The mockup gives this section 64px of top air, not the standard
          96px -- it sits directly under the hero, which carries its own
          bottom padding. The chart's timeframe pills live inside
          PriceGlowChart (where the mockup puts them in the section head);
          moving them out would mean reworking chart internals, which this
          pass deliberately leaves alone. */}
      <Reveal className="section mt-16" delay={0.07}>
        <div className="section-head">
          <div className="lead">
            <h2 className="h-section">
              ELIX <span className="text-dust-500">/ USD</span>
            </h2>
          </div>
        </div>
        <div className="glass rounded-3xl px-2 py-4 sm:p-6">
          <PriceHistoryChart
            candles={ELIX_CANDLES}
            aspectRatio="3.2 / 1"
            colorMode="heatmap"
            data={chartData}
            defaultTimeframe={defaultTimeframe}
            onWindowChange={setChartWindow}
            showRangeFooter={false}
          />
        </div>
      </Reveal>

      <div ref={heatmapRef}>
        <Reveal className="section" delay={0.14}>
          <div className="section-head">
            <div className="lead">
              <h2 className="h-section">Market heatmap</h2>
            </div>
            {/* The mockup's momentum legend. ±15% is theme.ts's CLAMP_PCT --
                the point past which a tile reads as maximally hot/cold. */}
            <div className="flex items-center gap-2.5 font-mono text-[10.5px] uppercase tracking-[0.07em] text-dust-500">
              <span>-15%</span>
              <i
                aria-hidden
                className="block h-1.5 w-[120px] rounded-[1px]"
                style={{
                  background:
                    'linear-gradient(90deg, hsl(4 60% 46%), hsl(4 30% 22%), hsl(220 10% 18%), hsl(137 30% 22%), hsl(137 60% 46%))',
                }}
              />
              <span>+15%</span>
            </div>
          </div>
          <Panel seal={marketHeatmap.data ? `${marketHeatmap.data.tokens.length} tokens tracked` : undefined} title="By liquidity · 24h move">
            {heatmapNear && marketHeatmap.data ? (
              <MarketHeatmap defaultTimeframe={defaultTimeframe} tiles={marketHeatmap.data.tokens} />
            ) : (
              <DeferredPlaceholder className="h-[360px]" />
            )}
          </Panel>
        </Reveal>
      </div>

      {latest && (
        <Reveal className="section" delay={0.21}>
          <StatLedger stats={ledgerStats} />
        </Reveal>
      )}

      {/* The mockup gives this pair no section head -- the two `.h-panel`
          titles carry it, and its `.cols` grid is deliberately uneven
          (1.32fr / 1fr) so the table gets the wider column. */}
      <Reveal className="section grid grid-cols-1 gap-6 sm:grid-cols-[1.32fr_1fr]" delay={0.28}>
        <Panel mark={<NestedFacetMark className="h-[26px] w-[26px]" />} seal="by recent volume" title="Top tokens">
          <TopTokensTable pctByTicker={pctByTicker} rows={tokensLatest.data ?? []} />
        </Panel>

        <Panel mark={<RingMark className="h-[26px] w-[26px]" />} title="Wealth concentration">
          <div className="flex flex-wrap items-center gap-[30px]">
            <ConcentrationRings gini={latest?.elix_gini ?? null} top10Pct={latest?.elix_top10_pct ?? null} />
            {/* The mockup's `.ring-legend`. Swatch colours are read off
                ConcentrationRings' own series, not the mockup's literals,
                so the key always agrees with what the rings actually draw. */}
            <div className="min-w-[150px] flex-1">
              <RingLegendRow color={HEATMAP_LINE_BELOW} label="Gini coefficient" value={latest?.elix_gini != null ? latest.elix_gini.toFixed(3) : 'N/A'} />
              <RingLegendRow color="hsl(var(--mode-accent))" label="Top 10% share" value={latest?.elix_top10_pct != null ? `${latest.elix_top10_pct.toFixed(1)}%` : 'N/A'} />
              <p className="section-note m-0">
                How concentrated ELIX holdings are among top players: the Gini coefficient (0 = perfectly even, 1 = one holder owns
                everything) and the top 10%&apos;s share.
              </p>
            </div>
          </div>
        </Panel>
      </Reveal>

      <div ref={historyRef}>
        <Reveal className="section" delay={0.3}>
          <ElixHoldersPanel data={elixHolders.data} />
        </Reveal>

        {/* Also head-less in the mockup, on an even `.cols-even` grid. The
            per-panel seal becomes the mockup's `.chart-key`; the footer row
            becomes its `.strip`. */}
        <Reveal className="section grid grid-cols-1 gap-6 sm:grid-cols-2" delay={0.35}>
          <Panel
            seal={
              <span className="chart-key">
                <ChartKeyItem color="hsl(var(--palette-500))" label="Top holder" />
                <ChartKeyItem color="hsl(var(--palette-300))" label="Top 2–10" />
                <ChartKeyItem color="hsl(var(--forest-500))" label="Top 11–50" />
                <ChartKeyItem color="hsl(var(--haze-400))" label="Rest" />
              </span>
            }
            title="Elix tiers"
          >
            {historyNear && elixTiers.data ? <WealthTiersChart history={elixTiers.data} /> : <DeferredPlaceholder />}
            {latestTiers && (
              <div className="strip">
                <StripCell k="Top holder" v={fmt(latestTiers.t1, 0)} />
                <StripCell k="Top 2–10" v={fmt(latestTiers.t2_10, 0)} />
                <StripCell k="Top 11–50" v={fmt(latestTiers.t11_50, 0)} />
                <StripCell k="Rest" v={fmt(latestTiers.rest, 0)} />
              </div>
            )}
          </Panel>

          <Panel
            seal={
              <span className="chart-key">
                <ChartKeyItem color="hsl(var(--palette-500))" label="Pooled" />
                <ChartKeyItem color="hsl(var(--forest-500))" label="Secured" />
              </span>
            }
            title="Liquidity &amp; security"
          >
            {historyNear && liquiditySecurity.data ? <LiquidityAreaChart history={liquiditySecurity.data} /> : <DeferredPlaceholder />}
            {latestLiquidity && (
              <div className="strip">
                <StripCell k="Live" v={String(latestLiquidity.live_tokens ?? 0)} />
                <StripCell k="Vaulted" v={String(latestLiquidity.vaulted_tokens ?? 0)} />
                <StripCell k="Timelocked" v={String(latestLiquidity.timelocked_tokens ?? 0)} />
              </div>
            )}
          </Panel>
        </Reveal>
      </div>

      <div ref={feedRef}>
        <Reveal className="section">
          <div className="section-head">
            <div className="lead">
              <h2 className="h-section">
                <Link className="text-inherit no-underline transition-colors hover:text-[hsl(var(--mode-accent))]" to="/obsidian/feed">
                  Live feed
                </Link>
              </h2>
              <LiveDot />
            </div>
            <p className="section-note">
              Every dex and elix fill on tracked tokens, straight off the poller. Anonymous traders show as their wallet tag.
            </p>
          </div>
          <Panel>
            {feedNear && feedDex.data && feedElix.data && feedCreations.data
              ? <TradeFeed items={mergeFeed(feedDex.data, feedElix.data, feedCreations.data)} />
              : <DeferredPlaceholder />}
          </Panel>
        </Reveal>
      </div>

      <div ref={allTokensRef}>
        {!allTokensNear ? <DeferredPlaceholder className="h-[180px]" />
        : tokensAll.isLoading ? <DeferredPlaceholder className="h-[180px]" />
        : tokensAll.data?.length ? (
          <Reveal className="section">
            <div className="section-head">
              <div className="lead">
                <h2 className="h-section">All tracked tokens</h2>
              </div>
              <span className="eyebrow">{tokensAll.data.length} rows · sortable</span>
            </div>
            <Panel>
              <div className="max-h-[420px] overflow-auto">
                <AllTokensTable pctByTicker={pctByTicker} rows={tokensAll.data} />
              </div>
            </Panel>
          </Reveal>
        ) : null}
      </div>
    </div>
  );
}

type ElixHoldersRank = keyof ElixHoldersResponse;

const ELIX_HOLDER_RANKS: { key: ElixHoldersRank; label: string; note: string }[] = [
  { key: 'elix', label: 'Raw ELIX', note: 'ELIX held directly, not counting ELIX invested in coins.' },
  { key: 'portfolio', label: 'Total portfolio', note: 'Raw ELIX plus the current value of every coin held, in ELIX.' },
];

/** #524: top 10 players by ELIX, toggleable between raw balance and total
 * portfolio value. Both rankings arrive in one response, so toggling never
 * refetches. Both columns always show; the toggle only changes the order. */
function ElixHoldersPanel({ data }: { data: ElixHoldersResponse | undefined }) {
  const [rank, setRank] = useState<ElixHoldersRank>('portfolio');
  const active = ELIX_HOLDER_RANKS.find((r) => r.key === rank) ?? ELIX_HOLDER_RANKS[0];
  const rows = data?.[rank] ?? [];
  return (
    <Panel seal="latest sweep" title="Top ELIX holders">
      <div className="mb-4 flex flex-wrap items-center gap-2">
        {ELIX_HOLDER_RANKS.map(({ key, label }) => (
          <button
            aria-pressed={rank === key}
            className={`rounded-[7px] px-3 py-1.5 text-[12.5px] font-semibold transition-colors ${
              rank === key ? 'bg-foreground/[0.07] text-foreground' : 'bg-obsidian-700/60 text-muted-foreground hover:text-foreground'
            }`}
            key={key}
            onClick={() => setRank(key)}
            style={rank === key ? { boxShadow: 'inset 0 0 0 1px hsl(var(--mode-accent) / .45)' } : undefined}
            type="button"
          >
            {label}
          </button>
        ))}
        <span className="section-note m-0">{active.note}</span>
      </div>
      {!data ? (
        <DeferredPlaceholder />
      ) : !rows.length ? (
        <div className="py-5 text-center text-[13px] text-muted-foreground">no data yet</div>
      ) : (
        <div className="overflow-x-auto">
          <table className="panel-table w-full border-collapse">
            <thead>
              <tr>
                <th>Player</th>
                <th>Raw ELIX</th>
                <th>Portfolio (elix)</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((r, i) => (
                <tr key={r.username}>
                  <td>
                    <span className="mr-3 inline-block w-5 text-dust-500">{i + 1}</span>
                    <EntityLink to={`/obsidian/player/${encodeURIComponent(r.username)}`}>{r.username}</EntityLink>
                  </td>
                  <td className={rank === 'elix' ? 'text-foreground' : undefined}>{fmt(r.elix_balance, 0)}</td>
                  <td className={rank === 'portfolio' ? 'text-foreground' : undefined}>{fmt(r.portfolio_elix, 0)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </Panel>
  );
}

/** One `.chart-key` entry: an explicitly coloured swatch plus its label. */
function ChartKeyItem({ color, label }: { color: string; label: string }) {
  return (
    <span>
      <i aria-hidden style={{ background: color }} />
      {label}
    </span>
  );
}

/** One cell of the mockup's `.strip` footer under a chart. */
function StripCell({ k, v }: { k: string; v: string }) {
  return (
    <div>
      <div className="k">{k}</div>
      <div className="v">{v}</div>
    </div>
  );
}

/** One row of the mockup's `.ring-legend` beside the concentration rings. */
function RingLegendRow({ color, label, value }: { color: string; label: string; value: string }) {
  return (
    <div className="mb-3.5 flex items-baseline gap-3">
      <i aria-hidden className="block h-2.5 w-2.5 flex-none -translate-y-px rounded-[1px]" style={{ background: color }} />
      <div>
        <div className="font-mono text-[10.5px] uppercase tracking-[0.07em] text-dust-500">{label}</div>
        <div className="font-mono text-[1.3rem] font-semibold tabular-nums">{value}</div>
      </div>
    </div>
  );
}

/** Recent-trend sparkline for one Top-tokens row. Its own `useQuery` (rather
 * than one fetch hoisted into the parent) is what lets each of the 5
 * visible rows (the top-5 leaderboard) cache/stale independently by ticker;
 * a `SPARKLINE_REFETCH_MS` (3min) cadence keeps those parallel requests
 * from hammering /price-history as often as the main table's own 20s poll. */
function TopTokenSparkline({ ticker }: { ticker: string }) {
  const history = useQuery({
    queryKey: ['token-price-history', ticker],
    queryFn: () => api.tokenPriceHistory(ticker),
    staleTime: SPARKLINE_REFETCH_MS,
    refetchInterval: SPARKLINE_REFETCH_MS,
  });

  // token_price_history() returns full resolution for the last 7 days plus
  // a downsampled all-time tail (db.py docstring) -- filter to just the 7d
  // window the table's header advertises, using the same last-point-relative
  // cutoff as filterByTimeframe (PriceGlowChart's own timeframe filter).
  const historyPoints = (history.data?.history ?? [])
    .map((h) => ({
      date: new Date('fetched_at' in h ? h.fetched_at : h.snapshot_at),
      value: h.price,
    }))
    .filter((p): p is { date: Date; value: number } => p.value != null);
  const prices = filterByTimeframe(historyPoints, '7D').map((p) => p.value);

  const width = 64;
  const height = 24;
  if (prices.length < 2) {
    return <svg aria-hidden className="block" height={height} width={width} />;
  }

  const min = Math.min(...prices);
  const max = Math.max(...prices);
  const range = max - min || 1;
  const points = prices
    .map((p, i) => {
      const x = (i / (prices.length - 1)) * width;
      const y = height - ((p - min) / range) * height;
      return `${x.toFixed(1)},${y.toFixed(1)}`;
    })
    .join(' ');
  const color = prices[prices.length - 1] >= prices[0] ? HEATMAP_LINE_ABOVE : HEATMAP_LINE_BELOW;

  return (
    <svg aria-hidden className="block" height={height} viewBox={`0 0 ${width} ${height}`} width={width}>
      <polyline fill="none" points={points} stroke={color} strokeLinecap="round" strokeLinejoin="round" strokeWidth={1.5} />
    </svg>
  );
}

function TopTokensTable({
  pctByTicker,
  rows,
}: {
  pctByTicker: Map<string, number | null>;
  rows: { ticker: string; name: string | null; price: number | null; volume_elix: number | null; holders: number | null }[];
}) {
  if (!rows.length) return <div className="py-5 text-center text-[13px] text-muted-foreground">no data yet</div>;
  return (
    <div className="overflow-x-auto">
      <table className="panel-table w-full border-collapse">
        <thead>
          <tr>
            {['Ticker', '7d', 'Price (elix)', 'Vol (elix)', 'Holders'].map((h) => (
              <th key={h}>{h}</th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.slice(0, 10).map((t) => (
            <tr key={t.ticker}>
              <td className="tk-cell">
                <EntityChip hue={chipHue(pctByTicker.get(t.ticker))} ticker={t.ticker} />
                <EntityLink to={`/obsidian/token/${encodeURIComponent(t.ticker)}`}>
                  <span className="tk block">{t.ticker}</span>
                  {t.name && <span className="nm block">{t.name}</span>}
                </EntityLink>
              </td>
              <td>
                <TopTokenSparkline ticker={t.ticker} />
              </td>
              <td>{fmt(t.price, 4)}</td>
              <td>{fmt(t.volume_elix)}</td>
              <td>{t.holders}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

type TokenRow = { ticker: string; price: number | null; liquidity_elix: number | null; circulating: number | null; status: string | null };

const ALL_TOKENS_COLUMNS: { label: string; col: keyof TokenRow }[] = [
  { label: 'Ticker', col: 'ticker' },
  { label: 'Price (elix)', col: 'price' },
  { label: 'Liquidity (elix)', col: 'liquidity_elix' },
  { label: 'Circulating', col: 'circulating' },
  { label: 'Status', col: 'status' },
];

function AllTokensTable({ pctByTicker, rows }: { pctByTicker: Map<string, number | null>; rows: TokenRow[] }) {
  const { sorted, sort, toggleSort } = useSortableRows(rows, 'ticker');

  return (
    <table className="panel-table w-full border-collapse">
      <thead>
        <tr>
          {ALL_TOKENS_COLUMNS.map(({ label, col }) => (
            <SortableTh key={col} label={label} col={col} sort={sort} toggleSort={toggleSort} />
          ))}
        </tr>
      </thead>
      <tbody>
        {sorted.map((t) => (
          <tr key={t.ticker}>
            <td className="tk-cell">
              <EntityChip hue={chipHue(pctByTicker.get(t.ticker))} ticker={t.ticker} />
              <EntityLink to={`/obsidian/token/${encodeURIComponent(t.ticker)}`}>
                <span className="tk block">{t.ticker}</span>
              </EntityLink>
            </td>
            <td>{fmt(t.price, 6)}</td>
            <td>{fmt(t.liquidity_elix)}</td>
            <td>{fmt(t.circulating, 0)}</td>
            <td className="text-dust-500">{t.status || 'N/A'}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}
