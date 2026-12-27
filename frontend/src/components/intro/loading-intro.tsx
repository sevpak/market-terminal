import type { CSSProperties } from 'react';
import { useEffect } from 'react';
import { useQuery } from '@tanstack/react-query';
import { useReducedMotion } from 'motion/react';
import { api, LIVE_REFETCH_MS } from '@/lib/api';
import { useAuth } from '@/lib/use-auth';
import { useSettings } from '@/lib/use-settings';
import { gemReserveCashHeroValue, stockMarketCapHeroValue } from '@/lib/hero-value';
import { InstrumentHero } from '@/components/panels/instrument-hero';
import { ShimmeringText } from '@/components/shimmering-text';

/** Shared with `Dashboard`'s own InstrumentHero usage -- the same
 * `layoutId` on both is what makes Framer Motion glide the hero from here
 * to its normal in-flow position instead of just cutting/fading between
 * them. Unlike the header's `nav-pill` (see header.tsx), which is a
 * persistent-tree shared layout with both elements always mounted, this is
 * a cross-mount hand-off: this component's hero actually unmounts as
 * Dashboard's hero mounts to take its place. Framer Motion's `layoutId`
 * supports both patterns. */
export const ELIX_INTRO_LAYOUT_ID = 'elix-hero';

const INTRO_SESSION_KEY = 'elix-intro-shown';

/** Whether the intro has already played this browser session. Wrapped in
 * try/catch: sessionStorage can throw in some private-browsing modes, and
 * a storage error should never block the app from rendering -- treating it
 * as "already shown" just means the intro is skipped rather than the app
 * crashing. */
export function hasShownIntro(): boolean {
  try {
    return sessionStorage.getItem(INTRO_SESSION_KEY) === '1';
  } catch {
    return true;
  }
}

function markIntroShown() {
  try {
    sessionStorage.setItem(INTRO_SESSION_KEY, '1');
  } catch {
    // Nothing to persist to -- next load just replays the intro, which is
    // an acceptable fallback, not worth surfacing.
  }
}

let introJustCompleted = false;

/** One-shot flag `Dashboard` reads on mount to know whether it just
 * received a shared-layout hand-off from the intro (in which case its own
 * count-up should be skipped -- the number already finished counting up
 * during the intro, and re-animating it right after the glide would look
 * like the price randomly reset and counted up a second time). Reading it
 * clears it immediately, so only the mount that actually follows the
 * hand-off skips its count-up -- a later remount (navigate away and back,
 * or a plain reload) counts up normally like every other page. */
export function consumeIntroJustCompleted(): boolean {
  const value = introJustCompleted;
  introJustCompleted = false;
  return value;
}

/** Dashboard's one-time (per session) loading intro: the live ELIX price
 * counts up from 0, centered on an otherwise blank screen, then hands off
 * to `Layout`'s normal render via `onDone` -- which is when the dashboard's
 * own InstrumentHero (sharing `ELIX_INTRO_LAYOUT_ID`, wired in Task 3)
 * takes over and Framer Motion glides the hero into its normal position
 * while the header and the rest of the dashboard fade in around it. */
export function LoadingIntro({ onDone }: { onDone: () => void }) {
  const reduced = useReducedMotion();
  const { isLoggedIn, isLoading: authLoading } = useAuth();
  const { defaultMode, isLoading: settingsLoading } = useSettings();
  // Secret Access has no market/price concept of its own to show here (it's
  // a tools/inventory page, not a dashboard with a hero number) -- treated
  // the same as "no preference" and falls back to Obsidian/ELIX, same as a
  // logged-out session or a user who never set a default mode.
  const introMode: 'obsidian' | 'stocks' | 'gems' =
    defaultMode === 'stocks' || defaultMode === 'gems' ? defaultMode : 'obsidian';

  // useSettings() is gated behind useAuth() (two serial round trips), so
  // `defaultMode` defaults to null -- and therefore `introMode` defaults to
  // 'obsidian' -- for a window where the real mode preference just hasn't
  // arrived yet, not because it's actually obsidian. Rendering a hero off
  // that guess is what causes the mode flip mid-intro (wrong branch's price
  // counts up, then the correct hero remounts and counts up a second time)
  // and the orphaned `introJustCompleted` flag (a fully-settled ELIX hero
  // sets it, but by the time settings resolve the app has already
  // redirected away from Obsidian, so nothing clears it). Treat the
  // preference as still-resolving until either it actually settles or we
  // know for sure there's no logged-in preference to wait for.
  const settingsStillLoading = authLoading || (isLoggedIn && settingsLoading);

  const status = useQuery({
    queryKey: ['status'], queryFn: api.status, refetchInterval: LIVE_REFETCH_MS, enabled: introMode === 'obsidian',
  });
  const stocks = useQuery({
    queryKey: ['admin-stocks'], queryFn: api.adminStocks, enabled: introMode === 'stocks',
  });
  const gems = useQuery({
    queryKey: ['admin-gems'], queryFn: api.adminGems, enabled: introMode === 'gems',
  });

  const isError = introMode === 'obsidian' ? status.isError : introMode === 'stocks' ? stocks.isError : gems.isError;

  useEffect(() => {
    if (reduced) {
      markIntroShown();
      onDone();
    }
  }, [reduced, onDone]);

  useEffect(() => {
    if (isError) {
      markIntroShown();
      onDone();
    }
  }, [isError, onDone]);

  if (reduced || isError) return null;

  // Force the shimmer branch below regardless of whether the (possibly
  // wrong-mode) query underneath has already resolved -- see
  // `settingsStillLoading`'s doc comment above.
  const price = settingsStillLoading
    ? null
    : introMode === 'obsidian'
      ? status.data?.latest?.elix_price ?? null
      : introMode === 'stocks'
        ? stockMarketCapHeroValue(stocks.data ?? [])
        : gemReserveCashHeroValue(gems.data ?? []);

  function handleSettled() {
    // Only Obsidian's InstrumentHero shares ELIX_INTRO_LAYOUT_ID with
    // Dashboard's own hero (see that layoutId's own doc comment above) --
    // Stock/Gem Terminal don't currently wire a matching layoutId on their
    // own overview hero, so this flag (and the shared-layout glide it
    // triggers) is scoped to Obsidian only. A Stocks/Gems default mode
    // still gets the full intro, just without that specific hand-off
    // animation -- its destination page's hero does its own normal
    // count-up on mount instead, same as every non-Obsidian page already
    // does today.
    if (introMode === 'obsidian') introJustCompleted = true;
    markIntroShown();
    onDone();
  }

  const introAccentVar =
    introMode === 'stocks' ? '--ember-500' : introMode === 'gems' ? '--azure-500' : '--palette-500';
  // The site's actual logo -- same "Pulse Tick" mark and wordmark as
  // logo-switcher.tsx (icon color follows the mode being loaded into, same
  // as that component's own `activeMode.accentVar`), reused verbatim rather
  // than a plain text placeholder so the intro reads as the app's own
  // identity on first paint. Sized identically to the header's version.
  const logo = (
    <div className="mb-8 flex items-center gap-2">
      <svg
        aria-hidden
        className="h-5 w-5 shrink-0"
        viewBox="0 0 72 72"
      >
        <path
          d="M10 49.75 L26 49.75 L34 21.75 L42 60.25 L50 35.75 L58 35.75"
          fill="none"
          stroke={`hsl(var(${introAccentVar}))`}
          strokeLinecap="round"
          strokeLinejoin="round"
          strokeWidth="4"
        />
        <circle cx="58" cy="35.75" fill={`hsl(var(${introAccentVar}))`} r="4" />
      </svg>
      <span className="block min-w-0 font-display text-[1.15rem] font-semibold tracking-[-0.01em]">Terminal</span>
    </div>
  );
  // The eyebrow now carries the same label the destination page's own hero
  // shows (not a wordmark substitute) -- critical for Obsidian, which
  // shares a layoutId with Dashboard's hero: a mismatched eyebrow would
  // visibly swap content mid-glide.
  const eyebrow = introMode === 'stocks'
    ? 'Stock Market · Total Market Cap'
    : introMode === 'gems'
      ? 'Gem Market · Price Index'
      : 'Elix';
  // Same framed-field + full-bleed-watermark treatment (and the exact same
  // per-mode word/stretch/tracking tuning) as each mode's real overview
  // hero (dashboard.tsx/stock-overview.tsx/gem-overview.tsx) -- otherwise
  // Obsidian's shared-layoutId glide would visibly snap from an unframed
  // shape to a framed one the instant Dashboard's hero takes over, and
  // Stocks/Gems would show a different hero style for the one second the
  // intro is up than the page it's about to land on.
  const watermarkProps =
    introMode === 'stocks'
      ? { watermark: 'WINSTON', watermarkStretch: 0.92 }
      : introMode === 'gems'
        ? { watermark: 'GEMEX', watermarkStretch: 1.12, watermarkTracking: '0.01em' }
        : { watermark: 'OBSIDIAN', watermarkStretch: 0.92 };

  // The intro renders outside Layout's `<main className="room">`, so it
  // never inherits that room's `--mode-accent` -- index.css's root fallback
  // (obsidian) applies instead, which left a Stocks/Gems intro showing an
  // ember/azure wordmark over obsidian-green hero digits. Set the variable
  // here so InstrumentHero's gradient matches the mode being loaded into.
  // Obsidian is deliberately left on the root fallback: that fallback is
  // `--accent-obsidian`, exactly what Dashboard's own room uses, so the
  // shared-layout hand-off doesn't shift hue mid-glide (the wordmark's
  // `--palette-500` above is the separate momentum green, not room chrome).
  const roomAccentVar = introMode === 'stocks' ? '--ember-500' : introMode === 'gems' ? '--azure-500' : null;

  return (
    <div
      className="fixed inset-0 flex items-center justify-center bg-background"
      style={roomAccentVar ? ({ '--mode-accent': `var(${roomAccentVar})` } as CSSProperties) : undefined}
    >
      <div className="flex flex-col items-center">
        {logo}
        {price === null ? (
          <ShimmeringText
            className="font-mono text-[11px] uppercase tracking-[0.1em] text-dust-500"
            duration={1.2}
            text="Loading price"
          />
        ) : (
          <InstrumentHero
            decimals={introMode === 'obsidian' ? 4 : 0}
            digitColor={introMode === 'stocks' ? 'ember' : introMode === 'gems' ? 'azure' : undefined}
            eyebrow={eyebrow}
            layoutId={introMode === 'obsidian' ? ELIX_INTRO_LAYOUT_ID : undefined}
            onSettled={handleSettled}
            prefix="$"
            value={price}
            {...watermarkProps}
          />
        )}
      </div>
    </div>
  );
}
