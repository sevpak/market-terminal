import { useMemo } from 'react';
import { useQuery } from '@tanstack/react-query';
import { api } from '@/lib/api';
import { useAuth } from '@/lib/use-auth';
import { useDocumentTitle } from '@/lib/use-document-title';
import { Panel } from '@/components/panels/panel';
import { PageIntro } from '@/components/panels/page-intro';
import { OrderFlow } from '@/components/charts/order-flow';
import { WhaleTrades } from '@/components/charts/whale-trades';
import { ShortInterest } from '@/components/charts/short-interest';
import { StockDataQualityNote } from '@/components/panels/stock-data-quality';
import { Reveal } from '@/components/reveal';
import { EntityLink } from '@/components/panels/entity-link';
import { ProLock } from '@/components/panels/pro-lock';
import { PlayersInstitutionsChart } from '@/components/charts/players-institutions-chart';
import { signedCash, type FlowPoint } from '@/components/charts/players-institutions-utils';
import type { StockFlowSplit } from '@/types/api';

function Signed({ v }: { v: number | null }) {
  return <span className={v == null || v === 0 ? 'text-muted-foreground' : 'text-foreground'}>{signedCash(v)}</span>;
}

function SymbolLink({ symbol }: { symbol: string }) {
  return (
    <EntityLink accent="ember" to={`/stocks/${encodeURIComponent(symbol)}`}>
      {symbol}
    </EntityLink>
  );
}

function SplitTable({ data }: { data: StockFlowSplit }) {
  if (!data.by_symbol.length) {
    return <div className="py-5 text-center text-[13px] text-muted-foreground">no hourly bars yet</div>;
  }
  const lock = (v: number | null) => (data.locked ? <span className="text-muted-foreground">Pro</span> : <Signed v={v} />);
  return (
    <>
      <div className="overflow-x-auto">
        <table className="panel-table w-full">
          <thead>
            <tr>
              <th>Symbol</th>
              <th>Players 24h</th>
              <th>Institutions 24h</th>
              <th>Players 7d</th>
              <th>Institutions 7d</th>
            </tr>
          </thead>
          <tbody>
            {data.by_symbol.map((r) => (
              <tr key={r.symbol}>
                <td><SymbolLink symbol={r.symbol} /></td>
                <td><Signed v={r.player_net_24h} /></td>
                <td><Signed v={r.institutional_net_24h} /></td>
                <td>{lock(r.player_net_7d)}</td>
                <td>{lock(r.institutional_net_7d)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {data.locked && (
        <div className="mt-4">
          <ProLock label="7-day nets are Pro">
            <div className="h-28 rounded bg-white/5" />
          </ProLock>
        </div>
      )}
    </>
  );
}

/** Tiny diverging bar around a centre zero; `max` is shared per table so
 * game and tape bars are directly comparable. */
function MiniBar({ v, max }: { v: number | null; max: number }) {
  const w = v == null || max <= 0 ? 0 : (Math.abs(v) / max) * 50;
  return (
    <span className="relative inline-block h-1.5 w-16 rounded-full bg-white/5 align-middle sm:w-20">
      <span className="absolute inset-y-0 left-1/2 w-px bg-white/20" />
      <span
        className="absolute inset-y-0 rounded-full"
        style={{ background: 'hsl(var(--mode-accent))', width: `${w}%`, left: v != null && v < 0 ? `${50 - w}%` : '50%' }}
      />
    </span>
  );
}

function spanLabel(iso: string | null): string {
  return iso ? new Date(iso).toLocaleString(undefined, { month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit' }) : '?';
}

function Comparison({ data }: { data: StockFlowSplit }) {
  const { rows, since, until } = data.comparison;
  if (data.locked) {
    return (
      <ProLock label="Game vs tape comparison is Pro">
        {Array.from({ length: 5 }).map((_, i) => (
          <div key={i} className="border-b border-white/5 py-4">
            <div className="h-4 w-full rounded bg-white/5" />
          </div>
        ))}
      </ProLock>
    );
  }
  if (!rows.length) {
    return <div className="py-5 text-center text-[13px] text-muted-foreground">no overlapping game and tape data yet</div>;
  }
  const max = Math.max(0, ...rows.flatMap((r) => [Math.abs(r.game_player_net ?? 0), Math.abs(r.tape_player_net)]));
  return (
    <>
      <div className="overflow-x-auto">
        <table className="panel-table w-full">
          <thead>
            <tr>
              <th>Symbol</th>
              <th>Game player net</th>
              <th>Tape player net</th>
              <th>Tape trades</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((r) => (
              <tr key={r.symbol}>
                <td><SymbolLink symbol={r.symbol} /></td>
                <td><MiniBar max={max} v={r.game_player_net} /> <span className="ml-2"><Signed v={r.game_player_net} /></span></td>
                <td><MiniBar max={max} v={r.tape_player_net} /> <span className="ml-2"><Signed v={r.tape_player_net} /></span></td>
                <td>{r.tape_trades}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <p className="mt-3 text-[11.5px] italic text-muted-foreground">
        {spanLabel(since)} → {spanLabel(until)}. Our tape is the sampled real-player feed, signed with the Price-Associated
        Player Activity method above; where it differs from the game's own player net, that is what the sampled tape misses.
      </p>
    </>
  );
}

/** Flow tab (Stock Terminal) -- player order-flow imbalance (#276),
 * whale-trade detection (#277), and observed short activity (#278), the
 * three panels originally scoped for this tab, are all live below. */
export function StockFlow() {
  useDocumentTitle('Stock Terminal · Flow');
  const { hasStockAccess, isLoading: authLoading } = useAuth();
  const orderFlow = useQuery({ queryKey: ['admin-stocks-order-flow'], queryFn: api.adminStocksOrderFlow, enabled: hasStockAccess });
  const whaleTrades = useQuery({ queryKey: ['admin-stocks-whale-trades'], queryFn: api.adminStocksWhaleTrades, enabled: hasStockAccess });
  const shortInterest = useQuery({ queryKey: ['admin-stocks-short-interest'], queryFn: api.adminStocksShortInterest, enabled: hasStockAccess });
  const flowSplit = useQuery({ queryKey: ['admin-stocks-flow-split'], queryFn: api.adminStocksFlowSplit, enabled: hasStockAccess });
  const indexPoints = useMemo<FlowPoint[]>(
    () =>
      (flowSplit.data?.index_hourly ?? [])
        .map((b) => ({ date: new Date(b.period_start), value: 0, player: b.player_net, institutional: b.institutional_net }))
        .filter((p) => Number.isFinite(p.date.getTime())),
    [flowSplit.data],
  );

  if (authLoading) return null;

  return (
    <div>
      <PageIntro eyebrow="Stock Terminal" title="Flow" />
      <Reveal>
        <Panel
          description="Real players' price-associated activity. Direction comes from price movement, not confirmed trader intent; count and notional imbalance are shown separately."
          details={orderFlow.data ? <StockDataQualityNote quality={orderFlow.data.data_quality} /> : undefined}
          seal="real players only, price-direction proxy"
          title="Price-Associated Player Activity"
        >
          {orderFlow.isError ? (
            <div className="py-5 text-center text-[13px] text-haze-400">Couldn't load order flow. Try refreshing.</div>
          ) : orderFlow.isLoading || !orderFlow.data ? (
            <div className="py-5 text-center text-[13px] text-muted-foreground">loading…</div>
          ) : (
            <OrderFlow data={orderFlow.data} />
          )}
        </Panel>
      </Reveal>

      <Reveal className="mt-4 sm:mt-6" delay={0.07}>
        <Panel
          description="The game's own reported net buying minus selling (cash) per hour, summed across every ticker and split into real players and institutional (AI) traders. Each row has its own scale -- institutional flow is typically far larger. Over 7 days the bars are summed into 4h buckets."
          seal={flowSplit.data?.locked ? 'game-reported · last 24h' : 'game-reported · last 30d'}
          title="Players vs institutions (index)"
        >
          {flowSplit.isError ? (
            <div className="py-5 text-center text-[13px] text-haze-400">Couldn't load the flow split. Try refreshing.</div>
          ) : flowSplit.isLoading || !flowSplit.data ? (
            <div className="py-5 text-center text-[13px] text-muted-foreground">loading…</div>
          ) : (
            <>
              <PlayersInstitutionsChart points={indexPoints} />
              {flowSplit.data.locked && (
                <div className="mt-4">
                  <ProLock label="30-day history is Pro">
                    <div className="h-32 rounded bg-white/5" />
                  </ProLock>
                </div>
              )}
            </>
          )}
        </Panel>
      </Reveal>

      <Reveal className="mt-4 sm:mt-6" delay={0.09}>
        <Panel
          description="Each ticker's game-reported net buying minus selling (cash) over the last 24 hours and 7 days, split into players and institutions."
          seal="game-reported, net cash"
          title="Net flow by stock"
        >
          {flowSplit.isError ? (
            <div className="py-5 text-center text-[13px] text-haze-400">Couldn't load the flow split. Try refreshing.</div>
          ) : flowSplit.isLoading || !flowSplit.data ? (
            <div className="py-5 text-center text-[13px] text-muted-foreground">loading…</div>
          ) : (
            <SplitTable data={flowSplit.data} />
          )}
        </Panel>
      </Reveal>

      <Reveal className="mt-4 sm:mt-6" delay={0.11}>
        <Panel
          description="Per ticker, the game's own reported player net cash flow next to the player net we derive from our sampled trade tape over the same span. Differences show what the sampled tape misses."
          seal="same span, players only"
          title="Game vs our tape: player net"
        >
          {flowSplit.isError ? (
            <div className="py-5 text-center text-[13px] text-haze-400">Couldn't load the flow split. Try refreshing.</div>
          ) : flowSplit.isLoading || !flowSplit.data ? (
            <div className="py-5 text-center text-[13px] text-muted-foreground">loading…</div>
          ) : (
            <Comparison data={flowSplit.data} />
          )}
        </Panel>
      </Reveal>

      <Reveal className="mt-4 sm:mt-6" delay={0.13}>
        <Panel
          description="The single largest trades by notional value (price × size) in the last 24 hours -- a way to spot when one big trade might be moving a ticker rather than broad market activity."
          details={whaleTrades.data ? <StockDataQualityNote quality={whaleTrades.data.data_quality} /> : undefined}
          seal="top 20 by notional, last 24h"
          title="Whale Trades"
        >
          {whaleTrades.isError ? (
            <div className="py-5 text-center text-[13px] text-haze-400">Couldn't load whale trades. Try refreshing.</div>
          ) : whaleTrades.isLoading || !whaleTrades.data ? (
            <div className="py-5 text-center text-[13px] text-muted-foreground">loading…</div>
          ) : (
            <WhaleTrades data={whaleTrades.data} />
          )}
        </Panel>
      </Reveal>

      <Reveal className="mt-4 sm:mt-6" delay={0.15}>
        <Panel
          description="Observed short-open and short-close events over the collected feed. This is event activity, not a complete position ledger."
          details={shortInterest.data ? <StockDataQualityNote quality={shortInterest.data.data_quality} /> : undefined}
          seal="open vs. close events"
          title="Observed Short Activity"
        >
          {shortInterest.isError ? (
            <div className="py-5 text-center text-[13px] text-haze-400">Couldn't load short activity. Try refreshing.</div>
          ) : shortInterest.isLoading || !shortInterest.data ? (
            <div className="py-5 text-center text-[13px] text-muted-foreground">loading…</div>
          ) : (
            <ShortInterest data={shortInterest.data} />
          )}
        </Panel>
      </Reveal>
    </div>
  );
}
