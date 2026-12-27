import { useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { useReducedMotion } from 'motion/react';
import { Reveal } from '@/components/reveal';
import { PriceTape } from '@/components/price-tape';
import { ShimmeringText } from '@/components/shimmering-text';
import { LoginModal } from '@/components/panels/login-modal';
import { api } from '@/lib/api';
import { fmt } from '@/lib/format';
import { heatmapGlow } from '@/lib/theme';
import { useAuth } from '@/lib/use-auth';
import { useDocumentTitle } from '@/lib/use-document-title';
import type { LandingStatsResponse } from '@/types/api';

/** Same convention as footer.tsx's "data collected since" line. */
const dateFmt = new Intl.DateTimeFormat('en-US', { month: 'short', day: 'numeric', year: 'numeric' });

/** Rows the teaser panel reserves height for, so the panel doesn't resize
 * when the query lands. Matches the backend's `[:5]` slice. */
const TEASER_ROWS = 5;

/** The logged-out landing page. RootRedirect renders this at `/` when
 * there's no session; RequireAuth bounces every other route here. Sits
 * inside the normal Layout shell (Header shows just the wordmark + a Sign
 * in control while logged out), so all this owns is the room's content:
 * what the terminal is, and a way in. */
export function Landing() {
  useDocumentTitle('Terminal');
  const { refresh } = useAuth();
  const [loginOpen, setLoginOpen] = useState(false);
  const reduced = useReducedMotion();
  // A marketing teaser, not a trading view: one fetch, stale after a minute,
  // no polling interval.
  const { data: stats } = useQuery({
    queryKey: ['landing-stats'],
    queryFn: api.landingStats,
    staleTime: 60_000,
  });
  // Pad to a fixed row count so loading, "no heatmap data yet" and a full
  // response all lay out identically. `null` renders as a skeleton row.
  const rows: (LandingStatsResponse['top_tokens'][number] | null)[] = Array.from(
    { length: TEASER_ROWS },
    (_, i) => stats?.top_tokens[i] ?? null,
  );

  return (
    <div>
      <div className="relative pt-8 sm:pt-12">
        <PriceTape />
        <Reveal className="relative z-10 grid items-stretch gap-10 lg:grid-cols-[minmax(0,1fr)_300px] lg:gap-14">
          <div>
            <h1
              className="font-display font-medium tracking-[-0.03em] text-foreground"
              style={{ fontSize: 'clamp(2.6rem, 7vw, 5.6rem)', lineHeight: 0.98 }}
            >
              The history
              <br />
              the market
              <br />
              <span className="text-dust-500">throws away.</span>
            </h1>
            <p className="mt-[26px] max-w-[46ch] text-[15.5px] leading-[1.65] text-muted-foreground">
              <strong className="font-semibold text-foreground">Terminal</strong> polls the game's
              public economy on its own schedule and keeps all of it: prices, trades, wealth,
              liquidity, across the token DEX, the stock market, and the gem trade. The live game
              only shows a short rolling window. This keeps the rest.
            </p>
            <div className="mt-[34px] flex flex-wrap items-center gap-5">
              <button
                className="rounded-[10px] bg-foreground px-8 py-[15px] font-mono text-[12px] font-medium uppercase tracking-[0.14em] text-background transition-transform duration-300 ease-instrument hover:-translate-y-0.5"
                onClick={() => setLoginOpen(true)}
                type="button"
              >
                Sign in
              </button>
              <span className="font-mono text-[11px] tracking-[0.04em] text-dust-500">
                Sign in with your game account
              </span>
            </div>
          </div>

          {/* Real data, from the ONE endpoint a logged-out client may call:
              `/api/public/landing-stats` (app.py's `_require_login_for_api`
              401s everything else outside `/api/auth/*`). It is a curated
              subset on purpose -- do not swap it for `/api/status`, which
              carries payments-ops fields. Never fill these rows with
              invented tickers either: this economy has no directory
              endpoint, so a made-up symbol would read as a real token that
              does not exist.
              max-w below `lg` mirrors the mockup's own narrow-viewport rule:
              once the grid collapses to one column this would otherwise
              stretch the full room width. */}
          <div className="glass flex h-full max-w-[340px] flex-col rounded-[14px] p-[18px] pb-4 font-mono lg:max-w-none">
            <div className="eyebrow mb-1">Tracking now</div>
            <div className="flex flex-1 flex-col justify-evenly divide-y divide-white/5">
              {rows.map((t, i) => (
                <div className="flex items-center justify-between gap-3 py-[7px] text-[12.5px]" key={t?.ticker ?? i}>
                  {t ? (
                    <>
                      <span className="truncate text-haze-400">{t.ticker}</span>
                      <span className="flex shrink-0 items-baseline gap-2.5">
                        <span className="text-foreground">{fmt(t.price, 4)}</span>
                        <span style={{ color: heatmapGlow(t.pct_change_1d ?? 0).color }}>
                          {t.pct_change_1d === null || t.pct_change_1d === undefined
                            ? 'N/A'
                            : `${t.pct_change_1d > 0 ? '+' : ''}${t.pct_change_1d.toFixed(2)}%`}
                        </span>
                      </span>
                    </>
                  ) : (
                    // Loading (or no heatmap data yet): a neutral bar rather
                    // than `undefined` or a zero that reads as a real price.
                    <>
                      <span aria-hidden className="h-[9px] w-[46px] rounded-full bg-white/10" />
                      <span aria-hidden className="h-[9px] w-[64px] rounded-full bg-white/[0.06]" />
                    </>
                  )}
                </div>
              ))}
            </div>
            <div className="mt-3.5 border-t border-white/5 pt-3 text-[10px] tracking-[0.06em] text-dust-500">
              {!stats ? (
                <ShimmeringText duration={1.1} text="connecting…" />
              ) : (
                `${stats.snapshots_collected.toLocaleString('en-US')} snapshots${
                  // null on a DB that has never polled: drop the clause
                  // rather than formatting an Invalid Date.
                  stats.data_since ? ` since ${dateFmt.format(new Date(stats.data_since))}` : ''
                }`
              )}
            </div>
          </div>
        </Reveal>
      </div>

      <Reveal className="mt-[108px] block" delay={0.08}>
        <div className="tape-marquee-wrap overflow-hidden border-y border-white/5">
          <div className={`flex w-max ${reduced ? '' : 'tape-marquee'}`}>
            {(reduced ? SPECS : [...SPECS, ...SPECS]).map(([term, desc], i) => (
              <div className="w-[340px] flex-none border-r border-white/5 px-[34px] py-[26px]" key={i}>
                <div className="font-mono text-[10.5px] uppercase tracking-[0.08em] text-primary">
                  {term}
                </div>
                <div className="mt-2.5 max-w-[34ch] text-[13.5px] leading-[1.55] text-muted-foreground">
                  {desc}
                </div>
              </div>
            ))}
          </div>
        </div>
      </Reveal>

      <LoginModal
        onClose={() => setLoginOpen(false)}
        onLoggedIn={() => {
          setLoginOpen(false);
          refresh();
        }}
        open={loginOpen}
      />
    </div>
  );
}

const SPECS: [string, string][] = [
  [
    'Live prices',
    "ELIX and every traded token, stock, and gem, refreshed each poll cycle, with the full price history behind each one.",
  ],
  [
    'Market heatmaps',
    "The whole board's momentum in one view, red to green, so you can see where the money is moving at a glance.",
  ],
  [
    'Trade feeds',
    'DEX, ELIX, stock, and gem trades as they land, filterable by date, far past the roughly 200 rows the live site keeps.',
  ],
  [
    'History and analytics',
    'Wealth concentration, liquidity, and holder trends tracked long-term, plus per-token and per-player breakdowns.',
  ],
];
