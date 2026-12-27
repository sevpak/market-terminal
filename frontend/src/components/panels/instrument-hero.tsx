import type { CSSProperties, ReactNode } from 'react';
import { useEffect, useRef, useState } from 'react';
import { animate, motion, useReducedMotion } from 'motion/react';
import { GradientDigitRoll } from '@/components/gradient-digit-roll';
import { fmt, timeAgo } from '@/lib/format';
import { stretchState } from '@/lib/theme';

const COUNT_UP_EASE = [0.16, 1, 0.3, 1] as const;

/** The hero digits are `font-mono` (IBM Plex Mono), not `font-display` --
 * a deliberate reversal of the redesign pass's huge Archivo marquee treatment
 * (owner's request: "more subtle and modern"; a monospaced, tabular-style
 * readout closer to a real trading terminal ticker than a display-type
 * hero). This is also, incidentally, more in keeping with the app's own
 * three-typeface system (`docs/frontend-design-notes.md`: mono for data,
 * display for headings) than the display-face price ever was.
 *
 * The fill is a flat solid color, not a gradient clipped to the digits --
 * `background-clip: text` was a documented hazard in this file's history
 * (an earlier white-hairline gradient attempt was reverted) and in
 * gradient-digit-roll.tsx (a clipped fill inherited *through* a
 * transformed descendant can render blank) -- confirmed live again during
 * this pass: invisible in the owner's own Chrome despite rendering fine in
 * a real headless Chromium session, i.e. some environment-specific
 * condition (an extension, a rendering flag) neither of us could pin
 * down. A flat `color` sidesteps that whole class of risk entirely
 * regardless of root cause. */
const HERO_FILL: CSSProperties = {
  color: 'hsl(var(--parchment-100))',
};

/** The size="md" (mini-hero) fill -- same flat color as HERO_FILL. */
const MINI_FILL: CSSProperties = {
  color: 'hsl(var(--parchment-100))',
};

interface InstrumentHeroProps {
  /** Usually a plain string, styled uppercase/tracked/muted by the
   * wrapping div below. Accepts ReactNode so a caller can override that
   * styling on a child element when it needs something else (e.g. the
   * loading intro renders the site's actual two-tone wordmark here instead
   * of a label). */
  eyebrow: ReactNode;
  /** The entity's own name (ticker, username, stock symbol, gem type) as a
   * real Archivo heading between the eyebrow pill and the digits (#525:
   * inside the 11px pill it was easy to miss). When set, the eyebrow should
   * carry just the entity type, and this title becomes the page's `h1`
   * instead of the digits. Non-framed heroes only (the detail pages). */
  title?: string;
  value: number | null | undefined;
  decimals?: number;
  /** Small muted suffix after the digits (e.g. "ELIX") -- for a value
   * that's denominated in units, not currency. Mutually exclusive with
   * `prefix` in practice (no current caller passes both). */
  unit?: string;
  /** Currency-style prefix (e.g. "$") -- styled as a small muted label
   * like `unit`, not full-size/full-glow like the numerals, and
   * absolutely positioned off the digits' own left edge so it never
   * shifts what the hero actually centers on: the numbers, not
   * prefix+numbers together. Used only by the dashboard's Elix hero --
   * Elix is the one value on this site meant to read as "the currency,"
   * where token prices and player wealth are quoted in Elix (via
   * `unit="ELIX"`), not in it. */
  prefix?: string;
  delta?: string;
  deltaColor?: string;
  meta?: string;
  size?: 'lg' | 'md';
  /** Optional small icon rendered inline before the eyebrow text -- used
   * by Token/Player Detail to distinguish the two page types at a glance
   * without touching the hero's own digit color (which stays fixed per
   * this app's design system; only the delta line is momentum-colored).
   * Omit for the plain ELIX hero, which has no entity type to signal. */
  icon?: ReactNode;
  /** Shares a Framer Motion layout animation with another InstrumentHero
   * instance carrying the same id -- used by the dashboard loading intro to
   * glide the centered intro hero into its normal in-flow position. Omit
   * for a plain (non-shared-layout) hero, which is every existing usage. */
  layoutId?: string;
  /** Called once, the moment the count-up finishes and `settled` flips
   * true (including the reduced-motion path, which settles immediately).
   * Omit if the caller doesn't need to know. */
  onSettled?: () => void;
  /** Skip the count-up and render already-settled at `value` immediately
   * on mount -- for the one case where this instance is taking over from
   * another InstrumentHero via a shared `layoutId` hand-off (the dashboard
   * loading intro) and the number already finished counting up in the
   * instance this one is replacing. Has the same effect as the
   * reduced-motion path: no animation, `onSettled` still fires once. */
  skipCountUp?: boolean;
  /** Overrides the digit color from green (default) to ember or azure --
   * sanctioned exceptions to "digit color stays fixed," for the Stock
   * Terminal and Gem Market heroes specifically (ember/azure are those
   * modes' accent colors everywhere except momentum signals, per
   * docs/frontend-design-notes.md). Omit for the default green digits every other
   * caller already uses.
   * As of the redesign pass this is a no-op for the fill: the room's
   * `--mode-accent` drives the hero gradient and supersedes it. Kept in
   * the interface so existing callers still typecheck. */
  digitColor?: 'palette' | 'ember' | 'azure';
  /** Rolling z-score of the current value against its own recent
   * mean/stdev -- renders a "stretch" badge beside the delta pill (see
   * stretchState() in lib/theme.ts for the label/color mapping). Omit, or
   * pass null (no stdev/insufficient history), to render no badge at all. */
  stretch?: { zscore: number; mean: number; stdev: number } | null;
  /** Left-aligns the whole hero block instead of centering it -- for the redesign panel/dashboard layouts that seat a hero in a column. */
  align?: 'center' | 'left';
  /** Timestamp (ms epoch, e.g. a react-query result's `dataUpdatedAt`) of
   * the last successful poll that produced `value` -- renders a live
   * "last tick Ns ago" `.tf` segment that ticks every second. Omit for a
   * hero whose value isn't fed by a live-polling query (no `refetchInterval`
   * on the source query) -- there's nothing honest to report ticking. */
  lastTickAt?: number;
  /** Opts this hero into the framed treatment: an oversized,
   * near-invisible, hairline-outlined Archivo-900 word spanning the full viewport width behind
   * the page, with the price sitting in a small hairline "field" box with
   * accent corner ticks and a notched label on its own top edge. The string
   * is the watermark word -- the page's natural identifier ("ELIX", a
   * ticker, a gem type, a username).
   *
   * Only `size="lg"` callers use this today (the dashboard). It is opt-in
   * rather than automatic because the mini-hero (`size="md"`) pages seat the
   * hero in a bottom-aligned flex row beside `HeroStatsRow`, where a padded,
   * bordered box and a full-width watermark would both fight the row.
   * Omit it and this component renders exactly as it did before. */
  watermark?: string;
  /** Letter-spacing override for the watermark word, e.g. `'-0.03em'` --
   * some words read too cramped at the default tracking. Omit for the
   * default. */
  watermarkTracking?: string;
  /** Horizontal stretch factor for the watermark word's glyphs themselves
   * (a `scaleX`, not letter-spacing) -- e.g. `1.05` for a tiny stretch.
   * Omit for no stretch (1). */
  watermarkStretch?: number;
}

/** Ticks a "last tick Ns ago" string once a second from a react-query
 * `dataUpdatedAt`-shaped timestamp. Recomputed on an interval rather than
 * derived at render time since nothing else re-renders this component once
 * a poll settles. */
function useLastTickLabel(lastTickAt: number | undefined): string | null {
  const [, forceTick] = useState(0);
  useEffect(() => {
    // `!lastTickAt` also catches `0` -- TanStack Query initializes
    // `dataUpdatedAt` to 0 (not null/undefined) until the first successful
    // fetch resolves, and 0 is never a legitimately valid "ago" timestamp
    // here anyway.
    if (!lastTickAt) return;
    const id = setInterval(() => forceTick((n) => n + 1), 1000);
    return () => clearInterval(id);
  }, [lastTickAt]);
  if (!lastTickAt) return null;
  return `last tick ${timeAgo(new Date(lastTickAt).toISOString())}`;
}

/** The stretch badge -- z-score of the current value against its own
 * recent mean/stdev, classified by stretchState() (lib/theme.ts) into a
 * 5-state label/color. Same group-hover/glass-popover tooltip idiom as
 * InfoTooltip (panels/info-tooltip.tsx), but the whole pill is the trigger
 * rather than a separate "?" icon, since the badge itself is meant to be
 * hovered directly. */
function StretchBadge({ zscore, mean, stdev }: { zscore: number; mean: number; stdev: number }) {
  const { label, color } = stretchState(zscore);
  return (
    <div className="group relative inline-flex items-center" tabIndex={0}>
      <div className="inline-flex items-center gap-1.5 rounded-[5px] border px-2.5 py-0.5" style={{ color, borderColor: 'hsl(220 30% 72% / .16)' }}>
        <span aria-hidden className="h-1.5 w-1.5 rounded-full" style={{ background: color }} />
        <span>{label}</span>
      </div>
      <div
        // Opens downward, not upward like InfoTooltip -- this badge sits
        // right under the hero price digits, too little headroom above it
        // (confirmed live: an upward tooltip overlapped the price).
        className="glass glass-popover pointer-events-none absolute left-1/2 top-full z-50 mt-2 w-max -translate-x-1/2 rounded-lg px-3 py-2 text-left text-[11px] font-normal normal-case tracking-normal text-muted-foreground opacity-0 shadow-lg transition-opacity duration-150 group-hover:opacity-100 group-focus-visible:opacity-100"
        role="tooltip"
        style={{ backgroundColor: 'hsl(var(--obsidian-900) / 0.97)' }}
      >
        <div className="flex justify-between gap-4"><span>z-score</span><span className="text-foreground">{zscore.toFixed(2)}</span></div>
        <div className="flex justify-between gap-4"><span>mean</span><span className="text-foreground">{fmt(mean)}</span></div>
        <div className="flex justify-between gap-4"><span>stdev</span><span className="text-foreground">{fmt(stdev)}</span></div>
      </div>
    </div>
  );
}

/** The hero readout -- flat-colored `font-mono` numerals, used
 * for the live ELIX price and per-token/per-player detail pages. Momentum
 * colors the delta pill beside it; the digits themselves stay a fixed
 * color regardless of mode (see HERO_FILL/MINI_FILL's own comment for the
 * design history). Digits roll via `GradientDigitRoll` on every poll
 * update rather than hard-swapping text.
 *
 * `watermark` opts a hero into the framed treatment (see that
 * prop's own doc comment) -- currently only the dashboard's ELIX hero
 * uses it. */
export function InstrumentHero({ eyebrow, title, value, decimals = 2, unit, prefix, delta, deltaColor, meta, size = 'lg', layoutId, onSettled, skipCountUp, icon, stretch, align = 'center', lastTickAt, watermark, watermarkTracking = '-0.04em', watermarkStretch = 1 }: InstrumentHeroProps) {
  const hasValue = value !== null && value !== undefined && !Number.isNaN(value);
  const lastTickLabel = useLastTickLabel(lastTickAt);
  const reduced = useReducedMotion();
  // Whether `onSettled` has ever fired -- guards it to a one-shot signal
  // (the intro hand-off depends on that), independent of how many times
  // the count-up animation itself restarts below.
  const hasSettledOnceRef = useRef(false);
  // Latest animated value, read (not depended-on) inside the effect so a
  // mid-flight `value` change can redirect the animation smoothly from
  // wherever it currently is, instead of jumping back to 0.
  const countUpRef = useRef(0);
  const [countUp, setCountUp] = useState<number | null>(null);
  const [settled, setSettled] = useState(false);
  // Read via a ref inside the count-up effect (below) instead of adding
  // `onSettled` to that effect's dependency array -- the effect must not
  // re-run (and stop the in-progress animation) just because the caller
  // passed a new inline callback reference mid-count-up.
  const onSettledRef = useRef(onSettled);
  onSettledRef.current = onSettled;

  // `status` is refetched aggressively (on-mount, plus a ~20s interval on
  // both `Header` and this page), so a real price change landing inside
  // the 1.6s count-up window is routine, not an edge case -- confirmed
  // live: forcing a value change mid-animation left the hero's actual
  // rendered text permanently scrambled (e.g. stuck showing leftover
  // digits from the interrupted roll) and never matching the real price
  // again, since nothing after the first run ever re-armed the animation.
  // The fix: only guard `onSettled` (fire once, ever) via
  // `hasSettledOnceRef` -- once `settled` is true, later `value` changes
  // correctly skip this effect entirely and flow straight to `display`
  // below (still animated, just by `GradientDigitRoll`'s own per-character
  // roll rather than this numeric tween). Until settled, though, every
  // `value` change restarts the tween from `countUpRef.current` (wherever
  // the interrupted animation left off) toward the new target, so an
  // interruption redirects smoothly instead of freezing.
  useEffect(() => {
    if (!hasValue || settled) return;
    if (reduced || skipCountUp) {
      setSettled(true);
      setCountUp(value as number);
      if (!hasSettledOnceRef.current) {
        hasSettledOnceRef.current = true;
        onSettledRef.current?.();
      }
      return;
    }
    const controls = animate(countUpRef.current, value as number, {
      duration: 1.6,
      ease: COUNT_UP_EASE,
      onUpdate: (v) => {
        countUpRef.current = v;
        setCountUp(v);
      },
      onComplete: () => {
        setSettled(true);
        if (!hasSettledOnceRef.current) {
          hasSettledOnceRef.current = true;
          onSettledRef.current?.();
        }
      },
    });
    return () => controls.stop();
  }, [hasValue, reduced, skipCountUp, value, settled]);

  const isCountingUp = hasValue && !settled;
  const display = !hasValue ? 'N/A' : fmt(isCountingUp ? countUp ?? 0 : (value as number), decimals);
  const left = align === 'left';
  const framed = Boolean(watermark);
  const DigitsTag = title && !framed ? 'div' : 'h1';
  const eyebrowRow = (
    <div
      className={`${left ? '' : 'mx-auto '}${title ? 'mb-[14px]' : 'mb-[22px]'} inline-flex items-center gap-[10px] font-mono text-[10.5px] uppercase tracking-[0.2em] text-haze-400`}
    >
      <span aria-hidden className="h-[5px] w-[5px] rounded-full" style={{ background: 'hsl(var(--mode-accent))' }} />
      {icon}
      {eyebrow}
    </div>
  );
  const digits = (
      <div className={`flex flex-wrap items-end gap-x-4 gap-y-2 ${left ? 'justify-start' : 'justify-center'}`}>
        <DigitsTag
          className={`font-mono tabular-nums leading-[1.1] tracking-[-0.01em] ${
            framed
              ? 'text-[clamp(2.4rem,7.2vw,4.6rem)] font-normal tracking-[-0.02em]'
              : size === 'lg'
                ? 'text-[clamp(2.6rem,7vw,4.6rem)] font-normal tracking-[-0.02em]'
                : 'text-[clamp(1.9rem,4vw,2.9rem)] font-normal tracking-[-0.02em]'
          }`}
        >
          {/* relative/inline-block wrapper so `prefix` can be absolutely
              positioned off its left edge -- keeping it out of normal flow
              means it never adds to this box's own width, so the digits
              stay centered on themselves within the hero, not on
              digits+prefix together. */}
          {/* #124: the visual digits are hidden from assistive tech --
              GradientDigitRoll renders one span per character in REVERSED
              DOM order (row-reverse), and the count-up rewrites them every
              frame. Screen readers get this polite, atomic live region
              instead, fed the real target value (never the count-up
              tween), so only an actual poll-driven change is announced. */}
          <span aria-atomic="true" aria-live="polite" className="sr-only">
            {hasValue ? `${prefix ?? ''}${fmt(value as number, decimals)}${unit ? ` ${unit}` : ''}` : 'N/A'}
          </span>
          <span aria-hidden className="relative inline-block">
            {prefix && (
              <span className="absolute right-full top-1/2 mr-[0.05em] mt-[0.34em] -translate-y-1/2 text-[0.3em] tracking-[-0.02em] opacity-[0.55]">
                {prefix}
              </span>
            )}
            {/* animated=false during the count-up itself -- see the long
                comment in gradient-digit-roll.tsx for why: the rapid-fire
                mount/unmount churn of counting up from 0 can leave one
                character's per-digit roll animation stuck invisible
                forever, a bug the roll/AnimatePresence path never has for
                an ordinary settled-value update. */}
            <GradientDigitRoll
              animated={!isCountingUp}
              style={size === 'md' ? MINI_FILL : HERO_FILL}
              text={display}
            />
          </span>
          {unit && <span aria-hidden className="ml-2 align-super text-[0.24em] font-medium text-muted-foreground opacity-75">{unit}</span>}
        </DigitsTag>
      </div>
  );
  const metaRow = (delta || meta || stretch || lastTickLabel) && (
        // Three separate segments per spec §4.3/mockup .hero-meta: the
        // delta pill, then each `.tf` text segment (timeframe, live-tick
        // freshness), divided by `.sep` hairlines -- NOT one combined
        // "delta (meta)" pill. The stretch badge stays its own segment too.
        <div className={`mt-[22px] flex flex-wrap items-center gap-4 gap-y-2 font-mono text-[11px] font-medium ${left ? 'justify-start' : 'justify-center'}`}>
          {delta && (
            <div className="inline-flex items-center gap-1.5 font-mono text-[14px] font-medium tabular-nums" style={{ color: deltaColor }}>
              {delta !== 'N/A' && (
                <span
                  aria-hidden
                  className="inline-block h-0 w-0 border-x-[5px] border-x-transparent"
                  style={
                    delta.startsWith('-')
                      ? { borderTop: '8px solid currentColor' }
                      : { borderBottom: '8px solid currentColor' }
                  }
                />
              )}
              <span>{delta}</span>
            </div>
          )}
          {meta && (
            <>
              {delta && <span aria-hidden className="h-3.5 w-px" style={{ background: 'hsl(var(--obsidian-700))' }} />}
              <span className="text-[12px] uppercase tracking-[0.08em] text-dust-500">{meta}</span>
            </>
          )}
          {lastTickLabel && (
            <>
              {(delta || meta) && <span aria-hidden className="h-3.5 w-px" style={{ background: 'hsl(var(--obsidian-700))' }} />}
              <span className="text-[12px] uppercase tracking-[0.08em] text-dust-500">{lastTickLabel}</span>
            </>
          )}
          {stretch && (
            <>
              {(delta || meta || lastTickLabel) && <span aria-hidden className="h-3.5 w-px" style={{ background: 'hsl(var(--obsidian-700))' }} />}
              <StretchBadge {...stretch} />
            </>
          )}
        </div>
  );

  if (framed) {
    return (
      <motion.div className={`text-center ${size === 'lg' ? 'mb-4 sm:mb-8' : 'mb-10'}`} layoutId={layoutId}>
        {/* Full-bleed band: breaks out of the centered page column so the
            watermark reads as part of the room's own background rather than
            as part of a card. `overflow-hidden` keeps subpixel rounding on
            the 100vw math from adding horizontal scroll (body is
            `overflow-x-hidden` too, belt and braces). */}
        <div className="relative ml-[calc(50%-50vw)] w-screen overflow-hidden px-6 py-8 sm:py-14">
          <span
            aria-hidden
            className="pointer-events-none absolute left-1/2 top-1/2 select-none whitespace-nowrap font-display text-[22vw] font-black leading-none"
            style={{
              color: 'transparent',
              WebkitTextStroke: '1px hsl(var(--parchment-100) / .045)',
              letterSpacing: watermarkTracking,
              transform: `translate(-50%, -50%) scaleX(${watermarkStretch})`,
            }}
          >
            {watermark}
          </span>
          <div className="relative flex flex-col items-center">
            {/* Mobile: the eyebrow renders as its own caption above the
                field, outside the border entirely -- a long eyebrow (e.g.
                "Stock Market · Total Market Cap") wrapping to two
                lines still looked cramped jammed inside the box's own top
                padding. sm+ hides this and uses the notched-border version
                below instead. */}
            <span className="mb-3 flex flex-wrap items-center justify-center gap-2 px-2 text-center font-mono text-[10px] uppercase leading-[1.4] tracking-[0.16em] text-dust-500 sm:hidden">
              {icon}
              {eyebrow}
            </span>
            {/* The field: a bare hairline box on the page background (NOT
                `.glass` -- it's a rule, not a panel), with accent corner
                ticks and the eyebrow notched into its own top edge. */}
            <div className="relative inline-block px-6 pb-[26px] pt-6 sm:px-10 sm:pt-[30px]">
              <span aria-hidden className="absolute inset-0" style={{ border: '1px solid hsl(220 30% 72% / .09)' }} />
              {(['left-0 top-0 border-l border-t', 'right-0 top-0 border-r border-t', 'bottom-0 left-0 border-b border-l', 'bottom-0 right-0 border-b border-r'] as const).map((pos) => (
                <span
                  aria-hidden
                  className={`absolute h-[11px] w-[11px] ${pos}`}
                  key={pos}
                  style={{ borderColor: 'hsl(var(--mode-accent) / .55)' }}
                />
              ))}
              <span
                className="absolute -top-2 left-[30px] hidden items-center gap-2 whitespace-nowrap px-[9px] font-mono text-[10px] uppercase tracking-[0.16em] text-dust-500 sm:inline-flex"
                style={{ background: 'hsl(var(--background))' }}
              >
                {icon}
                {eyebrow}
              </span>
              {digits}
            </div>
            {metaRow}
          </div>
        </div>
      </motion.div>
    );
  }

  return (
    <motion.div className={`${left ? 'text-left' : 'text-center'} ${size === 'lg' ? 'mb-8 sm:mb-10' : 'mb-10'}`} layoutId={layoutId}>
      {eyebrowRow}
      {title && (
        <h1 className="mb-3 break-words font-display text-[clamp(1.6rem,3.4vw,2.1rem)] font-semibold leading-tight tracking-[-0.015em] text-parchment-100">
          {title}
        </h1>
      )}
      {digits}
      {metaRow}
    </motion.div>
  );
}
