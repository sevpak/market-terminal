import { EntityLink } from '@/components/panels/entity-link';
import { Panel } from '@/components/panels/panel';
import { StatLedger, type LedgerStat } from '@/components/panels/stat-ledger';
import { TradeFeed, type FeedItem } from '@/components/panels/trade-feed';
import { Reveal } from '@/components/reveal';
import { fmt, timeAgo } from '@/lib/format';
import type { TokenOwnerActivity, TokenOwnerTrade } from '@/types/api';

const dateFmt = new Intl.DateTimeFormat('en-US', { month: 'short', day: 'numeric', year: 'numeric' });

function dateLabel(iso: string | null): string {
  if (!iso) return 'N/A';
  const date = new Date(iso);
  return Number.isNaN(date.getTime()) ? 'N/A' : dateFmt.format(date);
}

export function unmatchedSellQuantity(positions: { quantity: number }[]): number {
  return positions.reduce((total, position) => total + Math.max(0, -position.quantity), 0);
}

export function ownerFeedItems(trades: TokenOwnerTrade[], owner: string): FeedItem[] {
  return trades.map((trade): FeedItem => ({
    kind: 'dex',
    ...trade,
    ...(trade.attribution === 'buyback_mechanic' ? { trader: owner, anonymous: 0 } : {}),
  }));
}

function OwnerBadge({ owner }: { owner: string }) {
  return (
    <span className="ml-2 font-mono text-[11px] font-normal uppercase tracking-wider text-muted-foreground">
      owned by <EntityLink to={`/obsidian/player/${encodeURIComponent(owner)}`}>{owner}</EntityLink>
    </span>
  );
}

/**
 * Focused Panels, not one mega-panel with hand-rolled section headers --
 * matches how the rest of this page (Top Traders / Top Holders / Trade
 * Stats / Latest Snapshot Detail / Recent Trades) is already composed as
 * independent Panels in the shared grid, and docs/frontend-design-notes.md's
 * "one moment at a time" pacing guidance for this app. The caller
 * (token-detail.tsx) renders this directly inside the page's existing grid
 * -- no wrapping Reveal/Panel of its own.
 *
 * Creator Facts and Owner P&L & Fees are deliberately paired side-by-side
 * (not fullWidth): both land on exactly 4 stat tiles, so the pair renders
 * symmetrically with no lopsided empty space. Vesting has 5 tiles with no
 * matching partner, so it stays fullWidth alone rather than forcing an
 * uneven pair (verified live before landing this -- see mockup discussion).
 */
export function OwnerActivity({ data, ticker }: { data: TokenOwnerActivity; ticker: string }) {
  if (!data.available) return null;

  const creatorStats: LedgerStat[] = [
    {
      key: 'creator-pct',
      label: 'Creator share',
      value: data.creator_stats.creator_pct == null ? null : data.creator_stats.creator_pct * 100,
      decimals: 2,
      suffix: '%',
    },
    { key: 'creator-burned', label: 'Lifetime Burned', value: data.creator_stats.creator_burned, decimals: 0 },
    { key: 'buyback-count', label: 'Buybacks', value: data.creator_stats.buyback_count, decimals: 0 },
    { key: 'buyback-spend', label: 'Buyback Spend Elix', value: data.buyback_spend_elix },
  ];
  const vestingStats: LedgerStat[] = [
    { key: 'vest-total', label: 'Vested Total', value: data.vested_allocation.total, decimals: 0 },
    { key: 'vest-claimed', label: 'Claimed', value: data.vested_allocation.claimed, decimals: 0 },
    { key: 'vest-claimable', label: 'Claimable', value: data.vested_allocation.claimable, decimals: 0 },
    { key: 'vested-now', label: 'Vested Now', value: data.vested_allocation.vested_now, decimals: 0 },
    { key: 'vest-days', label: 'Vesting Days', value: data.vested_allocation.vest_days, decimals: 0 },
  ];
  const costBasis = data.cost_basis;
  const unmatchedQuantity = costBasis ? unmatchedSellQuantity(costBasis.positions) : 0;
  const fees = data.fees;
  const sinceLastView = data.buybacks_since_last_view;

  const pnlFeesStats: LedgerStat[] = costBasis
    ? [
        { key: 'realized-pnl', label: 'Realized P&L Elix', value: costBasis.totals.realized_pnl },
        { key: 'unrealized-pnl', label: 'Unrealized P&L Elix', value: costBasis.totals.unrealized_pnl },
        { key: 'est-tax', label: 'Est. Tax Elix', value: fees.est_tax_generated_elix },
        { key: 'est-burn', label: 'Est. Burn Elix', value: fees.est_burn_generated_elix },
      ]
    : [];

  return (
    <>
      <Reveal>
        <Panel title={<>Creator Facts<OwnerBadge owner={data.owner} /></>} seal={`since ${dateLabel(data.coverage.since)}`}>
          <StatLedger dense stats={creatorStats} />
          <p className="mt-3 text-center text-[11px] text-muted-foreground">
            Last buyback {lastBuybackLabel(data.creator_stats.last_buyback_at)}
          </p>
        </Panel>
      </Reveal>

      <Reveal delay={0.05}>
        <Panel
          title="Owner P&L & Fees"
          seal={costBasis ? `${costBasis.totals.trade_count} trades` : 'unavailable'}
        >
          {costBasis ? (
            <>
              <StatLedger dense stats={pnlFeesStats} />
              {costBasis.totals.unrealized_pnl === null && (
                <p className="mt-3 text-center text-[11px] text-muted-foreground">Unrealized P&amp;L unavailable, no current price captured.</p>
              )}
              {unmatchedQuantity > 0 && (
                <p className="mt-3 text-center text-[11px] text-haze-400">
                  {fmt(unmatchedQuantity)} tokens sold with no tracked opening buy, excluded rather than estimated.
                </p>
              )}
              <p className="mt-3 text-center text-[11px] text-muted-foreground">
                Fees estimated at the current rate
                {fees.basis === 'current_rate' && ` (${fmt(fees.swap_tax_bps, 0)}bps tax · ${fmt(fees.burn_bps, 0)}bps burn)`}, historical
                per-trade rates weren&apos;t collected.
              </p>
            </>
          ) : (
            <p className="text-center text-[12px] leading-relaxed text-muted-foreground">
              This token predates trade collection, so the creator&apos;s starting position is unknown.
            </p>
          )}
        </Panel>
      </Reveal>

      <Reveal className="sm:col-span-2" delay={0.1}>
        <Panel fullWidth title="Vesting" seal="contract values">
          {data.vested_allocation.vest_start ? (
            <>
              <StatLedger stats={vestingStats} />
              <p className="mt-3 text-center text-[11px] text-muted-foreground">Vesting started {dateLabel(data.vested_allocation.vest_start)}</p>
            </>
          ) : (
            <p className="text-center text-[12px] leading-relaxed text-muted-foreground">This token has no vesting schedule.</p>
          )}
        </Panel>
      </Reveal>

      {sinceLastView && (
        <Reveal className="sm:col-span-2" delay={0.2}>
          <Panel fullWidth title="Buybacks Since Last View" seal={`since ${dateLabel(sinceLastView.since)}`}>
            <TradeFeed emptyLabel="no buybacks individually observed" items={ownerFeedItems(sinceLastView.recent_buybacks, data.owner)} />
            {(sinceLastView.unaccounted.count > 0 || sinceLastView.unaccounted.burned > 0) && (
              <p className="mt-3 text-center text-[11px] text-haze-400">
                Cumulative counters imply {sinceLastView.unaccounted.count} more buybacks and {fmt(sinceLastView.unaccounted.burned)} tokens
                burned, not individually observed.
              </p>
            )}
          </Panel>
        </Reveal>
      )}

      <Reveal className="sm:col-span-2" delay={0.25}>
        <Panel fullWidth title="Owner Trades" seal={`${data.coverage.trade_count} observed on ${ticker.toUpperCase()}`}>
          <TradeFeed emptyLabel="no owner trades observed" items={ownerFeedItems(data.trades, data.owner)} />
        </Panel>
      </Reveal>
    </>
  );
}

function lastBuybackLabel(iso: string | null): string {
  if (!iso) return 'N/A';
  return `${dateLabel(iso)} (${timeAgo(iso)})`;
}
