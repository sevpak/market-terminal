import { useMemo, useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { useParams } from 'react-router-dom';
import { LineChart } from 'lucide-react';
import { api } from '@/lib/api';
import { useDocumentTitle } from '@/lib/use-document-title';
import { useAuth } from '@/lib/use-auth';
import { useDefaultTimeframe } from '@/lib/use-settings';
import { fmt, pctLabel, timeAgo } from '@/lib/format';
import { heatmapGlow } from '@/lib/theme';
import { filterByWindow, windowShortLabel, windowedVolume } from '@/lib/timeframe';
import { Panel } from '@/components/panels/panel';
import { EarningsHistory } from '@/components/panels/earnings-history';
import { MarketImpactCalc } from '@/components/panels/market-impact-calc';
import { InstrumentHero } from '@/components/panels/instrument-hero';
import { HeroStatsRow } from '@/components/panels/hero-stats-row';
import type { PriceGlowWindow } from '@/components/charts/price-glow-chart';
import { PriceHistoryChart } from '@/components/charts/price-history-chart';
import { PlayersInstitutionsChart } from '@/components/charts/players-institutions-chart';
import type { FlowPoint } from '@/components/charts/players-institutions-utils';
import { ProLock } from '@/components/panels/pro-lock';
import type { ChartEvent } from '@/charts/event-markers';
import type { EarningsReport, StockAnomalyHistoryPoint, WhaleTrade } from '@/types/api';
import { Reveal } from '@/components/reveal';

function validDate(value: string | null | undefined): Date | null {
  if (!value) return null;
  const date = new Date(value);
  return Number.isFinite(date.getTime()) ? date : null;
}

function earningsDetail(row: EarningsReport): string {
  const metrics = [
    row.revenue != null && `Revenue ${fmt(row.revenue)}${row.revenue_previous != null ? ` vs ${fmt(row.revenue_previous)} prior` : ''}`,
    row.earnings != null && `Earnings ${fmt(row.earnings)}${row.earnings_previous != null ? ` vs ${fmt(row.earnings_previous)} prior` : ''}`,
    row.eps != null && `EPS ${fmt(row.eps, 4)}${row.eps_previous != null ? ` vs ${fmt(row.eps_previous, 4)} prior` : ''}`,
  ].filter((value): value is string => Boolean(value));
  return metrics.join(' · ') || 'Observed earnings release';
}

function whaleHref(trade: WhaleTrade): string | undefined {
  const at = validDate(trade.at);
  if (!at) return undefined;
  const params = new URLSearchParams({
    symbol: trade.symbol,
    since: new Date(at.getTime() - 1000).toISOString(),
    until: new Date(at.getTime() + 1000).toISOString(),
  });
  return `/stocks/feed?${params.toString()}`;
}

/** Mirrors TokenDetail's hero/chart structure (InstrumentHero +
 * HeroStatsRow + PriceGlowChart, colorMode="heatmap"), simplified: no
 * trade feed / holders / top-traders panels, since none of that data
 * exists for stocks in this phase (portfolio/PnL/trading are still out
 * of scope -- see the internal design notes).
 * Stocks-access-gated same as StockOverview. */
export function StockDetail() {
  const { symbol = '' } = useParams();
  useDocumentTitle(symbol || null);
  const { hasStockAccess, isLoading: authLoading } = useAuth();
  const { data, isLoading, isError } = useQuery({
    queryKey: ['stock-detail', symbol],
    queryFn: () => api.adminStockDetail(symbol),
    enabled: hasStockAccess,
  });
  const earnings = useQuery({
    queryKey: ['stock-earnings-history', symbol],
    queryFn: () => api.adminStockEarningsHistory(symbol),
    enabled: hasStockAccess,
  });
  const whaleTrades = useQuery({
    queryKey: ['stock-whale-trades-history', symbol],
    queryFn: () => api.adminStockWhaleTradesHistory(symbol),
    enabled: hasStockAccess,
  });
  const anomalies = useQuery({
    queryKey: ['stock-anomaly-history', symbol],
    queryFn: () => api.adminStockAnomalyHistory(symbol),
    enabled: hasStockAccess,
  });
  const hourlyFlow = useQuery({
    queryKey: ['stock-hourly-flow', symbol],
    queryFn: () => api.adminStockHourlyFlow(symbol),
    enabled: hasStockAccess,
  });
  const defaultTimeframe = useDefaultTimeframe();
  const [chartWindow, setChartWindow] = useState<PriceGlowWindow>(() => ({
    kind: 'preset',
    timeframe: defaultTimeframe,
    pctChange: null,
  }));

  // Memoized -- an unmemoized array here causes a confirmed-live
  // infinite re-render loop via PriceGlowChart's onWindowChange (see
  // token-detail.tsx's identical comment for the full mechanism).
  const chartData = useMemo(() => {
    if (!data) return [];
    return data.history
      .map((p) => ({ date: new Date(p.timestamp), value: p.price ?? 0 }))
      .filter((p) => Number.isFinite(p.date.getTime()));
  }, [data]);

  // Volume follows the selected timeframe (like HIGH/LOW), reconstructed
  // from the same resetting-counter history windowedVolume expects --
  // separate from chartData since PriceGlowChart's own `data` prop only
  // wants {date, value}.
  const volumeData = useMemo(() => {
    if (!data) return [];
    return data.history
      .map((p) => ({ date: new Date(p.timestamp), volume: p.volume }))
      .filter((p) => Number.isFinite(p.date.getTime()));
  }, [data]);

  const flowPoints = useMemo<FlowPoint[]>(
    () =>
      (hourlyFlow.data?.bars ?? [])
        .map((b) => ({ date: new Date(b.period_start), value: 0, player: b.player_net, institutional: b.institutional_net }))
        .filter((p) => Number.isFinite(p.date.getTime())),
    [hourlyFlow.data],
  );
  // Follows the price chart's selected window, like the hero HIGH/LOW.
  const visibleFlow = useMemo(() => filterByWindow(flowPoints, chartWindow), [flowPoints, chartWindow]);

  const chartEvents = useMemo<ChartEvent[]>(() => {
    const result: ChartEvent[] = [];
    for (const row of earnings.data ?? []) {
      const timestamp = validDate(row.released_at);
      if (!timestamp) continue;
      result.push({
        timestamp,
        kind: 'earnings',
        label: `${row.period_label ?? 'Earnings'} release · observed`,
        detail: earningsDetail(row),
        href: '#earnings-history',
      });
    }

    for (const trade of whaleTrades.data ?? []) {
      const timestamp = validDate(trade.at);
      if (!timestamp) continue;
      result.push({
        timestamp,
        kind: 'whale-trade',
        label: `Whale${trade.direction ? ` ${trade.direction}` : ''} trade · observed`,
        detail: `$${fmt(trade.notional)} notional · ${trade.price_impact != null ? `${(trade.price_impact * 100).toFixed(2)}% impact` : 'impact unknown'}`,
        dataQuality: "Among this ticker's own biggest trades by price impact, ever recorded.",
        href: whaleHref(trade),
      });
    }

    for (const row of (anomalies.data ?? []) as StockAnomalyHistoryPoint[]) {
      const timestamp = validDate(`${row.date}T00:00:00Z`);
      if (!timestamp) continue;
      result.push({
        timestamp,
        kind: 'anomaly',
        label: 'Price anomaly · observed',
        detail: `Return ${pctLabel(row.latest_return * 100)} · z-score ${row.z_score.toFixed(2)}`,
      });
    }

    return result.sort((left, right) => left.timestamp.getTime() - right.timestamp.getTime());
  }, [anomalies.data, earnings.data, symbol, whaleTrades.data]);

  if (authLoading) return null;
  if (isError) {
    return <div className="py-16 text-center text-[13px] text-haze-400">Couldn't load this stock.</div>;
  }
  if (isLoading || !data) {
    return <div className="py-16 text-center text-[13px] text-muted-foreground">loading…</div>;
  }

  const momentum = heatmapGlow(chartWindow.pctChange);
  const visiblePrices = filterByWindow(chartData, chartWindow).map((p) => p.value);
  const windowVolume = windowedVolume(volumeData, chartWindow);
  const heroStats = [
    visiblePrices.length > 0 && { label: `${windowShortLabel(chartWindow)} HIGH`, value: fmt(Math.max(...visiblePrices)) },
    visiblePrices.length > 0 && { label: `${windowShortLabel(chartWindow)} LOW`, value: fmt(Math.min(...visiblePrices)) },
    windowVolume != null && { label: `${windowShortLabel(chartWindow)} VOL`, value: fmt(windowVolume, 0) },
    data.latest.spread != null && { label: 'QUOTED SPREAD', value: `${fmt(data.latest.spread, 2)}% · ${timeAgo(data.latest.fetched_at)}` },
  ].filter((s): s is { label: string; value: string } => Boolean(s));

  return (
    <div>
      <Reveal>
        <InstrumentHero
          delta={pctLabel(chartWindow.pctChange)}
          deltaColor={momentum.color}
          digitColor="ember"
          eyebrow="Stock"
          title={symbol}
          icon={<LineChart aria-hidden="true" className="h-3 w-3" />}
          meta={`${windowShortLabel(chartWindow)} window`}
          size="md"
          stretch={data.stats.price_zscore}
          value={data.latest.price}
        />
        <HeroStatsRow stats={heroStats} />
      </Reveal>

      <div className="section grid grid-cols-1 gap-6 sm:grid-cols-2">
        <Reveal className="sm:col-span-2" delay={0.07}>
          <Panel fullWidth surface="glass" title="Price History" seal={data.latest.sector ?? undefined}>
            <PriceHistoryChart
              candles={{ name: symbol, load: () => api.adminStockCandles(symbol), dailyBox: true }}
              colorMode="heatmap"
              data={chartData}
              defaultTimeframe={defaultTimeframe}
              onWindowChange={setChartWindow}
              events={chartEvents}
              showRangeFooter={false}
              valueLabel="$"
            />
          </Panel>
        </Reveal>

        <Reveal className="sm:col-span-2" delay={0.09}>
          <Panel
            description="The game's own reported net buying minus selling (cash) for this ticker, per hour, split into real players and institutional (AI) traders. Each row has its own scale -- institutional flow is typically far larger. Long windows are summed into 4h or daily buckets."
            fullWidth
            seal={`game-reported, hourly · ${windowShortLabel(chartWindow)}`}
            title="Players vs institutions"
          >
            {hourlyFlow.isError ? (
              <div className="py-5 text-center text-[13px] text-haze-400">Couldn't load hourly flow. Try refreshing.</div>
            ) : hourlyFlow.isLoading ? (
              <div className="py-5 text-center text-[13px] text-muted-foreground">loading…</div>
            ) : (
              <>
                <PlayersInstitutionsChart points={visibleFlow} />
                {hourlyFlow.data?.locked && (
                  <div className="mt-4">
                    <ProLock label="Full hourly history is Pro">
                      <div className="h-32 rounded bg-white/5" />
                    </ProLock>
                  </div>
                )}
              </>
            )}
          </Panel>
        </Reveal>

        <Reveal className="sm:col-span-2" delay={0.1}>
          <Panel
            description="Estimate the price impact of an order in this ticker, from the fitted impact law (move ≈ your share of the float)."
            fullWidth
            title="Market Impact"
          >
            <MarketImpactCalc shares={data.latest.outstanding_shares} />
          </Panel>
        </Reveal>

        <Reveal className="sm:col-span-2" delay={0.14}>
          <Panel
            description="Past earnings reports for this ticker, including whether results beat or missed expectations (the 'surprise' %) -- a driver of price moves independent of day-to-day trading. 'Surprise' here means growth versus the prior period, not a beat or miss against analyst consensus."
            fullWidth
            id="earnings-history"
            title="Earnings History"
          >
            {earnings.isError ? (
              <div className="py-5 text-center text-[13px] text-haze-400">Couldn't load earnings history.</div>
            ) : (
              <EarningsHistory rows={earnings.data ?? []} />
            )}
          </Panel>
        </Reveal>
      </div>
    </div>
  );
}
