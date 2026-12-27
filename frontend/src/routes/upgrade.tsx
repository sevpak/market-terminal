import { useState } from 'react';
import { Reveal } from '@/components/reveal';
import { PriceTape } from '@/components/price-tape';
import { useDocumentTitle } from '@/lib/use-document-title';
import { PRO_PLAN_LABELS, costPerDay, formatCash, formatElix, useProPlans, type ProPlan } from '@/lib/pro';
import { ProCheckoutModal } from '@/components/panels/pro-checkout-modal';

const UNLOCKS: [string, string][] = [
  ['Full trade feed', 'every DEX and ELIX trade, not just the latest preview page.'],
  ['Full player pages', 'holdings, history, and trend for anyone you look up.'],
  ['CSV export', 'pull the Obsidian data tables out as CSV.'],
];

/** Rendered in place by RequireMarketAccess when a logged-in free user hits
 * a Stocks or Gems route, the URL stays put. */
export function UpgradePage() {
  useDocumentTitle('Pro');
  const [plan, setPlan] = useState<ProPlan | null>(null);
  const { data, isError } = useProPlans();
  const plans = data?.plans ?? [];
  // Widest bar in the ledger belongs to the priciest plan; every other bar is
  // drawn as its share of that, so the rows read as one comparison.
  const maxElix = Math.max(1, ...plans.map((p) => p.elix));

  return (
    <div>
      <div className="relative pt-8 sm:pt-12">
        <PriceTape />
        {/* Same oversized-page-identifier idiom as InstrumentHero's
            `watermark` prop, applied directly here since this page has no
            hero component to hang it off. */}
        <div
          aria-hidden
          className="pointer-events-none absolute left-1/2 top-[4%] z-0 hidden w-full -translate-x-1/2 select-none text-center font-display font-black leading-none tracking-[-0.04em] lg:block"
          style={{ fontSize: '24vw', color: 'transparent', WebkitTextStroke: '1px hsl(var(--parchment-100) / .06)' }}
        >
          PRO
        </div>

        <Reveal className="relative z-10 grid items-stretch gap-10 lg:grid-cols-[minmax(0,1fr)_420px] lg:gap-16">
          <div>
            <h1
              className="font-display font-medium tracking-[-0.03em] text-foreground"
              style={{ fontSize: 'clamp(2.3rem, 5.4vw, 4.2rem)', lineHeight: 0.98 }}
            >
              See the
              <br />
              full picture.
            </h1>
            <p className="mt-7 max-w-[52ch] text-[14px] leading-[1.6] text-muted-foreground">
              A Pro pass lifts the caps a free account runs into on Obsidian.
            </p>
            <ul className="mt-6 list-none border-t border-white/5 p-0">
              {UNLOCKS.map(([what, rest]) => (
                <li
                  className="flex items-baseline gap-4 border-b border-white/5 py-[15px] text-[13.5px] text-muted-foreground"
                  key={what}
                >
                  <span aria-hidden className="font-mono text-primary">
                    ✓
                  </span>
                  <span>
                    <b className="font-semibold text-foreground">{what}</b>, {rest}
                  </span>
                </li>
              ))}
            </ul>
            <p className="mt-5 max-w-[52ch] text-[12.5px] leading-[1.6] text-dust-500">
              Paid in ELIX, good for the time you buy. Buy more any time; it stacks onto what you
              have left. Stock Terminal and Gem Market stay separately invite-only. Payments are
              final and non-refundable.
            </p>
            <p className="mt-3 max-w-[52ch] text-[12.5px] leading-[1.6] text-dust-500">
              Priced at $2M a day in cash; ELIX follows the live rate.
            </p>
          </div>

          <div className="glass flex h-full flex-col rounded-[18px] p-1.5">
            <div className="flex items-baseline justify-between border-b border-white/5 px-5 pb-3.5 pt-[18px]">
              <span className="font-display text-[14px] font-semibold text-foreground">Get a pass</span>
              <span className="font-mono text-[10px] tracking-[0.06em] text-dust-500">
                ELIX / DURATION
              </span>
            </div>
            <div className="flex flex-1 flex-col justify-evenly">
              {plans.length === 0 && (
                <p className="px-5 py-8 font-mono text-[12px] text-dust-500">
                  {isError ? 'Prices are unavailable right now. Try again in a few minutes.' : 'Loading prices…'}
                </p>
              )}
              {plans.map((p) => (
                <button
                  className="group block w-full border-b border-white/5 px-5 py-5 text-left last:border-b-0"
                  key={p.plan}
                  onClick={() => setPlan(p.plan)}
                  type="button"
                >
                  <div className="mb-1.5 flex flex-wrap items-baseline justify-between gap-x-4 gap-y-1">
                    <span className="flex items-baseline gap-[9px]">
                      <span className="font-display text-[16px] font-semibold text-foreground">
                        {PRO_PLAN_LABELS[p.plan]}
                      </span>
                      {/* Inline, not a corner tag: an absolutely-positioned
                          badge collided with the price text during mockup
                          review. */}
                      {p.plan === 'month' && (
                        <span className="rounded-[5px] border border-foreground/25 px-2 py-[2px] font-mono text-[9px] uppercase tracking-[0.12em] text-foreground">
                          Best value
                        </span>
                      )}
                    </span>
                    <span className="flex items-baseline gap-2.5">
                      <span className="font-mono text-[13px] text-muted-foreground">
                        {formatElix(p.elix)} ELIX
                      </span>
                      <span className="font-mono text-[10.5px] text-dust-500">{formatCash(p.cash)}</span>
                      {/* The mockup lifts the best plan's rate out of dust
                          with a second "gold" hue; this app runs one accent,
                          so the emphasis comes from --primary instead. */}
                      <span
                        className={`font-mono text-[10.5px] ${p.plan === 'month' ? 'text-primary' : 'text-dust-500'}`}
                      >
                        {p.elix % p.days === 0 ? '' : '~'}
                        {formatElix(costPerDay(p))}/day
                      </span>
                    </span>
                  </div>
                  <div className="h-[2px] overflow-hidden bg-obsidian-700">
                    <div
                      className="h-full bg-foreground/60 transition-colors duration-200 group-hover:bg-foreground"
                      style={{ width: `${(p.elix / maxElix) * 100}%` }}
                    />
                  </div>
                </button>
              ))}
            </div>
          </div>
        </Reveal>
      </div>

      <ProCheckoutModal onClose={() => setPlan(null)} plan={plan} />
    </div>
  );
}
