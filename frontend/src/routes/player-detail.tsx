import { useEffect, useMemo, useState, type ReactNode } from 'react';
import { useQuery } from '@tanstack/react-query';
import { useLocation, useParams } from 'react-router-dom';
import { User } from 'lucide-react';
import { api, LIVE_REFETCH_MS } from '@/lib/api';
import { useDocumentTitle } from '@/lib/use-document-title';
import { useDefaultTimeframe } from '@/lib/use-settings';
import { fmt, pctLabel } from '@/lib/format';
import { heatmapGlow } from '@/lib/theme';
import { windowShortLabel } from '@/lib/timeframe';
import { Panel } from '@/components/panels/panel';
import { VolumeTable } from '@/components/panels/volume-table';
import { EntityLink } from '@/components/panels/entity-link';
import { TradeFeed, mergeFeed } from '@/components/panels/trade-feed';
import { InstrumentHero } from '@/components/panels/instrument-hero';
import { PriceGlowChart, type PriceGlowWindow } from '@/components/charts/price-glow-chart';
import { Reveal } from '@/components/reveal';
import { LiveDot } from '@/components/live-dot';
import { ProLock } from '@/components/panels/pro-lock';
import { StarToggle } from '@/components/panels/star-toggle';
import type { RealizedPnlSummary } from '@/types/api';

const dateFmt = new Intl.DateTimeFormat('en-US', { month: 'short', day: 'numeric', year: 'numeric' });

export function PlayerDetail() {
  const { username = '' } = useParams();
  useDocumentTitle(username || null);
  const { data, isLoading, isError, dataUpdatedAt } = useQuery({
    queryKey: ['player-full', username],
    queryFn: () => api.playerFull(username),
    refetchInterval: LIVE_REFETCH_MS,
  });
  // Elix Flow only reflects trades since this project started polling --
  // there's no historical backfill from before collection began, so a
  // player's real lifetime in/out could be larger than what's shown here
  // (see issue #158). staleTime: Infinity matches Footer's own use of the
  // same endpoint -- this value only grows monotonically further into the
  // past and never needs refetching mid-session.
  const { data: meta } = useQuery({ queryKey: ['meta'], queryFn: api.meta, staleTime: Infinity });
  // Populated by PriceGlowChart's onWindowChange (mirrors Dashboard/Token
  // Detail) so the hero's delta/meta always match whichever timeframe tab
  // is selected in the portfolio chart below. Timeframe comes from the
  // user's saved setting (falling back to 7D), matching the
  // `defaultTimeframe` prop passed to PriceGlowChart below. Stays at this
  // default for a `data.live` player, since that case never mounts the chart at all
  // (see the `!data.live` gate below) -- harmless, since the hero hides
  // its delta pill entirely in that case anyway.
  const defaultTimeframe = useDefaultTimeframe();
  const [chartWindow, setChartWindow] = useState<PriceGlowWindow>(() => ({
    kind: 'preset',
    timeframe: defaultTimeframe,
    pctChange: null,
  }));
  // Memoized on `data` for the same reason Dashboard's and Token Detail's
  // own `chartData` are -- an unmemoized array here would get a fresh
  // reference every render, and PriceGlowChart's onWindowChange effect
  // (which depends on this array's identity) would fire every render,
  // calling `setChartWindow` and re-rendering this component in an
  // infinite loop. See token-detail.tsx's own comment for how that
  // manifested there (the whole page, including nav clicks, froze).
  const chartData = useMemo(
    () => (data ? data.portfolio_history.map((p) => ({ date: new Date(p.fetched_at), value: p.portfolio_elix ?? 0 })) : []),
    [data],
  );

  if (isError) {
    return <div className="py-16 text-center text-[13px] text-muted-foreground">player not found</div>;
  }

  if (isLoading || !data) {
    return <div className="py-16 text-center text-[13px] text-muted-foreground">loading…</div>;
  }

  const momentum = heatmapGlow(data.live ? data.stats.portfolio_pct_change : chartWindow.pctChange);

  return (
    <div>
      <Reveal>
        <div className="relative">
          <div className="absolute right-0 top-0">
            <StarToggle entityRef={data.username} kind="player" />
          </div>
          <InstrumentHero
            delta={data.live ? undefined : pctLabel(chartWindow.pctChange)}
            deltaColor={momentum.color}
            eyebrow="Player"
            title={username}
            icon={<User aria-hidden="true" className="h-3 w-3" />}
            lastTickAt={dataUpdatedAt}
            meta={data.live ? 'live snapshot' : `${windowShortLabel(chartWindow)} window`}
            size="md"
            stretch={data.stats.portfolio_zscore}
            unit="ELIX"
            value={data.current.portfolio_elix}
          />
        </div>
      </Reveal>

      {data.past_usernames?.length ? (
        <div className="mt-1 text-[11px] text-muted-foreground">
          formerly {data.past_usernames.join(', ')}
        </div>
      ) : null}

      <MaybeLocked locked={data.locked}>
        {!data.live && (
          <Reveal className="sm:col-span-2" delay={0.07}>
            <Panel fullWidth surface="glass" title="Portfolio History" seal="elix value">
              <PriceGlowChart colorMode="heatmap" data={chartData} defaultTimeframe={defaultTimeframe} onWindowChange={setChartWindow} />
            </Panel>
          </Reveal>
        )}

        <Reveal delay={0.14}>
          <Panel title="Current Holdings" seal="by value">
            {data.holdings.length ? (
              // `max-h-[380px] overflow-y-auto` caps how tall this table can
              // grow -- without it, a player holding many different coins
              // made this panel very tall, and since Panel's `h-full` makes
              // its grid-row sibling (Elix Flow) visibly stretch to match
              // (a deliberate fix for issue #158's opposite problem: a
              // short panel leaving a blank gap next to a tall one), an
              // unbounded Holdings table meant Elix Flow ballooned into a
              // mostly-empty card too (issue #192). Capping the table's own
              // height keeps both panels' heights reasonable regardless of
              // how many tokens a player holds.
              <div className="max-h-[380px] overflow-auto">
                <table className="w-full border-collapse text-[13px]">
                  <thead>
                    <tr>
                      {['Ticker', 'Balance', 'Price', 'Value (elix)'].map((h) => (
                        <th key={h} className="border-b border-white/10 pb-2 pr-2 text-left text-[10.5px] font-medium uppercase tracking-wider text-muted-foreground">
                          {h}
                        </th>
                      ))}
                    </tr>
                  </thead>
                  <tbody>
                    {data.holdings.map((h) => (
                      <tr key={h.ticker}>
                        <td className="border-b border-white/10 py-2.5 pr-2 last:border-b-0">
                          <EntityLink to={`/obsidian/token/${encodeURIComponent(h.ticker)}`}>{h.ticker}</EntityLink>
                        </td>
                        <td className="border-b border-white/10 py-2.5 pr-2 font-mono text-[12.5px]">{fmt(h.balance)}</td>
                        <td className="border-b border-white/10 py-2.5 pr-2 font-mono text-[12.5px]">{fmt(h.price, 6)}</td>
                        <td className="border-b border-white/10 py-2.5 font-mono text-[12.5px] text-primary">{fmt(h.value_elix)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            ) : (
              <div className="py-5 text-center text-[13px] text-muted-foreground">no holdings</div>
            )}
          </Panel>
        </Reveal>

        <Reveal delay={0.21}>
          <Panel title="Elix Flow" seal={`${data.stats.trade_counts.dex} dex · ${data.stats.trade_counts.elix} elix`}>
            <div className="grid grid-cols-3 gap-4 text-[13px]">
              <div>
                <div className="text-[10.5px] uppercase tracking-wider text-muted-foreground">In</div>
                <div className="font-mono text-primary">{fmt(data.stats.elix_in)}</div>
              </div>
              <div>
                <div className="text-[10.5px] uppercase tracking-wider text-muted-foreground">Out</div>
                <div className="font-mono text-haze-400">{fmt(data.stats.elix_out)}</div>
              </div>
              <div>
                <div className="text-[10.5px] uppercase tracking-wider text-muted-foreground">Net</div>
                <div className="font-mono text-primary">{fmt(data.stats.net_elix_flow)}</div>
              </div>
            </div>
            {meta?.data_since && (
              <p className="mt-3 text-center text-[11px] text-muted-foreground">
                Since {dateFmt.format(new Date(meta.data_since))}. No data before collection began
              </p>
            )}
          </Panel>
        </Reveal>

        {data.realized_pnl && <RealizedPnlPanel pnl={data.realized_pnl} />}

        <ElixNamesPanel username={username} />

        <Reveal className="sm:col-span-2">
          <Panel fullWidth title="Favorite Tokens" seal="by volume traded">
            <VolumeTable
              nameHeader="Ticker"
              rows={data.stats.favorite_tokens.map((t) => ({
                name: t.ticker,
                href: `/obsidian/token/${encodeURIComponent(t.ticker)}`,
                trades: t.trades,
                elix_volume: t.elix_volume,
              }))}
            />
          </Panel>
        </Reveal>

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
            <TradeFeed items={mergeFeed(data.recent_dex_trades, data.recent_elix_trades)} />
          </Panel>
        </Reveal>
      </MaybeLocked>
    </div>
  );
}

/** Average-cost realized P&L over this player's dex trades since collection
 * began (see obsidian_traders.py / the /obsidian/traders leaderboard).
 * Coverage is shown because sells of pre-collection holdings realize nothing. */
function RealizedPnlPanel({ pnl }: { pnl: RealizedPnlSummary }) {
  const color = heatmapGlow(pnl.realized_pnl_elix).color;
  const stats: [string, ReactNode][] = [
    ['Win rate', pnl.win_rate_pct === null ? 'N/A' : `${pnl.win_rate_pct.toFixed(0)}%`],
    ['Coverage', pnl.basis_coverage_pct === null ? 'N/A' : `${pnl.basis_coverage_pct.toFixed(0)}%`],
    ['Best', pnl.best_token?.ticker ?? '—'],
    ['Worst', pnl.worst_token?.ticker ?? '—'],
  ];
  return (
    <Reveal className="sm:col-span-2">
      <Panel fullWidth title="Realized P&L" seal={`${pnl.closing_sells} closing sells · average cost`}>
        <div className="grid grid-cols-2 gap-4 text-[13px] sm:grid-cols-5">
          <div>
            <div className="text-[10.5px] uppercase tracking-wider text-muted-foreground">Realized</div>
            <div className="font-mono font-semibold" style={{ color }}>
              {pnl.realized_pnl_elix > 0 ? '+' : ''}{fmt(pnl.realized_pnl_elix)}
            </div>
          </div>
          {stats.map(([label, value]) => (
            <div key={label}>
              <div className="text-[10.5px] uppercase tracking-wider text-muted-foreground">{label}</div>
              <div className="font-mono text-foreground">{value}</div>
            </div>
          ))}
        </div>
        <p className="mt-3 text-center text-[11px] text-muted-foreground">
          Only sells with a tracked cost basis count; {fmt(pnl.unmatched_sell_elix)} ELIX of sells predate tracking.
        </p>
      </Panel>
    </Reveal>
  );
}

/** This player's known .elix names: names upstream files under their primary name. Pro-only
 * (like the Network board's Player column); hidden when we know none. */
function ElixNamesPanel({ username }: { username: string }) {
  const { data } = useQuery({ queryKey: ['player-names', username], queryFn: () => api.playerNames(username) });
  const { hash } = useLocation();
  const shown = !!data && !data.locked && !!data.primary_name && data.names.length > 0;
  useEffect(() => {
    // Arriving from the Network board's #names link: the panel mounts after its fetch, so scroll then.
    if (shown && hash === '#names') document.getElementById('names')?.scrollIntoView({ block: 'start' });
  }, [shown, hash]);
  if (!shown || !data || data.locked || !data.primary_name || data.names.length === 0) return null;
  return (
    <Reveal className="sm:col-span-2">
      <div id="names" className="scroll-mt-28">
        <Panel fullWidth title=".elix names" seal={`${data.names.length} found · owner ${data.primary_name}`}>
          <div className="flex flex-wrap gap-1.5">
            {data.names.map((n) => (
              <span className="rounded-[5px] border border-white/15 px-2 py-1 font-mono text-[12.5px]" key={n.name}>
                {n.name}.elix
                {n.listing_price_elix != null && <span className="ml-1.5 text-muted-foreground">for sale {fmt(n.listing_price_elix)}</span>}
              </span>
            ))}
          </div>
          <p className="mt-4 text-[12.5px] leading-relaxed text-dust-500">
            Names we&apos;ve found filed under {data.primary_name}. names.elix doesn&apos;t publish a full list, so this
            can be short of everything they hold. A name sold or given away drops off within about a minute of the sale
            showing up; after a change of primary name, the list catches up within about an hour.
          </p>
        </Panel>
      </div>
    </Reveal>
  );
}

/** The player-detail panel grid, blurred behind a Pro CTA for a non-Pro
 * viewer (whose payload is already stripped server-side -- see
 * app.py's _free_player_view). The hero above stays fully visible. */
function MaybeLocked({ locked, children }: { locked: boolean; children: ReactNode }) {
  const grid = <div className="section grid grid-cols-1 gap-6 sm:grid-cols-2">{children}</div>;
  return locked ? <ProLock label="Pro required for full profile">{grid}</ProLock> : grid;
}
