import { PageIntro } from '@/components/panels/page-intro';
import { Panel } from '@/components/panels/panel';
import { Reveal } from '@/components/reveal';
import { useActiveMode } from '@/lib/use-active-mode';
import { useDocumentTitle } from '@/lib/use-document-title';

/** Mode-aware -- each of the three market modes (Obsidian, Stocks, Gems)
 * tracks a genuinely different economy, so this page branches on the
 * active mode (useActiveMode, resolved from the `from` query param
 * Footer's link sets -- see use-active-mode.ts) rather than showing one
 * page that vaguely covers all three. Admin and Secret Access aren't
 * data-collection modes of their own, so they fall back to the Obsidian
 * copy, same as Footer's snapshot count does. */
export function About() {
  useDocumentTitle('About');
  const activeMode = useActiveMode();

  if (activeMode.key === 'stocks') return <StockAbout />;
  if (activeMode.key === 'gems') return <GemAbout />;
  return <ObsidianAbout />;
}

function ObsidianAbout() {
  return (
    <div>
      <PageIntro eyebrow="About" title="Terminal" />

      <Reveal className="mb-6">
        <Panel fullWidth title="What this is">
          <p className="text-[13px] leading-relaxed text-muted-foreground">
            Terminal tracks the live token economy of{' '}
            <strong className="text-foreground">an online game</strong>: a token DEX and ELIX, the game's network
            currency. It's an independent project, not run by the game's own developers, similar in spirit to
            Obsidian Explorer but built to keep the history the live site doesn't.
          </p>
          <p className="mt-3 text-[13px] leading-relaxed text-muted-foreground">
            The game&apos;s own web explorer only shows
            a short rolling window of activity. This site polls the same public data on its own schedule and
            keeps everything, so trends and history the live site can't show are still here to look at.
          </p>
        </Panel>
      </Reveal>

      <Reveal className="mb-6" delay={0.07}>
        <Panel fullWidth title="What's collected">
          <ul className="list-disc space-y-2 pl-5 text-[13px] leading-relaxed text-muted-foreground">
            <li>Market-wide snapshots: ELIX price, holder count, wealth concentration, pooled and secured liquidity.</li>
            <li>The live feed of DEX and ELIX trades as they happen.</li>
            <li>Wealth distribution over time: how much the top holder, the next 10, and everyone else controls.</li>
            <li>Liquidity and security stats: how many tokens are live, vaulted, or timelocked.</li>
          </ul>
          <p className="mt-3 text-[13px] leading-relaxed text-muted-foreground">
            Kept long-term, not just the roughly 200-row rolling window the live site itself shows.
          </p>
        </Panel>
      </Reveal>

      <Reveal className="mb-6" delay={0.14}>
        <Panel fullWidth title="Roadmap">
          <ul className="list-disc space-y-2 pl-5 text-[13px] leading-relaxed text-muted-foreground">
            <li>Predictive and prescriptive analysis, once there's enough history behind it to mean something.</li>
            <li>More charts and breakdowns of the data already collected.</li>
            <li>Broader token and player coverage as new ones get traded.</li>
          </ul>
        </Panel>
      </Reveal>

      <ChartCredit />
    </div>
  );
}

/** Required by lightweight-charts' licence (its NOTICE text plus this link); the
 * logo is switched off in candle-chart.tsx. Keep it on every mode with candles. */
function ChartCredit() {
  return (
    <p className="text-[11px] leading-relaxed text-dust-500">
      Candle charts: TradingView Lightweight Charts™, Copyright (c) 2025 TradingView, Inc.{' '}
      <a className="hover:text-foreground" href="https://www.tradingview.com/" rel="noopener" target="_blank">
        https://www.tradingview.com/
      </a>
    </p>
  );
}

function StockAbout() {
  return (
    <div>
      <PageIntro eyebrow="About" title="Stock Terminal" />

      <Reveal className="mb-6">
        <Panel fullWidth title="What this is">
          <p className="text-[13px] leading-relaxed text-muted-foreground">
            The Stock Terminal tracks a separate parallel economy inside{' '}
            <strong className="text-foreground">the game</strong>: a simulated stock market where AI trader
            personas (a mean-reversion desk, a day trader, a value investor, and others) continuously buy and
            sell a fixed set of tickers. It has its own prices, its own trade tape, and its own market
            structure, distinct from the ELIX/token DEX the rest of this site covers.
          </p>
          <p className="mt-3 text-[13px] leading-relaxed text-muted-foreground">
            Like the rest of this site, this polls the game's own public endpoints and keeps a long-term
            history the live game itself doesn't show.
          </p>
        </Panel>
      </Reveal>

      <Reveal className="mb-6" delay={0.07}>
        <Panel fullWidth title="What's collected">
          <ul className="list-disc space-y-2 pl-5 text-[13px] leading-relaxed text-muted-foreground">
            <li>Every tracked ticker's live price, sector, and liquidity/reserve health, polled continuously.</li>
            <li>The trade tape: every trade the simulated AI trader population makes, as it happens.</li>
            <li>Market-cap history, for the overview chart and the per-stock detail pages.</li>
          </ul>
          <p className="mt-3 text-[13px] leading-relaxed text-muted-foreground">
            The trade tape is best-effort, not guaranteed-complete: the upstream endpoint is a fixed-size
            rolling window with no cursor, so a burst of activity between polls can outrun what gets
            captured. Prices and market-cap history don't have that limitation.
          </p>
        </Panel>
      </Reveal>

      <Reveal className="mb-6" delay={0.14}>
        <Panel fullWidth title="Roadmap">
          <ul className="list-disc space-y-2 pl-5 text-[13px] leading-relaxed text-muted-foreground">
            <li>More charts and analysis for the trade tape.</li>
            <li>Deeper per-stock history and analysis.</li>
            <li>Coverage of the other discovered sub-economies (jewelry, shorts, mining).</li>
          </ul>
        </Panel>
      </Reveal>

      <ChartCredit />
    </div>
  );
}

function GemAbout() {
  return (
    <div>
      <PageIntro eyebrow="About" title="Gem Market" />

      <Reveal className="mb-6">
        <Panel fullWidth title="What this is">
          <p className="text-[13px] leading-relaxed text-muted-foreground">
            The Gem Market tracks a third parallel economy inside{' '}
            <strong className="text-foreground">the game</strong>: an automated market for three gem types,
            Diamond, Emerald, and Sapphire. Prices move against pooled reserves rather than a population of
            traders, so it behaves differently from both the token DEX and the Stock Terminal.
          </p>
          <p className="mt-3 text-[13px] leading-relaxed text-muted-foreground">
            Like the rest of this site, this polls the game's own public endpoints and keeps a long-term
            history the live game itself doesn't show.
          </p>
        </Panel>
      </Reveal>

      <Reveal className="mb-6" delay={0.07}>
        <Panel fullWidth title="What's collected">
          <ul className="list-disc space-y-2 pl-5 text-[13px] leading-relaxed text-muted-foreground">
            <li>Live price, reserve cash, and volume for each of the 3 gem types, polled continuously.</li>
            <li>A price index across all 3 gems, for the overview chart.</li>
            <li>Per-gem price history, for each gem's own detail page.</li>
          </ul>
          <p className="mt-3 text-[13px] leading-relaxed text-muted-foreground">
            Unlike the Stock Terminal, there's no trade tape here: the upstream API doesn't expose individual
            gem trades publicly, so price and reserve data is what gets tracked.
          </p>
        </Panel>
      </Reveal>

      <Reveal className="mb-6" delay={0.14}>
        <Panel fullWidth title="Roadmap">
          <ul className="list-disc space-y-2 pl-5 text-[13px] leading-relaxed text-muted-foreground">
            <li>Deeper per-gem history and analysis, once there's more of it to work with.</li>
            <li>Coverage of the other discovered sub-economies (jewelry, shorts, mining).</li>
          </ul>
        </Panel>
      </Reveal>
    </div>
  );
}
