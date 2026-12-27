import { useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { api } from '@/lib/api';
import { useDocumentTitle } from '@/lib/use-document-title';
import { useAuth } from '@/lib/use-auth';
import { Panel } from '@/components/panels/panel';
import { PageIntro } from '@/components/panels/page-intro';
import { QuoteHealth } from '@/components/charts/quote-health';
import { Baselines } from '@/components/charts/baselines';
import { CoverageStrip } from '@/components/charts/coverage-strip';
import { Reveal } from '@/components/reveal';

/** Health tab (Stock Terminal) -- the "is anything broken" panels, split
 * out of Structure's analysis panels: Collection Coverage (did we sample
 * every day), Quote Health (can a taker transact at quote), and Baselines
 * (statistical process control over every tracked metric). The header's
 * Health tab carries this page's own breach count as a badge. */
export function StockHealth() {
  useDocumentTitle('Stock Terminal · Health');
  const { hasStockAccess, isLoading: authLoading } = useAuth();
  const health = useQuery({ queryKey: ['admin-stocks-health'], queryFn: api.adminStocksHealth, enabled: hasStockAccess });

  const [coverageDays, setCoverageDays] = useState<7 | 30>(30);
  const coverageQuery = useQuery({
    queryKey: ['admin-stocks-coverage', coverageDays],
    queryFn: () => api.adminStocksCoverage(coverageDays),
    enabled: hasStockAccess,
  });

  if (authLoading) return null;

  return (
    <div>
      <PageIntro eyebrow="Stock Terminal" title="Health" />
      <Reveal>
        <Panel
          description="How complete each day's data collection was. The analysis panels below assume every day is fully sampled; this shows which days actually are."
          seal="sweeps vs. expected cadence"
          title="Collection Coverage"
        >
          <div className="mb-4 flex items-center justify-center gap-1 font-mono text-[10.5px] uppercase tracking-wider">
            {([7, 30] as const).map((d) => (
              <button
                key={d}
                className={`rounded-[7px] px-3 py-1 transition-colors ${
                  coverageDays === d ? 'bg-ember-500/15 text-ember-500' : 'text-muted-foreground hover:text-foreground'
                }`}
                onClick={() => setCoverageDays(d)}
                type="button"
              >
                {d}d
              </button>
            ))}
          </div>
          {coverageQuery.isError ? (
            <div className="py-5 text-center text-[13px] text-haze-400">Couldn't load coverage. Try refreshing.</div>
          ) : coverageQuery.isLoading || !coverageQuery.data ? (
            <div className="py-5 text-center text-[13px] text-muted-foreground">loading…</div>
          ) : (
            <CoverageStrip data={coverageQuery.data} />
          )}
        </Panel>
      </Reveal>

      <Reveal className="mt-4 sm:mt-6" delay={0.07}>
        <Panel
          description="Effective bid/ask spread as a fraction of price, from the latest quote. Flags tickers a taker can't reasonably transact at quote -- the stored liquidity flags never fire and don't catch this."
          seal="(ask − bid) ÷ price · wide ≥ 5% · untradeable ≥ 25%"
          title="Quote Health"
        >
          {health.isError ? (
            <div className="py-5 text-center text-[13px] text-haze-400">Couldn't load quote health. Try refreshing.</div>
          ) : health.isLoading || !health.data ? (
            <div className="py-5 text-center text-[13px] text-muted-foreground">loading…</div>
          ) : (
            <QuoteHealth rows={health.data.quote_health} />
          )}
        </Panel>
      </Reveal>

      <Reveal className="mt-4 sm:mt-6" delay={0.14}>
        <Panel
          description="Statistical process control: every tracked metric against its own baseline. Bucket A is a frozen game constant, so a breach is an incident; B is a statistical band re-estimated weekly from past clean days; C is a trend signal where the value itself is the point, so it never alarms."
          seal="observed vs. control band · daily check"
          title="Baselines"
        >
          {health.isError ? (
            <div className="py-5 text-center text-[13px] text-haze-400">Couldn't load baselines. Try refreshing.</div>
          ) : health.isLoading || !health.data ? (
            <div className="py-5 text-center text-[13px] text-muted-foreground">loading…</div>
          ) : (
            <Baselines data={health.data.baselines} />
          )}
        </Panel>
      </Reveal>
    </div>
  );
}
