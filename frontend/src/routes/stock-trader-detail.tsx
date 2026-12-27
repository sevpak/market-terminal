import { useQuery } from '@tanstack/react-query';
import { useParams } from 'react-router-dom';
import { api } from '@/lib/api';
import { useDocumentTitle } from '@/lib/use-document-title';
import { useAuth } from '@/lib/use-auth';
import { divergingColor, persistenceLabel } from '@/lib/theme';
import { PageIntro } from '@/components/panels/page-intro';
import { Panel } from '@/components/panels/panel';
import { Reveal } from '@/components/reveal';
import { StockTradeRowContent } from '@/components/panels/stock-trade-feed';
import { ROW_CLASS } from '@/components/panels/trade-feed';
import { StockDataQualityNote } from '@/components/panels/stock-data-quality';
import { PersonaDriftHistory } from '@/components/charts/persona-drift';

const dateFmt = new Intl.DateTimeFormat('en-US', { month: 'short', day: 'numeric', year: 'numeric' });

/** One AI trading persona's observed price-associated activity since stock
 * trade collection began, plus its recent trades. Actor-side positions and
 * P&L stay suppressed until the upstream side contract is verified. */
export function StockTraderDetail() {
  const { traderType = '' } = useParams();
  const { hasStockAccess, isLoading: authLoading } = useAuth();
  const { data, isLoading, isError } = useQuery({
    queryKey: ['stock-trader-detail', traderType],
    queryFn: () => api.adminStockTraderDetail(traderType),
    enabled: hasStockAccess && !!traderType,
  });
  useDocumentTitle(data?.trader_name ?? (traderType || null));

  if (authLoading) return null;

  if (isError) {
    return <div className="py-16 text-center text-[13px] text-muted-foreground">trader not found</div>;
  }
  if (isLoading || !data) {
    return <div className="py-16 text-center text-[13px] text-muted-foreground">loading…</div>;
  }

  return (
    <div>
      <PageIntro eyebrow="Stock Terminal · AI Trader" title={data.trader_name ?? data.trader_type} />

      <div className="grid grid-cols-1 gap-6 sm:grid-cols-2">
        <Reveal>
          <Panel
            description="Price impact is the upstream-reported magnitude. Price-associated flow uses price movement as a direction proxy, not confirmed trader intent. Impact retention is descriptive and not causal."
            details={<StockDataQualityNote quality={data.data_quality} />}
            seal={`${data.trade_count} trades`}
            title="Observed Activity"
          >
            <div className="grid grid-cols-2 gap-4 text-[13px]">
              <div>
                <div className="text-[10.5px] uppercase tracking-wider text-muted-foreground">Avg Price Impact</div>
                <div className="font-mono text-foreground">{data.avg_price_impact !== null ? `${(data.avg_price_impact * 100).toFixed(3)}%` : 'N/A'}</div>
              </div>
              <div>
                <div className="text-[10.5px] uppercase tracking-wider text-muted-foreground">Net Flow</div>
                <div className="font-mono font-semibold" style={{ color: divergingColor(data.net_flow) }}>
                  {data.net_flow !== null ? `${data.net_flow >= 0 ? '+' : ''}${data.net_flow.toFixed(2)}` : 'N/A'}
                </div>
              </div>
              <div>
                <div className="text-[10.5px] uppercase tracking-wider text-muted-foreground">Impact Persistence</div>
                <div className={`font-mono ${persistenceLabel(data.median_frac_retained).className}`}>
                  {persistenceLabel(data.median_frac_retained).text}
                  {data.median_frac_retained !== null && (
                    <span className="ml-1 text-muted-foreground">({(data.median_frac_retained * 100).toFixed(0)}%, n={data.impact_event_count})</span>
                  )}
                </div>
              </div>
            </div>
            {data.since && (
              <p className="mt-3 text-center text-[11px] text-muted-foreground">
                Price-associated activity since {dateFmt.format(new Date(data.since))}. Actor-side book metrics are suppressed until upstream direction semantics are verified.
              </p>
            )}
          </Panel>
        </Reveal>

        <Reveal className="sm:col-span-2">
          <Panel fullWidth seal="daily, since collection began" title="Behaviour Over Time">
            <PersonaDriftHistory rows={data.drift_history} summary={data.drift} />
          </Panel>
        </Reveal>

        <Reveal className="sm:col-span-2">
          <Panel fullWidth title="Recent Trades" seal={`${data.recent_trades.length} shown`}>
            {data.recent_trades.length ? (
              <div>
                {data.recent_trades.map((trade) => (
                  <div key={trade.id} className={ROW_CLASS}>
                    <StockTradeRowContent trade={trade} />
                  </div>
                ))}
              </div>
            ) : (
              <div className="py-5 text-center text-[13px] text-muted-foreground">no trades yet</div>
            )}
          </Panel>
        </Reveal>
      </div>
    </div>
  );
}
