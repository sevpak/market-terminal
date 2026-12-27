import { fmt } from '@/lib/format';
import { heatmapGlow } from '@/lib/theme';
import type { StockMarketSituation } from '@/types/api';

const STANCE_COLOR: Record<StockMarketSituation['verdict']['stance'], string> = {
  Bullish: heatmapGlow(60).color,
  Neutral: 'hsl(var(--muted-foreground))',
  Cautious: 'hsl(38 92% 58%)',
  Bearish: heatmapGlow(-60).color,
};

function signed(n: number, digits: number): string {
  return `${n >= 0 ? '+' : ''}${n.toFixed(digits)}`;
}

/** Market Situation summary panel on the Stock Terminal Overview -- one
 * screen of breadth / volatility / quote alerts / short-interest / market
 * cap / concentration plus a rule-based verdict, from
 * /api/admin/stocks/situation. */
export function MarketSituation({ data }: { data: StockMarketSituation }) {
  const { verdict, breadth, volatility, quote_alerts: quoteAlerts, short_interest: shortInterest, market_cap: marketCap, concentration } = data;

  const stats: { label: string; value: string }[] = [
    {
      label: 'Breadth · 30d',
      value: `${breadth.advancers_30d} up / ${breadth.decliners_30d} down · ${breadth.above_30d_mean}/${breadth.total} > mean`,
    },
    {
      label: 'Volatility',
      value: volatility.turbulent_count ? `${volatility.label} · ${volatility.turbulent_count} turbulent` : volatility.label,
    },
    {
      label: 'Quote alerts',
      value: quoteAlerts.count ? `${quoteAlerts.count} · ${quoteAlerts.symbols.join(', ')}` : 'none',
    },
    {
      label: 'Short interest',
      value: shortInterest.event_imbalance === null
        ? shortInterest.label
        : `${shortInterest.label} · ${signed(shortInterest.event_imbalance, 2)}`,
    },
    {
      label: 'Market cap',
      value: marketCap.change_30d_pct === null
        ? `$${fmt(marketCap.latest)}`
        : `$${fmt(marketCap.latest)} · ${signed(marketCap.change_30d_pct, 1)}% / 30d`,
    },
    {
      label: 'Concentration',
      value: concentration.top3_pct === null ? 'N/A' : `top 3 = ${concentration.top3_pct.toFixed(0)}% of cap`,
    },
  ];

  return (
    <div className="glass rounded-3xl p-5 sm:p-6">
      <div className="flex flex-wrap items-baseline gap-x-3 gap-y-1">
        <span className="font-mono text-[10.5px] uppercase tracking-[0.14em] text-dust-500">Market Situation</span>
        <span className="font-display text-[15px] font-semibold uppercase tracking-wide" style={{ color: STANCE_COLOR[verdict.stance] }}>
          {verdict.stance}
        </span>
        {marketCap.as_of && (
          <span className="ml-auto font-mono text-[10.5px] text-muted-foreground">
            as of {new Date(marketCap.as_of).toLocaleDateString()}
          </span>
        )}
      </div>
      <p className="mt-2 max-w-prose text-[13px] leading-relaxed text-muted-foreground">{verdict.rationale}</p>
      <div className="mt-4 grid grid-cols-2 gap-x-5 gap-y-2.5 sm:grid-cols-3">
        {stats.map((s) => (
          <div key={s.label}>
            <div className="font-mono text-[10px] uppercase tracking-wider text-dust-500">{s.label}</div>
            <div className="font-mono text-[12.5px] tabular-nums text-foreground">{s.value}</div>
          </div>
        ))}
      </div>
    </div>
  );
}
