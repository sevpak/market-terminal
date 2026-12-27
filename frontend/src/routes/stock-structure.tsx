import { useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { api } from '@/lib/api';
import { useDocumentTitle } from '@/lib/use-document-title';
import { useAuth } from '@/lib/use-auth';
import { Panel } from '@/components/panels/panel';
import { PageIntro } from '@/components/panels/page-intro';
import { CorrelationMatrix } from '@/components/charts/correlation-matrix';
import { VolatilityRegime } from '@/components/charts/volatility-regime';
import { TrendClassification } from '@/components/charts/trend-classification';
import { ReversionRegime } from '@/components/charts/reversion-regime';
import { PriceAnomalies } from '@/components/charts/price-anomalies';
import { StockAnalysisDetails } from '@/components/panels/stock-analysis-details';
import { Reveal } from '@/components/reveal';

/** Structure tab (Stock Terminal) -- how the 21 tickers relate to each
 * other and behave over time, as opposed to Overview's per-ticker
 * snapshot: Sector Correlation (cross-ticker), Volatility Regime,
 * Reversion / Momentum (daily or hourly autocorrelation, one panel with a
 * frequency toggle), and Price Anomalies (the last three per-ticker, over
 * time). The "is anything broken" panels live on the Health tab. */
export function StockStructure() {
  useDocumentTitle('Stock Terminal · Structure');
  const { hasStockAccess, isLoading: authLoading } = useAuth();
  const structure = useQuery({ queryKey: ['admin-stocks-structure'], queryFn: api.adminStocksStructure, enabled: hasStockAccess });
  const { volatility, trend, reversion, anomalies } = structure.data ?? {};

  // Correlation gets its own query (rather than riding the bundled
  // structure fetch) so the timeframe pill can refetch just this panel.
  const [correlationDays, setCorrelationDays] = useState<number | undefined>(undefined);
  const [correlationRegime, setCorrelationRegime] = useState<'calm' | 'turbulent' | undefined>(undefined);
  const correlationQuery = useQuery({
    queryKey: ['admin-stocks-correlation', correlationDays, correlationRegime],
    queryFn: () => api.adminStocksCorrelation(correlationDays, correlationRegime),
    enabled: hasStockAccess,
  });
  const correlation = correlationQuery.data;

  const [reversionFreq, setReversionFreq] = useState<'daily' | 'hourly'>('hourly');

  if (authLoading) return null;

  return (
    <div>
      <PageIntro eyebrow="Stock Terminal" title="Structure" />
      <Reveal>
        <Panel
          description="How closely each pair of tickers' fixed-hour price moves track each other, from -1 (perfectly opposite) to +1 (move together). Tickers in the same sector don't necessarily correlate more than any other pair."
          details={correlation ? <StockAnalysisDetails sections={[{ label: 'all tickers', metadata: correlation.metadata }]} /> : undefined}
          seal="pairwise, by hourly returns"
          title="Sector Correlation"
        >
          {correlationQuery.isError ? (
            <div className="py-5 text-center text-[13px] text-haze-400">Couldn't load the correlation matrix. Try refreshing.</div>
          ) : correlationQuery.isLoading || !correlation ? (
            <div className="py-5 text-center text-[13px] text-muted-foreground">loading…</div>
          ) : (
            <CorrelationMatrix
              data={correlation}
              days={correlationDays}
              onDaysChange={setCorrelationDays}
              regime={correlationRegime ?? null}
              onRegimeChange={setCorrelationRegime}
            />
          )}
        </Panel>
      </Reveal>

      <Reveal className="mt-4 sm:mt-6" delay={0.07}>
        <Panel
          description="Compares each ticker's price swings over the last 24 hours to its own 30-day average. 'Turbulent' means it's currently moving a lot more than usual for that ticker -- not necessarily up or down, just more."
          details={volatility ? (
            <StockAnalysisDetails
              sections={volatility.flatMap(({ symbol, metadata }) => [
                { label: symbol + ' · recent', metadata: metadata.recent },
                { label: symbol + ' · baseline', metadata: metadata.baseline },
              ])}
            />
          ) : undefined}
          seal="24h vs. 30d stdev of 1h returns"
          title="Volatility Regime"
        >
          {structure.isError ? (
            <div className="py-5 text-center text-[13px] text-haze-400">Couldn't load volatility regimes. Try refreshing.</div>
          ) : structure.isLoading || !volatility ? (
            <div className="py-5 text-center text-[13px] text-muted-foreground">loading…</div>
          ) : (
            <VolatilityRegime rows={volatility} />
          )}
        </Panel>
      </Reveal>

      <Reveal className="mt-4 sm:mt-6" delay={0.14}>
        <Panel
          description={
            reversionFreq === 'daily'
              ? "Screens each ticker's daily-return autocorrelation and log-price fit. Labels are exploratory summaries, not forecasts of the next move."
              : 'Lag-1 autocorrelation of hourly returns -- the fade-vs-ride signal, at hourly frequency, less contaminated by the multi-month trend than the daily screen. Negative = mean-reverting (fade the hourly move); positive = momentum.'
          }
          details={
            reversionFreq === 'daily'
              ? (trend ? <StockAnalysisDetails sections={trend.map(({ symbol, metadata }) => ({ label: symbol, metadata }))} /> : undefined)
              : (reversion ? <StockAnalysisDetails sections={reversion.map(({ symbol, metadata }) => ({ label: symbol, metadata }))} /> : undefined)
          }
          seal={reversionFreq === 'daily' ? 'R² · lag-1 return autocorrelation · 1d bars' : 'lag-1 return autocorrelation · 1h bars'}
          title="Reversion / Momentum"
        >
          <div className="mb-4 flex items-center justify-center gap-1 font-mono text-[10.5px] uppercase tracking-wider">
            {(['daily', 'hourly'] as const).map((f) => (
              <button
                key={f}
                className={`rounded-[7px] px-3 py-1 transition-colors ${
                  reversionFreq === f ? 'bg-ember-500/15 text-ember-500' : 'text-muted-foreground hover:text-foreground'
                }`}
                onClick={() => setReversionFreq(f)}
                type="button"
              >
                {f}
              </button>
            ))}
          </div>
          {structure.isError ? (
            <div className="py-5 text-center text-[13px] text-haze-400">Couldn't load the reversion screen. Try refreshing.</div>
          ) : structure.isLoading || !trend || !reversion ? (
            <div className="py-5 text-center text-[13px] text-muted-foreground">loading…</div>
          ) : reversionFreq === 'daily' ? (
            <TrendClassification rows={trend} />
          ) : (
            <ReversionRegime rows={reversion} />
          )}
        </Panel>
      </Reveal>

      <Reveal className="mt-4 sm:mt-6" delay={0.21}>
        <Panel
          description="Flags a ticker's most recent day's price move as unusual when it's far outside that ticker's own normal day-to-day range -- not flagged just for being a big number, but for being big relative to how much that specific ticker usually moves."
          details={anomalies ? (
            <StockAnalysisDetails sections={anomalies.map(({ symbol, metadata }) => ({ label: symbol, metadata }))} />
          ) : undefined}
          seal="z-score vs. trailing 30-day baseline"
          title="Price Anomalies"
        >
          {structure.isError ? (
            <div className="py-5 text-center text-[13px] text-haze-400">Couldn't load price anomalies. Try refreshing.</div>
          ) : structure.isLoading || !anomalies ? (
            <div className="py-5 text-center text-[13px] text-muted-foreground">loading…</div>
          ) : (
            <PriceAnomalies rows={anomalies} />
          )}
        </Panel>
      </Reveal>
    </div>
  );
}
