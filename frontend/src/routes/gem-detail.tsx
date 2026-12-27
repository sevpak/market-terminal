import { useMemo, useState, type ReactNode } from 'react';
import { useQuery } from '@tanstack/react-query';
import { useParams } from 'react-router-dom';
import { api } from '@/lib/api';
import { useDocumentTitle } from '@/lib/use-document-title';
import { useAuth } from '@/lib/use-auth';
import { useDefaultTimeframe } from '@/lib/use-settings';
import { fmt, pctLabel, timeAgo } from '@/lib/format';
import { heatmapGlow } from '@/lib/theme';
import { filterByWindow, windowShortLabel, windowedVolume } from '@/lib/timeframe';
import { Panel } from '@/components/panels/panel';
import { InstrumentHero } from '@/components/panels/instrument-hero';
import { HeroStatsRow } from '@/components/panels/hero-stats-row';
import { PriceGlowChart, type PriceGlowWindow } from '@/components/charts/price-glow-chart';
import type { ChartEvent } from '@/charts/event-markers';
import type { GemEvent } from '@/types/api';
import { Reveal } from '@/components/reveal';

const GEM_EVENT_KINDS: Record<GemEvent['kind'], ChartEvent['kind']> = {
  condition: 'gem-condition',
  'gem-premium': 'gem-premium',
  'gem-exit-cost': 'gem-exit-cost',
  'gem-reserve': 'gem-reserve',
};

const GEM_EVENT_LABELS: Record<GemEvent['kind'], string> = {
  condition: 'Condition change',
  'gem-premium': 'Premium change',
  'gem-exit-cost': 'Exit cost change',
  'gem-reserve': 'Reserve change',
};

function formatGemEventValue(value: string | number): string {
  return typeof value === 'number' ? fmt(value) : value;
}

function gemEventDetail(row: GemEvent): string {
  const from = formatGemEventValue(row.from);
  const to = formatGemEventValue(row.to);
  if (row.kind === 'condition') return `Condition: ${from} → ${to}`;
  if (row.kind === 'gem-reserve') {
    const field = row.field === 'reserve_gems' ? 'Reserve gems' : 'Reserve cash';
    return `${field}: ${from} → ${to}`;
  }
  return `${GEM_EVENT_LABELS[row.kind]}: ${from} → ${to}`;
}

/** One group of related stats in the Snapshot panel -- a bordered card,
 * reusing the same `rounded-2xl border border-white/10 bg-black/10 p-4`
 * treatment gem-structure-panels.tsx's per-gem cards already use, rather
 * than inventing a new pattern. */
function StatGroup({ title, children }: { title: string; children: ReactNode }) {
  return (
    <div className="rounded-2xl border border-white/10 bg-black/10 p-4">
      <div className="mb-3 font-mono text-[10px] uppercase tracking-wider text-muted-foreground">{title}</div>
      <div className="space-y-2.5">{children}</div>
    </div>
  );
}

/** One label/value row inside a StatGroup. Renders '-' for null/undefined
 * rather than a misleading 0, matching the rest of this page family. */
function GroupStat({ label, value }: { label: string; value: string | number | null }) {
  return (
    <div className="flex items-baseline justify-between gap-3">
      <span className="font-mono text-[11px] text-muted-foreground">{label}</span>
      <span className="truncate font-mono text-[13.5px] font-semibold tabular-nums text-foreground">
        {value === null ? '-' : value}
      </span>
    </div>
  );
}

// A fixed scale would either sit nearly flat (a gem that's always close to
// fair value) or clip off the edge (a real spike) -- picking the smallest
// of a few "nice" bounds that comfortably fits the current deviation avoids
// both. 1.25x headroom keeps the dot off the very edge of the track.
const GAUGE_RANGES_PCT = [8, 15, 25, 40, 60, 100];

function gaugeRangePct(deltaPct: number): number {
  const needed = Math.abs(deltaPct) * 1.25;
  return GAUGE_RANGES_PCT.find((range) => range >= needed) ?? GAUGE_RANGES_PCT[GAUGE_RANGES_PCT.length - 1];
}

/** How far the latest current price sits from fair value, as a small
 * horizontal gauge centered on fair value (not base price -- base is a
 * fixed floor these gems are routinely 4x+ above, so a bar anchored on it
 * would pin the dot in the same spot forever and show nothing). The
 * current-vs-fair spread is the genuinely dynamic distance: a few percent,
 * moving sweep to sweep. Renders nothing when either input is unavailable
 * -- a gauge with no dot would be more confusing than an absent one. */
function FairValueGauge({ current, fair }: { current: number | null; fair: number | null }) {
  if (current === null || fair === null || fair === 0) return null;
  const deltaPct = (current / fair - 1) * 100;
  const range = gaugeRangePct(deltaPct);
  const position = Math.max(4, Math.min(96, 50 + (deltaPct / range) * 50));
  return (
    <div className="mb-6 border-b border-white/10 pb-6">
      <div className="mb-4 flex items-baseline justify-between">
        <span className="font-mono text-[10px] uppercase tracking-wider text-muted-foreground">Current vs. Fair Value</span>
        <span className="font-mono text-[13px] font-semibold text-azure-500">{pctLabel(deltaPct)}</span>
      </div>
      <div className="relative h-11 px-1.5">
        <div
          className="relative h-[5px] rounded-full"
          style={{ background: 'linear-gradient(90deg, hsl(var(--azure-500) / .5), hsl(var(--obsidian-600)) 50%, hsl(var(--azure-500) / .5))' }}
        >
          <div className="absolute -top-[3px] left-1/2 h-[11px] w-px -translate-x-1/2 bg-white/25" />
          <div className="absolute top-1/2 -translate-x-1/2 -translate-y-1/2" style={{ left: `${position}%` }}>
            <div className="absolute bottom-[14px] left-1/2 -translate-x-1/2 whitespace-nowrap text-center">
              <div className="font-mono text-[9.5px] uppercase tracking-wider text-muted-foreground">Current</div>
              <div className="mt-0.5 font-mono text-[15px] font-semibold tabular-nums text-azure-500">{fmt(current)}</div>
            </div>
            <div
              className="h-3.5 w-3.5 rounded-full border-2 border-obsidian-950 bg-azure-500"
              style={{ boxShadow: '0 0 14px hsl(var(--azure-500) / 0.7)' }}
            />
          </div>
        </div>
      </div>
      <div className="mt-2 flex justify-between font-mono text-[10px] text-muted-foreground">
        <span>−{range}%</span>
        <span>
          Fair · <span className="text-foreground">{fmt(fair)}</span>
        </span>
        <span>+{range}%</span>
      </div>
    </div>
  );
}

/** Mirrors stock-detail.tsx's hero/chart structure exactly: InstrumentHero
 * + HeroStatsRow + PriceGlowChart, colorMode="heatmap". One fetch on
 * mount, no range param/refetch -- gem_price_history_for() returns
 * everything stored for this gem type in one call, and PriceGlowChart's
 * own timeframe pills slice it client-side (see
 * the internal design notes'
 * "Backend" section for why there's no server-side range filtering,
 * matching how stock-detail.tsx actually works). Gems-access-gated same as
 * GemOverview. */
export function GemDetail() {
  const { gemType = '' } = useParams();
  useDocumentTitle(gemType || null);
  const { hasGemAccess, isLoading: authLoading } = useAuth();
  const { data, isLoading, isError } = useQuery({
    queryKey: ['gem-detail', gemType],
    queryFn: () => api.adminGemDetail(gemType),
    enabled: hasGemAccess,
  });
  const gemEvents = useQuery({
    queryKey: ['gem-events', gemType],
    queryFn: () => api.adminGemEvents(gemType),
    enabled: hasGemAccess,
  });
  const defaultTimeframe = useDefaultTimeframe('ALL');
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

  // Volume follows the selected timeframe (like HIGH/LOW) -- same
  // reasoning as stock-detail.tsx's identical block.
  const volumeData = useMemo(() => {
    if (!data) return [];
    return data.history
      .map((p) => ({ date: new Date(p.timestamp), volume: p.volume }))
      .filter((p) => Number.isFinite(p.date.getTime()));
  }, [data]);

  const chartEvents = useMemo<ChartEvent[]>(() => {
    return (gemEvents.data ?? []).flatMap((row) => {
      const timestamp = new Date(row.fetched_at);
      if (!Number.isFinite(timestamp.getTime())) return [];
      return [{
        timestamp,
        kind: GEM_EVENT_KINDS[row.kind],
        label: `${GEM_EVENT_LABELS[row.kind]} · observed`,
        detail: gemEventDetail(row),
      }];
    });
  }, [gemEvents.data]);

  if (authLoading) return null;
  if (isError) {
    return <div className="py-16 text-center text-[13px] text-haze-400">Couldn't load this gem.</div>;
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
  ].filter((s): s is { label: string; value: string } => Boolean(s));

  return (
    <div>
      <Reveal>
        <InstrumentHero
          delta={pctLabel(chartWindow.pctChange)}
          deltaColor={momentum.color}
          digitColor="azure"
          eyebrow="Gem"
          title={gemType}
          meta={`${windowShortLabel(chartWindow)} window`}
          size="md"
          stretch={data.stats.price_zscore}
          value={data.latest.current_price}
        />
        <HeroStatsRow stats={heroStats} />
      </Reveal>

      <Reveal className="section" delay={0.07}>
        <Panel fullWidth surface="glass" title="Price History" seal={data.latest.condition ?? undefined}>
          <PriceGlowChart
            colorMode="heatmap"
            data={chartData}
            defaultTimeframe={defaultTimeframe}
            onWindowChange={setChartWindow}
            events={chartEvents}
            showRangeFooter={false}
          />
        </Panel>
      </Reveal>

      <Reveal className="section" delay={0.14}>
        <Panel
          description="Upstream's own latest reported figures for this gem, plus a fair-value gauge and an average-trade-size ratio derived from them. Premium/price ratio are upstream-computed against base price, not fair value, despite the name -- see Structure's Premium Position panel. Descriptive readouts of one sweep, not a trend or a signal."
          fullWidth
          seal="latest sweep"
          title="Snapshot"
        >
          {data.latest.description && (
            <p className="mb-4 border-b border-white/10 pb-4 text-[13px] text-muted-foreground">{data.latest.description}</p>
          )}
          <FairValueGauge current={data.latest.current_price} fair={data.latest.fair_value} />
          <div className="grid gap-4 sm:grid-cols-3">
            <StatGroup title="Exit & Ratio">
              <GroupStat label="Base price" value={fmt(data.latest.base_price)} />
              <GroupStat label="Premium / vs base" value={data.latest.premium_percent === null ? null : pctLabel(data.latest.premium_percent)} />
              <GroupStat label="Price ratio" value={fmt(data.latest.price_ratio, 4)} />
              <GroupStat label="Effective sell" value={fmt(data.latest.effective_sell_price)} />
              <GroupStat label="Sell bonus" value={data.latest.sell_bonus_percent === null ? null : pctLabel(data.latest.sell_bonus_percent)} />
            </StatGroup>
            <StatGroup title="Pool">
              <GroupStat label="Reserve cash" value={fmt(data.latest.reserve_cash)} />
              <GroupStat label="Reserve gems" value={fmt(data.latest.reserve_gems, 0)} />
            </StatGroup>
            <StatGroup title="Activity">
              <GroupStat label="24h volume" value={fmt(data.latest.volume_today)} />
              <GroupStat label="24h trades" value={data.latest.trades_today} />
              <GroupStat
                label="Avg trade size"
                value={data.latest.trades_today ? fmt((data.latest.volume_today ?? 0) / data.latest.trades_today) : null}
              />
              <GroupStat label="Processing time" value={data.latest.processing_time === null ? null : `${fmt(data.latest.processing_time, 0)} min`} />
            </StatGroup>
          </div>
          <div className="mt-4 border-t border-white/10 pt-3 font-mono text-[10px] uppercase tracking-wider text-muted-foreground">
            latest sweep · {timeAgo(data.latest.fetched_at)}
          </div>
        </Panel>
      </Reveal>
    </div>
  );
}
