import { useQuery } from '@tanstack/react-query';
import { api } from '@/lib/api';
import { useDocumentTitle } from '@/lib/use-document-title';
import { Panel } from '@/components/panels/panel';
import { PageIntro } from '@/components/panels/page-intro';
import { ProLock } from '@/components/panels/pro-lock';
import { CorrelationMatrix } from '@/components/charts/correlation-matrix';
import { VolatilityRegime } from '@/components/charts/volatility-regime';
import { PriceAnomalies } from '@/components/charts/price-anomalies';
import { StockAnalysisDetails } from '@/components/panels/stock-analysis-details';
import { Reveal } from '@/components/reveal';

const tokenHref = (ticker: string) => `/obsidian/token/${encodeURIComponent(ticker)}`;

/** Blurred placeholder + "N of M" note under a teaser list; the withheld
 * rows never reach the client (app.py's _pro_teaser), this is only the CTA. */
function LockedRemainder({ shown, total, noun }: { shown: number; total: number; noun: string }) {
  return (
    <div className="mt-4">
      <div className="mb-2 text-center font-mono text-[11px] text-muted-foreground">
        Showing {shown} of {total} {noun}
      </div>
      <ProLock label="Pro unlocks the full list">
        {Array.from({ length: 4 }).map((_, i) => (
          <div className="border-b border-white/10 py-2.5" key={i}>
            <div className="h-4 w-full rounded bg-white/5" />
          </div>
        ))}
      </ProLock>
    </div>
  );
}

function PanelState({ isError, what }: { isError: boolean; what: string }) {
  return isError ? (
    <div className="py-5 text-center text-[13px] text-haze-400">Couldn't load {what}. Try refreshing.</div>
  ) : (
    <div className="py-5 text-center text-[13px] text-muted-foreground">loading…</div>
  );
}

/** Obsidian Structure (#472) -- how tokens relate to each other and behave
 * over time, from daily OHLCV bars built out of dex_feed. Mirrors the Stock
 * Terminal's Structure page and reuses its chart components; the tape is
 * thin (~1.5 trades/ticker/day), so every description states the cutoffs
 * that decide which tokens are analysed at all. */
export function ObsidianStructure() {
  useDocumentTitle('Obsidian · Structure');
  const query = useQuery({ queryKey: ['obsidian-structure'], queryFn: api.obsidianStructure });
  const data = query.data;
  const meta = data?.metadata;
  const span = meta ? `${meta.days} days` : '…';

  return (
    <div>
      <PageIntro eyebrow="Obsidian" title="Structure" />
      <Reveal>
        <Panel
          description={`How closely each pair of tokens' daily price moves track each other, from -1 (opposite) to +1 (together). Based on the ${meta ? Math.min(meta.tickers_matrix_eligible, meta.max_matrix_tickers) : '…'} highest-volume tokens with ≥${meta?.min_trades ?? 20} trades on ≥${meta?.min_traded_days ?? 10} distinct days over ${span}. Most tokens don't trade every day, so the last traded price is carried over quiet days -- read weak correlations as noise.`}
          details={data ? <StockAnalysisDetails sections={[{ label: 'all tokens', metadata: data.correlation.metadata }]} /> : undefined}
          seal="pairwise, by daily returns"
          title="Token Correlation"
        >
          {!data ? (
            <PanelState isError={query.isError} what="the correlation matrix" />
          ) : (
            <>
              <CorrelationMatrix baseOrderLabel="A–Z order" data={data.correlation} returnsLabel="daily returns" />
              {data.correlation.locked && (
                <LockedRemainder noun="tokens" shown={data.correlation.symbols.length} total={data.correlation.total} />
              )}
            </>
          )}
        </Panel>
      </Reveal>

      <Reveal className="mt-4 sm:mt-6" delay={0.07}>
        <Panel
          description={`Realized volatility is the typical size of a token's day-to-day move (log returns, scaled for days without trades). The regime compares the last ${meta?.vol_recent_days ?? 14} days to the ${meta?.vol_baseline_days ?? 30} before -- 'Turbulent' means moving much more than usual. Covers ${data ? data.volatility.total : '…'} tokens with ≥${meta?.min_trades ?? 20} trades and ≥${meta?.min_vol_returns ?? 10} day-over-day moves; most have too few recent trading days for a regime call.`}
          details={data ? (
            <StockAnalysisDetails
              sections={data.volatility.rows.flatMap(({ symbol, metadata }) => [
                { label: symbol + ' · recent', metadata: metadata.recent },
                { label: symbol + ' · baseline', metadata: metadata.baseline },
              ])}
            />
          ) : undefined}
          seal="stdev of daily log returns"
          title="Volatility"
        >
          {!data ? (
            <PanelState isError={query.isError} what="volatility" />
          ) : (
            <>
              <VolatilityRegime hrefFor={tokenHref} linkAccent="palette" rows={data.volatility.rows} showRealizedVol showSector={false} />
              {data.volatility.locked && (
                <LockedRemainder noun="tokens" shown={data.volatility.rows.length} total={data.volatility.total} />
              )}
            </>
          )}
        </Panel>
      </Reveal>

      <Reveal className="mt-4 sm:mt-6" delay={0.14}>
        <Panel
          description={`Flags a token's latest traded day as unusual when its move is far outside that token's own normal day-to-day range. Only ${data ? data.anomalies.total : '…'} of the ${meta?.tickers_eligible ?? '…'} tokens with ≥${meta?.min_trades ?? 20} trades have the 10+ back-to-back trading days a baseline needs, and a token's 'latest' day can be weeks old -- check the date.`}
          details={data ? (
            <StockAnalysisDetails sections={data.anomalies.rows.map(({ symbol, metadata }) => ({ label: symbol, metadata }))} />
          ) : undefined}
          seal="z-score vs. trailing 30 trading days"
          title="Price Anomalies"
        >
          {!data ? (
            <PanelState isError={query.isError} what="price anomalies" />
          ) : (
            <>
              <PriceAnomalies hrefFor={tokenHref} linkAccent="palette" rows={data.anomalies.rows} showSector={false} />
              {data.anomalies.locked && (
                <LockedRemainder noun="tokens" shown={data.anomalies.rows.length} total={data.anomalies.total} />
              )}
            </>
          )}
        </Panel>
      </Reveal>
    </div>
  );
}
