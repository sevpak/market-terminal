import { useEffect, useMemo, useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { api, LIVE_REFETCH_MS } from '@/lib/api';
import { useDocumentTitle } from '@/lib/use-document-title';
import { useAuth } from '@/lib/use-auth';
import { useDefaultTimeframe } from '@/lib/use-settings';
import { fmt, pctLabel } from '@/lib/format';
import { greetingFor } from '@/lib/greeting';
import { heatmapGlow } from '@/lib/theme';
import { filterByWindow, windowShortLabel } from '@/lib/timeframe';
import { GemCard } from '@/components/panels/gem-card';
import { GemMark } from '@/components/marks';
import { InstrumentHero } from '@/components/panels/instrument-hero';
import { HeroStatsRow } from '@/components/panels/hero-stats-row';
import { Panel } from '@/components/panels/panel';
import { PriceGlowChart, type PriceGlowWindow } from '@/components/charts/price-glow-chart';
import { ShimmeringText } from '@/components/shimmering-text';
import { Reveal } from '@/components/reveal';

/** Gems-access-gated Gem Market overview -- an InstrumentHero (an
 * equal-weighted price index across all 3 gem types, base 100 -- swapped
 * from total reserve cash because reserve cash tracks AMM pool *size*
 * more than actual price movement, see gem_index_history's docstring in
 * db.py) + a PriceGlowChart of that same price_index series (issue #260
 * -- an earlier version of this page deliberately skipped a chart here
 * since 3 gems' worth of history was thin, but the aggregate index series
 * is worth showing even when each gem's own detail page already has its
 * own price chart), above a grid of GemCards, one per
 * gem type (Diamond, Emerald, Sapphire). No table/heatmap grid like
 * StockOverview: at 3 entries that still wouldn't earn its keep the way
 * it does for stocks' 21 tickers. Hero delta/meta track the chart's own
 * selected timeframe (via onWindowChange), same pattern as
 * stock-overview.tsx/gem-detail.tsx -- defaultTimeframe="ALL" matches
 * gem-detail.tsx's own choice, since gem history overall is still thin.
 * Guards client-side on the effective Gems grant same as stock-overview.tsx,
 * so a user without page access never sees a flash of content before being
 * redirected. */
export function GemOverview() {
  useDocumentTitle('Gem Market');
  const { hasGemAccess, isLoading, isLoggedIn, displayName } = useAuth();
  // Same one-shot-shimmer greeting as Dashboard/StockOverview (issue #230).
  const [greetingSettled, setGreetingSettled] = useState(false);
  useEffect(() => {
    const id = setTimeout(() => setGreetingSettled(true), 1400);
    return () => clearTimeout(id);
  }, []);
  const gems = useQuery({ queryKey: ['admin-gems'], queryFn: api.adminGems, enabled: hasGemAccess, refetchInterval: LIVE_REFETCH_MS });
  const index = useQuery({
    queryKey: ['admin-gems-index'],
    queryFn: api.adminGemsIndex,
    enabled: hasGemAccess,
    refetchInterval: LIVE_REFETCH_MS,
  });
  const defaultTimeframe = useDefaultTimeframe('ALL');
  const [chartWindow, setChartWindow] = useState<PriceGlowWindow>(() => ({
    kind: 'preset',
    timeframe: defaultTimeframe,
    pctChange: null,
  }));

  // Memoized -- an unmemoized array here causes a confirmed-live infinite
  // re-render loop via PriceGlowChart's onWindowChange (docs/frontend-design-notes.md).
  const indexPoints = useMemo(
    () => (index.data ?? []).map((p) => ({ date: new Date(p.fetched_at), value: p.price_index ?? 0 })),
    [index.data],
  );
  const momentum = heatmapGlow(chartWindow.pctChange);
  const visibleIndex = filterByWindow(indexPoints, chartWindow).map((p) => p.value);

  const latestGems = gems.data ?? [];
  const heroValue = index.data?.length ? index.data[index.data.length - 1].price_index : null;
  const totalVolume = latestGems.reduce((sum, g) => sum + (g.volume_today ?? 0), 0);
  const heroStats = [
    visibleIndex.length > 0 && { label: `${windowShortLabel(chartWindow)} HIGH`, value: fmt(Math.max(...visibleIndex)) },
    visibleIndex.length > 0 && { label: `${windowShortLabel(chartWindow)} LOW`, value: fmt(Math.min(...visibleIndex)) },
    totalVolume > 0 && { label: '24H VOL', value: fmt(totalVolume) },
  ].filter((s): s is { label: string; value: string } => Boolean(s));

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
        {/* Matches Dashboard/Stock Overview's hero layout (framed field +
         * full-bleed watermark, HeroStatsRow stacked below) -- see
         * stock-overview.tsx's identical comment for why the old
         * side-by-side mini-hero couldn't carry the framed treatment. */}
        <InstrumentHero
          decimals={2}
          delta={pctLabel(chartWindow.pctChange)}
          deltaColor={momentum.color}
          digitColor="azure"
          eyebrow="Gem Market · Price Index"
          lastTickAt={index.dataUpdatedAt}
          meta={`${windowShortLabel(chartWindow)} window`}
          value={heroValue}
          watermark="GEMEX"
          watermarkStretch={1.12}
          watermarkTracking="0.01em"
        />
        <HeroStatsRow stats={heroStats} />
        <p className="eyebrow mb-8 mt-2 text-center">Diamond · Emerald · Sapphire</p>
      </Reveal>

      <Reveal className="section" delay={0.07}>
        <Panel fullWidth mark={<GemMark className="h-[26px] w-[26px]" />} seal="equal-weighted, base 100" surface="glass" title="Price Index History">
          <PriceGlowChart
            colorMode="heatmap"
            data={indexPoints}
            defaultTimeframe={defaultTimeframe}
            onWindowChange={setChartWindow}
            showRangeFooter={false}
          />
        </Panel>
      </Reveal>

      <Reveal className="section grid grid-cols-1 gap-6 sm:grid-cols-3" delay={0.14}>
        {gems.isError ? (
          <div className="py-5 text-center text-[13px] text-haze-400 sm:col-span-3">
            Couldn't load gem prices. Try refreshing.
          </div>
        ) : gems.isLoading ? (
          <div className="py-5 text-center text-[13px] text-muted-foreground sm:col-span-3">loading…</div>
        ) : gems.data && gems.data.length > 0 ? (
          gems.data.map((gem) => <GemCard gem={gem} key={gem.gem_type} />)
        ) : (
          <div className="py-5 text-center text-[13px] text-muted-foreground sm:col-span-3">no data yet</div>
        )}
      </Reveal>
    </div>
  );
}
