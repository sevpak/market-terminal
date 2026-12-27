import { useState } from 'react';
import { Panel } from '@/components/panels/panel';
import { Reveal } from '@/components/reveal';
import { fmt, localTimeLabel, timeAgo } from '@/lib/format';
import { divergingColor, heatmapGlow } from '@/lib/theme';
import type {
  EconomySnapshot,
  GemCommoditiesSnapshot,
  GemReserveIdentityGem,
  GemStockSectorCorrelationGem,
  GemStructureResponse,
} from '@/types/api';
import { hasReportedSellSideSpread } from './gem-structure-utils';

type StructureGem = GemStructureResponse['gems'][number];

function percent(value: number | null, digits = 2): string {
  if (value === null || !Number.isFinite(value)) return '-';
  return `${value >= 0 ? '+' : ''}${value.toFixed(digits)}%`;
}

function signedNumber(value: number | null, digits = 2): string {
  if (value === null || !Number.isFinite(value)) return '-';
  return `${value >= 0 ? '+' : ''}${fmt(value, digits)}`;
}

function readinessCopy(ready: boolean, observations: number): string {
  if (ready) return `${observations} observations`;
  if (observations === 0) return 'waiting for history';
  return `building baseline · ${observations} observations`;
}

function Readiness({ ready, observations }: { ready: boolean; observations: number }) {
  return (
    <div className={`mt-2 font-mono text-[10px] uppercase tracking-wider ${ready ? 'text-azure-400' : 'text-muted-foreground'}`}>
      {readinessCopy(ready, observations)}
    </div>
  );
}

function DataStatus({ label, ready, observations }: { label: string; ready: boolean; observations: number }) {
  return (
    <div className={`font-mono text-[10px] uppercase tracking-wider ${ready ? 'text-azure-400' : 'text-muted-foreground'}`}>
      {label} · {readinessCopy(ready, observations)}
    </div>
  );
}

function Metric({ label, value, color }: { label: string; value: string; color?: string }) {
  return (
    <div className="min-w-0">
      <div className="font-mono text-[10px] uppercase tracking-wider text-muted-foreground">{label}</div>
      <div className="mt-1 truncate font-mono text-[17px] font-semibold tabular-nums" style={color ? { color } : undefined}>
        {value}
      </div>
    </div>
  );
}

function GemHeading({ gem }: { gem: StructureGem }) {
  return (
    <div className="mb-4 flex items-center justify-between gap-3">
      <span className="font-display text-[15px] font-semibold text-foreground">{gem.gem_type}</span>
      <span className="font-mono text-[10px] uppercase tracking-wider text-muted-foreground">
        {gem.condition.current ?? 'condition unknown'}
      </span>
    </div>
  );
}

function EmptyState({ children }: { children: string }) {
  return <div className="py-5 text-center text-[13px] text-muted-foreground">{children}</div>;
}

function PremiumPosition({ gems }: { gems: GemStructureResponse['gems'] }) {
  return (
    <Panel
      description="Premium is the live price above fair value. Rolling dispersion is the standard deviation of premium over the trailing hour; persistence is lag-1 premium autocorrelation, not a reversion signal."
      title="Premium Position"
      seal="premium · 1h dispersion · persistence"
    >
      {!gems.length ? (
        <EmptyState>no gem history yet</EmptyState>
      ) : (
        <div className="grid gap-4 sm:grid-cols-3">
          {gems.map((gem) => (
            <div className="rounded-2xl border border-white/10 bg-black/10 p-4" key={gem.gem_type}>
              <GemHeading gem={gem} />
              <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
                <Metric
                  color={heatmapGlow(gem.premium.current_pct).color}
                  label="Current"
                  value={percent(gem.premium.current_pct)}
                />
                <Metric label="1h σ" value={percent(gem.premium_volatility.one_hour_std_pct)} />
                <Metric label="Persistence" value={gem.premium.persistence === null ? '-' : gem.premium.persistence.toFixed(2)} />
                <Metric label="Half-life" value={gem.premium.half_life_hours === null ? '-' : `${fmt(gem.premium.half_life_hours, 1)}h`} />
              </div>
              <div className="mt-3 font-mono text-[10.5px] text-muted-foreground">
                mean premium <span className="tabular-nums text-foreground">{percent(gem.premium.mean_pct)}</span>
              </div>
              <div className="mt-3 space-y-1 border-t border-white/10 pt-3">
                <DataStatus label="premium" ready={gem.premium.ready} observations={gem.premium.observations} />
                <DataStatus label="1h σ" ready={gem.premium_volatility.ready} observations={gem.premium_volatility.observations} />
              </div>
            </div>
          ))}
        </div>
      )}
    </Panel>
  );
}

function ExitCost({ gems }: { gems: GemStructureResponse['gems'] }) {
  return (
    <Panel
      description="Sell-side adjustment compares the upstream effective sell price with the displayed current price. A missing spread means the upstream market is reporting no sell-side adjustment; this is not a simulated AMM slippage quote."
      title="Sell-Side Adjustment"
      seal="current · average · p95"
    >
      {!gems.length ? (
        <EmptyState>no gem history yet</EmptyState>
      ) : (
        <div className="grid gap-4 sm:grid-cols-3">
          {gems.map((gem) => {
            const adjustment = gem.exit_cost;
            const hasSpread = hasReportedSellSideSpread([
              adjustment.current_pct,
              adjustment.mean_pct,
              adjustment.p95_pct,
            ]);
            return (
              <div className="rounded-2xl border border-white/10 bg-black/10 p-4" key={gem.gem_type}>
                <GemHeading gem={gem} />
                {hasSpread ? (
                  <>
                    <div className="grid grid-cols-3 gap-3">
                      <Metric label="Current" value={percent(adjustment.current_pct)} />
                      <Metric label="Average" value={percent(adjustment.mean_pct)} />
                      <Metric label="p95" value={percent(adjustment.p95_pct)} />
                    </div>
                    <Readiness ready={adjustment.ready} observations={adjustment.observations} />
                  </>
                ) : (
                  <>
                    <div className="rounded-xl border border-white/10 bg-black/10 px-3 py-4 text-center font-mono text-[11px] uppercase tracking-wider text-muted-foreground">
                      No adjustment observed in this sample
                    </div>
                    <div className="mt-2 font-mono text-[10px] uppercase tracking-wider text-muted-foreground">
                      {adjustment.observations} observations
                    </div>
                  </>
                )}
              </div>
            );
          })}
        </div>
      )}
    </Panel>
  );
}

function GemCoMovement({ data }: { data: GemStructureResponse['correlation'] }) {
  return (
    <Panel
      description="Pearson correlation of gem returns, aligned only on timestamps reported by every gem. Returns spanning an unusually long sweep gap are excluded."
      title="Gem Co-movement"
      seal="aligned returns · pairwise"
    >
      {!data.pairs.length ? (
        <EmptyState>not enough aligned returns yet</EmptyState>
      ) : (
        <div className="space-y-2">
          {data.pairs.map((pair) => {
            const color = divergingColor(pair.value);
            const width = pair.value === null ? 0 : Math.max(3, Math.abs(pair.value) * 100);
            return (
              <div className="grid grid-cols-[1fr_auto_58px] items-center gap-3 rounded-xl px-2 py-2" key={`${pair.left}-${pair.right}`}>
                <div className="min-w-0">
                  <div className="truncate font-mono text-[12px] text-foreground">
                    {pair.left}
                    <span className="mx-1.5 text-muted-foreground">×</span>
                    {pair.right}
                  </div>
                  <div className="mt-1 h-1.5 max-w-48 overflow-hidden rounded-full bg-white/5">
                    {pair.value !== null && <div className="h-full rounded-full" style={{ backgroundColor: color, width: `${width}%` }} />}
                  </div>
                </div>
                <span className="font-mono text-[10px] text-muted-foreground">{pair.observations} obs</span>
                <span className="text-right font-mono text-[13px] font-semibold tabular-nums" style={{ color }}>
                  {pair.value === null ? '-' : pair.value >= 0 ? `+${pair.value.toFixed(2)}` : pair.value.toFixed(2)}
                </span>
              </div>
            );
          })}
        </div>
      )}
      <div className={`mt-4 border-t border-white/10 pt-3 font-mono text-[10px] uppercase tracking-wider ${data.ready ? 'text-azure-400' : 'text-muted-foreground'}`}>
        {data.ready ? `${data.observations} aligned return observations` : readinessCopy(false, data.observations)}
      </div>
    </Panel>
  );
}

function ConditionChanges({ gems }: { gems: GemStructureResponse['gems'] }) {
  return (
    <Panel
      description="Condition changes count observed transitions between the market's named states. They describe the collected history, not a forecast of the next state."
      title="Condition Changes"
      seal="state transitions"
    >
      {!gems.length ? (
        <EmptyState>no condition history yet</EmptyState>
      ) : (
        <div className="space-y-4">
          {gems.map((gem) => (
            <div className="rounded-2xl border border-white/10 bg-black/10 p-4" key={gem.gem_type}>
              <div className="mb-3 flex items-center justify-between gap-3">
                <span className="font-display text-[15px] font-semibold text-foreground">{gem.gem_type}</span>
                <span className="rounded-[5px] bg-azure-500/10 px-2.5 py-1 font-mono text-[10px] uppercase tracking-wider text-azure-400">
                  {gem.condition.current ?? 'unknown'}
                </span>
              </div>
              {!gem.condition.variation_observed ? (
                <div className="font-mono text-[11px] text-muted-foreground">no condition variation observed</div>
              ) : !gem.condition.transitions.length ? (
                <div className="font-mono text-[11px] text-muted-foreground">no recorded changes in this history</div>
              ) : (
                <div className="space-y-2">
                  {gem.condition.transitions.map((transition) => (
                    <div className="grid grid-cols-[1fr_auto] items-center gap-3 font-mono text-[11px]" key={`${transition.from}-${transition.to}`}>
                      <span className="truncate text-muted-foreground">
                        {transition.from} <span className="px-1 text-azure-400">→</span> <span className="text-foreground">{transition.to}</span>
                      </span>
                      <span className="text-right tabular-nums text-muted-foreground">
                        {transition.count}× · <time dateTime={transition.last_at} title={localTimeLabel(transition.last_at) ?? undefined}>{timeAgo(transition.last_at)}</time>
                      </span>
                    </div>
                  ))}
                </div>
              )}
              <Readiness ready={gem.condition.ready} observations={gem.condition.observations} />
            </div>
          ))}
        </div>
      )}
    </Panel>
  );
}

function UnderlyingDrift({ gems }: { gems: GemStructureResponse['gems'] }) {
  return (
    <Panel
      description="Daily slopes compare fair value and current price. Deviation RMSE is the typical percentage distance between the two; it is not necessarily random noise or a directional signal."
      title="Underlying Drift vs. Deviation"
      seal="slope · deviation"
    >
      {!gems.length ? (
        <EmptyState>not enough history to estimate drift</EmptyState>
      ) : (
        <div className="space-y-3">
          {gems.map((gem) => (
            <div className="grid grid-cols-[minmax(84px,1fr)_repeat(3,minmax(0,1fr))] items-center gap-3 border-b border-white/10 pb-3 last:border-b-0 last:pb-0" key={gem.gem_type}>
              <span className="font-display text-[14px] font-semibold text-foreground">{gem.gem_type}</span>
              <Metric label="Fair value / day" value={signedNumber(gem.drift.fair_value_per_day)} />
              <Metric label="Price / day" value={signedNumber(gem.drift.current_price_per_day)} />
              <Metric label="Deviation RMSE" value={percent(gem.drift.deviation_rmse_pct)} />
              <div className="col-span-full -mt-1">
                <Readiness ready={gem.drift.ready} observations={gem.drift.observations} />
              </div>
            </div>
          ))}
        </div>
      )}
    </Panel>
  );
}

function WeekdayPattern({ gems }: { gems: GemStructureResponse['gems'] }) {
  const [selectedGem, setSelectedGem] = useState(gems[0]?.gem_type ?? '');
  const gem = gems.find((candidate) => candidate.gem_type === selectedGem) ?? gems[0];
  const rows = gem ? [...gem.weekday].sort((left, right) => left.weekday_num - right.weekday_num) : [];
  const observations = rows.reduce((sum, row) => sum + row.observations, 0);

  return (
    <Panel
      description="Mean, median, and standard deviation of one daily close-to-close return per gem by weekday. Missing days are excluded; this pattern requires four weeks of history."
      title="Weekday Pattern"
      seal="returns by weekday"
    >
      {!gem ? (
        <EmptyState>not enough history for a weekday pattern</EmptyState>
      ) : (
        <>
          <div className="mb-4 flex flex-col gap-2 sm:flex-row sm:items-center sm:justify-between">
            <label className="font-mono text-[10px] uppercase tracking-wider text-muted-foreground" htmlFor="gem-weekday-selector">
              Select gem
            </label>
            <select
              className="rounded-lg border border-azure-500/25 bg-obsidian-900/70 px-3 py-2 font-mono text-[11px] text-foreground outline-none transition-colors focus:border-azure-400"
              id="gem-weekday-selector"
              onChange={(event) => setSelectedGem(event.target.value)}
              value={gem.gem_type}
            >
              {gems.map((candidate) => (
                <option key={candidate.gem_type} value={candidate.gem_type}>
                  {candidate.gem_type}
                </option>
              ))}
            </select>
          </div>
          {!rows.length ? (
            <EmptyState>no weekday observations yet</EmptyState>
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full min-w-[430px] border-collapse text-[13px]">
                <thead>
                  <tr>
                    {['Weekday', 'Mean return', 'Median', 'σ', 'Obs'].map((heading) => (
                      <th className="border-b border-white/10 pb-2 pr-3 text-left font-mono text-[10px] font-medium uppercase tracking-wider text-muted-foreground" key={heading}>
                        {heading}
                      </th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {rows.map((row) => (
                    <tr key={`${row.weekday_num}-${row.weekday}`}>
                      <td className="border-b border-white/10 py-2.5 pr-3 font-display text-[13px] font-semibold text-foreground">{row.weekday}</td>
                      <td className="border-b border-white/10 py-2.5 pr-3 font-mono tabular-nums" style={{ color: heatmapGlow(row.mean_return_pct).color }}>
                        {percent(row.mean_return_pct)}
                      </td>
                      <td className="border-b border-white/10 py-2.5 pr-3 font-mono tabular-nums text-muted-foreground">{percent(row.median_return_pct)}</td>
                      <td className="border-b border-white/10 py-2.5 pr-3 font-mono tabular-nums text-muted-foreground">{percent(row.return_std_pct)}</td>
                      <td className="border-b border-white/10 py-2.5 font-mono tabular-nums text-muted-foreground">{row.observations}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
          <Readiness ready={gem.weekday_ready} observations={observations} />
        </>
      )}
    </Panel>
  );
}

function ReserveRatioIdentity({ gems }: { gems: GemReserveIdentityGem[] }) {
  return (
    <Panel
      description="Residual between the observed price and reserve_cash/reserve_gems -- validates the pool as a straightforward reserve-ratio AMM. Uses the deep backfilled history, not the live sweep table, so it can be meaningful well before other structure metrics."
      title="Reserve-Ratio Identity"
      seal="price vs. implied reserve ratio"
    >
      {!gems.length ? (
        <EmptyState>no reserve history yet</EmptyState>
      ) : (
        <div className="grid gap-4 sm:grid-cols-3">
          {gems.map((gem) => (
            <div className="rounded-2xl border border-white/10 bg-black/10 p-4" key={gem.gem_type}>
              <div className="mb-3 font-display text-[15px] font-semibold text-foreground">{gem.gem_type}</div>
              <div className="grid grid-cols-2 gap-3">
                <Metric label="Mean residual" value={percent(gem.residual_mean_pct, 4)} />
                <Metric label="Residual σ" value={percent(gem.residual_std_pct, 4)} />
              </div>
              <div className="mt-3 font-mono text-[10.5px] text-muted-foreground">
                max |residual| <span className="tabular-nums text-foreground">{percent(gem.residual_max_abs_pct, 4)}</span>
              </div>
              <Readiness observations={gem.observations} ready={gem.ready} />
            </div>
          ))}
        </div>
      )}
    </Panel>
  );
}

function StockSectorCorrelation({ gems }: { gems: GemStockSectorCorrelationGem[] }) {
  return (
    <Panel
      description="Cross-market check: does the gem_mining stock sector lead, lag, or track the real gem economy? Positive lag buckets mean the stock sector leads; negative means the gem leads. Both sides are live-sweep-only tables, so this needs weeks of aligned history before the lag is meaningful."
      title="Gem vs. Gem-Mining Sector"
      seal="lead-lag correlation"
    >
      {!gems.length ? (
        <EmptyState>no aligned gem/stock history yet</EmptyState>
      ) : (
        <div className="grid gap-4 sm:grid-cols-3">
          {gems.map((gem) => (
            <div className="rounded-2xl border border-white/10 bg-black/10 p-4" key={gem.gem_type}>
              <div className="mb-3 font-display text-[15px] font-semibold text-foreground">{gem.gem_type}</div>
              <div className="grid grid-cols-2 gap-3">
                <Metric label="Lag-0 corr." value={gem.lag0_correlation === null ? '-' : gem.lag0_correlation.toFixed(2)} />
                <Metric
                  label="Best lag"
                  value={gem.best_lag_correlation === null ? '-' : `${gem.best_lag_buckets * gem.bucket_minutes >= 0 ? '+' : ''}${gem.best_lag_buckets * gem.bucket_minutes}m`}
                />
              </div>
              <div className="mt-3 font-mono text-[10.5px] text-muted-foreground">
                best-lag corr. <span className="tabular-nums text-foreground">{gem.best_lag_correlation === null ? '-' : gem.best_lag_correlation.toFixed(2)}</span>
              </div>
              <Readiness observations={gem.observations} ready={gem.ready} />
            </div>
          ))}
        </div>
      )}
    </Panel>
  );
}

function CommoditySummary({ commodities }: { commodities: GemCommoditiesSnapshot[] }) {
  return (
    <Panel
      description="Upstream's own computed change, market condition, and pool health per gem. Reported values, not recomputed here."
      title="Commodity Summary"
      seal="upstream 24h · 7d · 30d"
    >
      {!commodities.length ? (
        <EmptyState>no commodity snapshots yet</EmptyState>
      ) : (
        <div className="grid gap-4 sm:grid-cols-3">
          {commodities.map((snapshot) => (
            <div className="rounded-2xl border border-white/10 bg-black/10 p-4" key={snapshot.gem_type}>
              <div className="mb-3 flex items-center justify-between gap-3">
                <span className="font-display text-[15px] font-semibold text-foreground">{snapshot.gem_type}</span>
                <span className="font-mono text-[10px] uppercase tracking-wider text-muted-foreground">{snapshot.market_condition ?? 'unknown'}</span>
              </div>
              <div className="grid grid-cols-3 gap-3">
                <Metric color={heatmapGlow(snapshot.change_24h === null ? null : snapshot.change_24h * 100).color} label="24h" value={percent(snapshot.change_24h === null ? null : snapshot.change_24h * 100)} />
                <Metric color={heatmapGlow(snapshot.change_7d === null ? null : snapshot.change_7d * 100).color} label="7d" value={percent(snapshot.change_7d === null ? null : snapshot.change_7d * 100)} />
                <Metric color={heatmapGlow(snapshot.change_30d === null ? null : snapshot.change_30d * 100).color} label="30d" value={percent(snapshot.change_30d === null ? null : snapshot.change_30d * 100)} />
              </div>
              <div className="mt-3 font-mono text-[10.5px] text-muted-foreground">
                pool health <span className="tabular-nums text-foreground">{snapshot.pool_health === null ? '-' : `${fmt(snapshot.pool_health, 1)}%`}</span>
              </div>
              {/* snapshot.pool_gems/pool_cash deliberately not rendered here --
                  confirmed (2026-09-06 live data check) to match
                  gem_prices.reserve_gems/reserve_cash within ~0.01%, the same
                  AMM pool reported by a second upstream endpoint. Reserve
                  composition is shown once, on GemDetail's Snapshot panel,
                  from the live-sweep source. */}
            </div>
          ))}
        </div>
      )}
    </Panel>
  );
}

function GemVolumeByChannel({ commodities }: { commodities: GemCommoditiesSnapshot[] }) {
  return (
    <Panel
      description="How each gem's reported volume splits across the marketplace, pawn, and the AMM pool, plus upstream's own 30-day period comparison. Channel shares describe where volume happened; they are not a liquidity or demand measure."
      title="Volume by Channel"
      seal="24h channels · 30d periods"
    >
      {!commodities.length ? (
        <EmptyState>no commodity snapshots yet</EmptyState>
      ) : (
        <div className="grid gap-4 sm:grid-cols-3">
          {commodities.map((snapshot) => {
            const channelTotal = (snapshot.volume_24h_marketplace ?? 0) + (snapshot.volume_24h_pawn ?? 0) + (snapshot.volume_24h_pool ?? 0);
            const poolShare = channelTotal > 0 ? ((snapshot.volume_24h_pool ?? 0) / channelTotal) * 100 : null;
            const change = snapshot.period_volume_change === null ? null : snapshot.period_volume_change * 100;
            const vsAvg = snapshot.period_volume_vs_avg === null ? null : snapshot.period_volume_vs_avg * 100;
            return (
              <div className="rounded-2xl border border-white/10 bg-black/10 p-4" key={snapshot.gem_type}>
                <div className="mb-3 font-display text-[15px] font-semibold text-foreground">{snapshot.gem_type}</div>
                <div className="grid grid-cols-3 gap-3">
                  <Metric label="Marketplace" value={fmt(snapshot.volume_24h_marketplace)} />
                  <Metric label="Pawn" value={fmt(snapshot.volume_24h_pawn)} />
                  <Metric label="Pool" value={fmt(snapshot.volume_24h_pool)} />
                </div>
                <div className="mt-3 font-mono text-[10.5px] text-muted-foreground">
                  pool share <span className="tabular-nums text-foreground">{poolShare === null ? '-' : `${fmt(poolShare, 1)}%`}</span>
                </div>
                <div className="mt-3 grid grid-cols-3 gap-3 border-t border-white/10 pt-3">
                  <Metric label="30d" value={fmt(snapshot.period_volume_current_30d)} />
                  <Metric label="Prev 30d" value={fmt(snapshot.period_volume_previous_30d)} />
                  <Metric label="3mo avg" value={fmt(snapshot.period_volume_avg_3mo)} />
                </div>
                <div className="mt-3 font-mono text-[10.5px] text-muted-foreground">
                  vs. prev <span className="tabular-nums" style={{ color: heatmapGlow(change).color }}>{percent(change)}</span>
                  {' · '}vs. 3mo avg <span className="tabular-nums" style={{ color: heatmapGlow(vsAvg).color }}>{percent(vsAvg)}</span>
                </div>
              </div>
            );
          })}
        </div>
      )}
    </Panel>
  );
}

function ServerEconomy({ economy }: { economy: EconomySnapshot | null }) {
  return (
    <Panel
      description="Server-wide figures from upstream's economy endpoint -- context around the gem market, not derived from it. Asset ratio and money-supply change are upstream's own; channel shares and the dividend payout ratio are simple ratios of the figures shown."
      title="Server Economy"
      seal="server-wide macro"
    >
      {!economy ? (
        <EmptyState>no economy snapshot yet</EmptyState>
      ) : (
        <div className="space-y-4">
          <div>
            <div className="mb-2 font-mono text-[10px] uppercase tracking-wider text-muted-foreground">Money &amp; population</div>
            <div className="grid grid-cols-2 gap-3 sm:grid-cols-5">
              <Metric label="Money supply" value={economy.money_supply_current === null ? '-' : fmt(economy.money_supply_current)} />
              <Metric
                color={heatmapGlow(economy.money_supply_change === null ? null : economy.money_supply_change * 100).color}
                label="Supply change"
                value={economy.money_supply_change === null ? '-' : percent(economy.money_supply_change * 100)}
              />
              <Metric label="Paper premium" value={economy.paper_premium === null ? '-' : `${fmt(economy.paper_premium, 2)}%`} />
              <Metric label="Active 24h" value={economy.active_players_24h === null ? '-' : String(economy.active_players_24h)} />
              <Metric label="Active 7d" value={economy.active_players_7d === null ? '-' : String(economy.active_players_7d)} />
            </div>
          </div>
          <div className="border-t border-white/10 pt-4">
            <div className="mb-2 font-mono text-[10px] uppercase tracking-wider text-muted-foreground">Assets</div>
            <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
              <Metric label="Total assets" value={economy.total_assets === null ? '-' : fmt(economy.total_assets)} />
              <Metric label="Notional assets" value={economy.notional_assets === null ? '-' : fmt(economy.notional_assets)} />
              <Metric label="Asset ratio" value={economy.asset_ratio === null ? '-' : fmt(economy.asset_ratio, 2)} />
              <Metric label="Short interest" value={economy.shorts_total_interest === null ? '-' : fmt(economy.shorts_total_interest)} />
            </div>
          </div>
          <div className="border-t border-white/10 pt-4">
            <div className="mb-2 font-mono text-[10px] uppercase tracking-wider text-muted-foreground">Volume</div>
            <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
              <Metric label="Marketplace" value={economy.volume_marketplace === null ? '-' : fmt(economy.volume_marketplace)} />
              <Metric label="Pawn" value={economy.volume_pawn === null ? '-' : fmt(economy.volume_pawn)} />
              <Metric label="Transfers" value={economy.volume_transfers === null ? '-' : fmt(economy.volume_transfers)} />
              <Metric label="Total" value={economy.volume_total === null ? '-' : fmt(economy.volume_total)} />
            </div>
            {economy.volume_total !== null && economy.volume_total > 0 && (
              <div className="mt-3 font-mono text-[10.5px] text-muted-foreground">
                shares: marketplace <span className="tabular-nums text-foreground">{fmt(((economy.volume_marketplace ?? 0) / economy.volume_total) * 100, 1)}%</span>
                {' · '}pawn <span className="tabular-nums text-foreground">{fmt(((economy.volume_pawn ?? 0) / economy.volume_total) * 100, 1)}%</span>
                {' · '}transfers <span className="tabular-nums text-foreground">{fmt(((economy.volume_transfers ?? 0) / economy.volume_total) * 100, 1)}%</span>
              </div>
            )}
          </div>
          <div className="border-t border-white/10 pt-4">
            <div className="mb-2 font-mono text-[10px] uppercase tracking-wider text-muted-foreground">Dividend pools</div>
            <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
              <Metric label="Balance" value={economy.dividend_pools_balance === null ? '-' : fmt(economy.dividend_pools_balance)} />
              <Metric label="Deposited" value={economy.dividend_pools_deposited === null ? '-' : fmt(economy.dividend_pools_deposited)} />
              <Metric label="Distributed" value={economy.dividend_pools_distributed === null ? '-' : fmt(economy.dividend_pools_distributed)} />
              <Metric
                label="Payout ratio"
                value={
                  economy.dividend_pools_deposited && economy.dividend_pools_deposited > 0
                    ? `${fmt(((economy.dividend_pools_distributed ?? 0) / economy.dividend_pools_deposited) * 100, 1)}%`
                    : '-'
                }
              />
            </div>
          </div>
        </div>
      )}
    </Panel>
  );
}

/** Read-only Gem Market Structure presentation. The route owns auth and
 * fetching; this component owns the metric sections and keeps every
 * unavailable value visibly separate from a measured zero. */
export function GemStructurePanels({
  data,
  reserveIdentity,
  stockSectorCorrelation,
  commodities,
  economy,
}: {
  data: GemStructureResponse;
  reserveIdentity: GemReserveIdentityGem[];
  stockSectorCorrelation: GemStockSectorCorrelationGem[];
  commodities: GemCommoditiesSnapshot[];
  economy: EconomySnapshot | null;
}) {
  return (
    <div className="space-y-4 sm:space-y-6">
      <Reveal>
        <PremiumPosition gems={data.gems} />
      </Reveal>
      <Reveal delay={0.06}>
        <ExitCost gems={data.gems} />
      </Reveal>
      <Reveal delay={0.12}>
        <GemCoMovement data={data.correlation} />
      </Reveal>
      <div className="grid gap-4 sm:grid-cols-2 sm:gap-6">
        <Reveal delay={0.18}>
          <ConditionChanges gems={data.gems} />
        </Reveal>
        <Reveal delay={0.24}>
          <UnderlyingDrift gems={data.gems} />
        </Reveal>
      </div>
      <Reveal delay={0.3}>
        <WeekdayPattern gems={data.gems} />
      </Reveal>
      <Reveal delay={0.36}>
        <CommoditySummary commodities={commodities} />
      </Reveal>
      <Reveal delay={0.42}>
        <GemVolumeByChannel commodities={commodities} />
      </Reveal>
      <Reveal delay={0.48}>
        <ServerEconomy economy={economy} />
      </Reveal>
      <div className="grid gap-4 sm:grid-cols-2 sm:gap-6">
        <Reveal delay={0.54}>
          <ReserveRatioIdentity gems={reserveIdentity} />
        </Reveal>
        <Reveal delay={0.6}>
          <StockSectorCorrelation gems={stockSectorCorrelation} />
        </Reveal>
      </div>
    </div>
  );
}
