import { useMemo, useState, type ReactNode } from 'react';
import { useQuery } from '@tanstack/react-query';
import { useParams } from 'react-router-dom';
import { Coins } from 'lucide-react';
import { api, LIVE_REFETCH_MS } from '@/lib/api';
import { useDocumentTitle } from '@/lib/use-document-title';
import { useDefaultTimeframe } from '@/lib/use-settings';
import { fmt, pctLabel } from '@/lib/format';
import { heatmapGlow } from '@/lib/theme';
import { filterByWindow, windowShortLabel, DEFAULT_ENABLED_TIMEFRAMES, type TimeframeKey } from '@/lib/timeframe';
import { useIsMobile } from '@/lib/use-is-mobile';
import { Panel } from '@/components/panels/panel';
import { StatLedger, type LedgerStat } from '@/components/panels/stat-ledger';
import { VolumeTable } from '@/components/panels/volume-table';
import { HoldersTable } from '@/components/panels/holders-table';
import { OwnerActivity } from '@/components/panels/owner-activity';
import { TradeFeed, mergeFeed } from '@/components/panels/trade-feed';
import { InstrumentHero } from '@/components/panels/instrument-hero';
import { HeroStatsRow } from '@/components/panels/hero-stats-row';
import { TimeframePills } from '@/components/charts/timeframe-pills';
import type { PriceGlowWindow } from '@/components/charts/price-glow-chart';
import { PriceHistoryChart } from '@/components/charts/price-history-chart';
import type { ChartEvent } from '@/charts/event-markers';
import { Reveal } from '@/components/reveal';
import { LiveDot } from '@/components/live-dot';
import { StarToggle } from '@/components/panels/star-toggle';
import { ProLock } from '@/components/panels/pro-lock';

export function TokenDetail() {
  const { ticker = '' } = useParams();
  useDocumentTitle(ticker || null);
  const { data, isLoading, dataUpdatedAt } = useQuery({
    queryKey: ['token-full', ticker],
    queryFn: () => api.tokenFull(ticker),
    refetchInterval: LIVE_REFETCH_MS,
  });
  const ownerActivity = useQuery({
    queryKey: ['token-owner', ticker],
    queryFn: () => api.tokenOwner(ticker),
    enabled: Boolean(ticker),
  });
  // Populated by PriceGlowChart's onWindowChange, same pattern as
  // Dashboard, so the HIGH/LOW stat labels below and the hero's own
  // delta/meta always match whichever timeframe tab is selected in this
  // token's own chart. Timeframe comes from the user's saved setting
  // (falling back to 7D), matching the `defaultTimeframe` prop passed to
  // PriceGlowChart below.
  const defaultTimeframe = useDefaultTimeframe();
  const [chartWindow, setChartWindow] = useState<PriceGlowWindow>(() => ({
    kind: 'preset',
    timeframe: defaultTimeframe,
    pctChange: null,
  }));
  // Trade Stats card's own timeframe pill (issue #200) -- independent of
  // the price chart's `chartWindow` above, since a user may want to look
  // at different windows for price history vs. trade activity. Defaults to
  // 7D, matching every other timeframe selector on this page.
  const [tradeStatsWindow, setTradeStatsWindow] = useState<TimeframeKey>('7D');
  const isMobile = useIsMobile();
  // Memoized on `data` (not recomputed on every render) for the exact
  // reason Dashboard's own `chartData` is -- PriceGlowChart's
  // onWindowChange effect depends on this array's identity via its own
  // `visible` memo, so a fresh reference here on every render fed straight
  // back into `setChartWindow` below, which re-renders TokenDetail, which
  // made a new `chartData` reference again: an infinite render loop tight
  // enough to make the whole page (including the header nav) stop
  // responding to clicks. Confirmed live -- this is what broke navigating
  // away from a token page before this fix.
  const chartData = useMemo(() => {
    if (!data) return [];
    const series = data.partner_price_history.length ? data.partner_price_history : data.leaderboard_history;
    return series
      .map((p) => ({
        date: new Date('fetched_at' in p ? p.fetched_at : p.snapshot_at),
        value: p.price ?? 0,
      }))
      .filter((p) => Number.isFinite(p.date.getTime()));
  }, [data]);

  const chartEvents = useMemo<ChartEvent[]>(() => {
    if (!data) return [];
    return data.events
      .map((e) => ({
        timestamp: new Date(e.timestamp),
        kind: e.kind,
        label: e.label,
        detail: e.detail,
      }))
      .filter((e) => Number.isFinite(e.timestamp.getTime()))
      .sort((a, b) => a.timestamp.getTime() - b.timestamp.getTime());
  }, [data]);

  if (isLoading || !data) {
    return <div className="py-16 text-center text-[13px] text-muted-foreground">loading…</div>;
  }

  const ownerData = ownerActivity.data;

  const momentum = heatmapGlow(chartWindow.pctChange);
  const tradeStats = data.stats.trade_stats_by_window[tradeStatsWindow] ?? {
    trade_counts: { buys: 0, sells: 0, total: 0 },
    avg_trade_size_elix: null,
  };
  const detail = data.latest_detail;
  const detailStats: LedgerStat[] = detail
    ? [
        { key: 'price', label: 'Price', value: detail.price, decimals: 6, accent: true },
        { key: 'pool_elix', label: 'Pool Elix', value: detail.pool_elix },
        { key: 'supply', label: 'Supply', value: detail.supply, decimals: 0 },
        { key: 'burned', label: 'Burned', value: detail.burned, decimals: 0 },
        { key: 'withdrawable_elix', label: 'Withdrawable', value: detail.withdrawable_elix },
        { key: 'secured_elix', label: 'Secured', value: detail.secured_elix },
      ]
    : [];
  const createdLabel = detail?.created_at
    ? new Intl.DateTimeFormat('en-US', { month: 'short', day: 'numeric', year: 'numeric' }).format(new Date(detail.created_at))
    : null;

  // HIGH/LOW track whichever timeframe tab is selected in the chart below
  // (same `filterByTimeframe` slice PriceGlowChart computed for itself, via
  // `chartWindow`), same idea as Dashboard's own heroStats. VOL is NOT
  // always available per-token: it only exists in `leaderboard_history`
  // (the free top-5 leaderboard sweep), which many tokens simply never
  // appear in, so it's shown only when a recent (last-24h) entry actually
  // has one, quietly omitted otherwise rather than faked or left as a
  // placeholder -- and it stays a fixed 24h figure (labeled "24H VOL")
  // rather than following the timeframe tab like HIGH/LOW do, since no
  // per-arbitrary-timeframe volume aggregate exists in this data.
  const dayAgo = Date.now() - 24 * 60 * 60 * 1000;
  const visiblePrices = filterByWindow(chartData, chartWindow).map((p) => p.value);
  const recentLeaderboard = data.leaderboard_history.filter((h) => new Date(h.snapshot_at).getTime() >= dayAgo);
  const latestVolume = recentLeaderboard.length ? recentLeaderboard[recentLeaderboard.length - 1].volume_elix : null;
  const heroStats = [
    // 6 decimals, matching the hero price above (decimals=6) -- 2 rounded
    // any sub-$0.005 token's HIGH/LOW to a flat "0.00" (see issue #160).
    visiblePrices.length > 0 && { label: `${windowShortLabel(chartWindow)} HIGH`, value: fmt(Math.max(...visiblePrices), 6) },
    visiblePrices.length > 0 && { label: `${windowShortLabel(chartWindow)} LOW`, value: fmt(Math.min(...visiblePrices), 6) },
    latestVolume != null && { label: '24H VOL', value: fmt(latestVolume) },
  ].filter((s): s is { label: string; value: string } => Boolean(s));

  return (
    <div>
      <Reveal>
        <div className="relative">
          <div className="absolute right-0 top-0">
            <StarToggle entityRef={ticker} kind="token" />
          </div>
          <InstrumentHero
            decimals={6}
            delta={pctLabel(chartWindow.pctChange)}
            deltaColor={momentum.color}
            eyebrow="Token"
            title={ticker}
            icon={<Coins aria-hidden="true" className="h-3 w-3" />}
            lastTickAt={dataUpdatedAt}
            meta={`${windowShortLabel(chartWindow)} window`}
            size="md"
            stretch={data.stats.price_zscore}
            value={data.current_price}
          />
        </div>
        <HeroStatsRow stats={heroStats} />
      </Reveal>

      <MaybeLocked locked={data.locked}>
        <Reveal className="sm:col-span-2" delay={0.07}>
          <Panel fullWidth surface="glass" title="Price History" seal={data.price_source === 'dex_feed' ? 'full sweep' : 'top-5 leaderboard'}>
            <PriceHistoryChart
              candles={data.locked ? undefined : { name: `token ${ticker}`, load: () => api.tokenCandles(ticker), volumeUnit: 'ELIX' }}
              colorMode="heatmap"
              data={chartData}
              defaultTimeframe={defaultTimeframe}
              onWindowChange={setChartWindow}
              events={chartEvents}
              showRangeFooter={false}
              valueDecimals={6}
            />
          </Panel>
        </Reveal>

        <Reveal delay={0.21}>
          <Panel title="Top Traders" seal="by elix volume">
            <VolumeTable
              nameHeader="Trader"
              rows={data.stats.top_traders.map((t) => ({
                name: t.trader,
                href: `/obsidian/player/${encodeURIComponent(t.trader)}`,
                trades: t.trades,
                elix_volume: t.elix_volume,
              }))}
            />
          </Panel>
        </Reveal>

        <Reveal delay={0.28}>
          <Panel title="Top Holders" seal="by balance">
            <HoldersTable holders={data.holders} />
          </Panel>
        </Reveal>

        <Reveal className="sm:col-span-2" delay={0.35}>
          <Panel fullWidth title="Trade Stats" seal={`${tradeStats.trade_counts.total} trades`}>
            <TimeframePills
              enabled={DEFAULT_ENABLED_TIMEFRAMES}
              isMobile={isMobile}
              onSelect={setTradeStatsWindow}
              selected={tradeStatsWindow}
            />
            <div className="grid grid-cols-2 gap-4 text-[13px] sm:grid-cols-4">
              <div>
                <div className="text-[10.5px] uppercase tracking-wider text-muted-foreground">Buys</div>
                <div className="font-mono text-primary">{tradeStats.trade_counts.buys}</div>
              </div>
              <div>
                <div className="text-[10.5px] uppercase tracking-wider text-muted-foreground">Sells</div>
                <div className="font-mono text-haze-400">{tradeStats.trade_counts.sells}</div>
              </div>
              <div>
                <div className="text-[10.5px] uppercase tracking-wider text-muted-foreground">Avg trade size</div>
                <div className="font-mono">{fmt(tradeStats.avg_trade_size_elix)} elix</div>
              </div>
              {data.stats.price_projection && (
                <div>
                  <div className="text-[10.5px] uppercase tracking-wider text-muted-foreground">Projected next</div>
                  <div className="font-mono">{fmt(data.stats.price_projection.projected_next, 6)}</div>
                </div>
              )}
            </div>
          </Panel>
        </Reveal>

        {detail && (
          <Reveal className="sm:col-span-2">
            <Panel fullWidth title="Latest Snapshot Detail" seal={detail.status ?? 'N/A'}>
              <StatLedger stats={detailStats} />
              {createdLabel && <p className="mt-3 text-center text-[11px] text-muted-foreground">Created {createdLabel}</p>}
            </Panel>
          </Reveal>
        )}

        {ownerData?.available && <OwnerActivity data={ownerData} ticker={ticker} />}

        <Reveal className="sm:col-span-2">
          <Panel
            fullWidth
            title={
              <>
                Recent Trades
                <LiveDot />
              </>
            }
          >
            <TradeFeed items={mergeFeed(data.recent_trades, [])} />
          </Panel>
        </Reveal>
      </MaybeLocked>
    </div>
  );
}

/** The token-detail panel grid, blurred behind a Pro CTA for a non-Pro
 * viewer (whose payload is already stripped server-side -- see
 * app.py's _free_token_view). The hero above stays fully visible. */
function MaybeLocked({ locked, children }: { locked: boolean; children: ReactNode }) {
  const grid = <div className="section grid grid-cols-1 gap-6 sm:grid-cols-2">{children}</div>;
  return locked ? <ProLock label="Pro required for full token detail">{grid}</ProLock> : grid;
}
