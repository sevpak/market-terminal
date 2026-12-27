import { useQuery } from '@tanstack/react-query';
import { api } from '@/lib/api';
import { useDocumentTitle } from '@/lib/use-document-title';
import { useAuth } from '@/lib/use-auth';
import { fmt } from '@/lib/format';
import { divergingColor, persistenceLabel } from '@/lib/theme';
import { EntityLink } from '@/components/panels/entity-link';
import { PageIntro } from '@/components/panels/page-intro';
import { Panel } from '@/components/panels/panel';
import { Reveal } from '@/components/reveal';
import { StockDataQualityNote } from '@/components/panels/stock-data-quality';
import { PersonaDriftSummary } from '@/components/charts/persona-drift';
import { PersonaNetFlow } from '@/components/charts/persona-net-flow';

const dateFmt = new Intl.DateTimeFormat('en-US', { month: 'short', day: 'numeric', year: 'numeric' });

/** List of the Stock Terminal's fixed AI trading personas, sorted by net
 * exposure -- links to stock-trader-detail.tsx per persona. Stocks-access-gated
 * client-side the same way every other Stock Terminal page is; the API
 * route is already @auth.require_admin_or_owner server-side. */
export function StockTraders() {
  useDocumentTitle('AI Trading Desks');
  const { hasStockAccess, isLoading: authLoading } = useAuth();
  const { data, isLoading, isError } = useQuery({
    queryKey: ['stock-traders'],
    queryFn: api.adminStocksTraders,
    enabled: hasStockAccess,
  });
  const drift = useQuery({
    queryKey: ['stock-persona-drift'],
    queryFn: api.adminStocksPersonaDrift,
    enabled: hasStockAccess,
  });
  const personaFlow = useQuery({
    queryKey: ['stock-persona-flow'],
    queryFn: api.adminStocksPersonaFlow,
    enabled: hasStockAccess,
    refetchInterval: 120_000,
  });

  if (authLoading) return null;

  const traders = [...(data?.traders ?? [])].sort((a, b) => b.trade_count - a.trade_count);

  return (
    <div>
      <PageIntro eyebrow="Stock Terminal" title="AI Trading Desks" />
      <Reveal>
        <Panel
          details={data ? <StockDataQualityNote quality={data.data_quality} /> : undefined}
          fullWidth
          seal="net activity since collection began"
          title="AI Traders"
        >
          {isLoading ? (
            <div className="py-5 text-center italic text-muted-foreground">loading…</div>
          ) : isError ? (
            <div className="py-5 text-center text-muted-foreground">couldn't load AI traders</div>
          ) : !traders.length ? (
            <div className="py-5 text-center text-muted-foreground">no AI trader activity yet</div>
          ) : (
            <div className="overflow-x-auto">
                <table className="w-full border-collapse text-[13px]">
                <thead>
                  <tr>
                    {['Trader', 'Trades', 'Avg Impact', 'Price-Associated Flow', 'Impact Persistence'].map((h) => (
                      <th key={h} className="border-b border-white/10 pb-2 pr-2 text-left text-[10.5px] font-medium uppercase tracking-wider text-muted-foreground">
                        {h}
                      </th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {traders.map((t) => (
                    <tr key={t.trader_type}>
                      <td className="border-b border-white/10 py-2.5 pr-2 last:border-b-0">
                        <EntityLink accent="ember" to={`/stocks/traders/${encodeURIComponent(t.trader_type)}`}>{t.trader_name ?? t.trader_type}</EntityLink>
                      </td>
                      <td className="border-b border-white/10 py-2.5 pr-2 font-mono text-[12.5px]">{fmt(t.trade_count, 0)}</td>
                      <td className="border-b border-white/10 py-2.5 pr-2 font-mono text-[12px] text-muted-foreground">
                        {t.avg_price_impact !== null ? `${(t.avg_price_impact * 100).toFixed(3)}%` : 'N/A'}
                      </td>
                      <td className="border-b border-white/10 py-2.5 pr-2 font-mono text-[12px] font-semibold" style={{ color: divergingColor(t.net_flow) }}>
                        {t.net_flow !== null ? `${t.net_flow >= 0 ? '+' : ''}${t.net_flow.toFixed(2)}` : 'N/A'}
                      </td>
                      <td className={`border-b border-white/10 py-2.5 font-mono text-[12px] ${persistenceLabel(t.median_frac_retained).className}`}>
                        {persistenceLabel(t.median_frac_retained).text}
                        {t.median_frac_retained !== null && (
                          <span className="ml-1 text-muted-foreground">({(t.median_frac_retained * 100).toFixed(0)}%, n={t.impact_event_count})</span>
                        )}
                      </td>
                    </tr>
                  ))}
                </tbody>
                </table>
            </div>
          )}
          {data?.since && (
            <p className="mt-3 text-center text-[11px] text-muted-foreground">
              Price-associated activity since {dateFmt.format(new Date(data.since))}. Actor-side book metrics are unavailable until upstream direction semantics are verified.
            </p>
          )}
        </Panel>
      </Reveal>
      <Reveal className="mt-4 sm:mt-6">
        <Panel fullWidth seal="latest day vs. trailing ±2σ" title="Persona Drift">
          {drift.isLoading ? (
            <div className="py-5 text-center italic text-muted-foreground">loading…</div>
          ) : drift.isError || !drift.data ? (
            <div className="py-5 text-center text-muted-foreground">couldn't load persona drift</div>
          ) : (
            <PersonaDriftSummary personas={drift.data.personas} />
          )}
        </Panel>
      </Reveal>
      <Reveal className="mt-4 sm:mt-6">
        <Panel fullWidth seal="net shares bought − sold, % of float · trailing 72h" title="Net Persona Flow">
          {personaFlow.isLoading ? (
            <div className="py-5 text-center italic text-muted-foreground">loading…</div>
          ) : personaFlow.isError || !personaFlow.data ? (
            <div className="py-5 text-center text-muted-foreground">couldn't load persona flow</div>
          ) : (
            <PersonaNetFlow data={personaFlow.data} />
          )}
        </Panel>
      </Reveal>
    </div>
  );
}
