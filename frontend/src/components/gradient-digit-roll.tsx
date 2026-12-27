import { AnimatePresence, motion, useReducedMotion } from 'motion/react';
import type { CSSProperties } from 'react';

const EASE = [0.16, 1, 0.3, 1] as const;

/**
 * Per-character roll transition for the hero's gradient-clipped price
 * number specifically. NumberFlow (used elsewhere via `AnimatedValue`)
 * can't be used here -- it renders into a shadow root, so a
 * `background-clip: text` gradient can't clip through to its content
 * (verified empirically: StatLedger's plain-color NumberFlow tiles render
 * fine; a gradient-clipped one renders fully transparent). This operates
 * on plain light-DOM spans instead, which compose with background-clip
 * normally, and animates `text` directly (already `fmt()`-formatted) so
 * it never has to re-derive Intl formatting rules.
 *
 * `style` (the gradient/background-clip) is applied to each individual
 * `motion.span`, not to a shared wrapper around them -- WebKit (mobile
 * Safari in particular) doesn't reliably repaint a `background-clip: text`
 * gradient through a *descendant* that has its own active CSS `transform`,
 * which every character here does via Framer Motion's enter-exit animation.
 * Inherited through a transform boundary like that, digits can render
 * fully invisible until an unrelated repaint happens to force WebKit to
 * recompute the clip, which is what "digits don't roll, they're just
 * invisible then randomly appear" on a phone turned out to be.
 * Because the gradient here has no horizontal component (`180deg`, i.e.
 * purely top-to-bottom) and every character glyph box is the same height,
 * giving each span its own copy of the same gradient looks identical to
 * one shared gradient smeared across the row -- this is a paint-context
 * fix, not a visual change.
 *
 * No `layout` prop on the per-character spans -- dropped while chasing a
 * confirmed-live bug (see `animated` below) since it adds FLIP-recompute
 * overhead across every sibling on every text change for no real benefit
 * here: the hero applies `tabular-nums` (Manrope, not a monospace font, but
 * tabular figures still give every digit 0-9 the same fixed advance
 * width), so a digit glyph never changes width, and `layout` only ever
 * mattered at the rare moment the whole string gains/loses a character
 * (crossing a tens/hundreds boundary) -- that's a small enough visual gap
 * (an instant reflow, not a slide) to accept for one less moving part.
 * If a future caller passes non-tabular text through this component, that
 * assumption breaks and `layout` would need to come back.
 *
 * `animated` (default true) lets a caller skip the per-character
 * roll/AnimatePresence entirely and just render plain text instead --
 * used by `InstrumentHero` specifically to disable it *during* the 1.6s
 * count-up. Root-caused live (screen recording + direct DOM/computed-
 * style inspection, confirmed reproducing even with `layout` removed
 * above): the count-up drives this component through dozens of distinct
 * `text` values per second, so a character position can cycle through
 * many keyed mount/unmount cycles within a fraction of a second, and
 * under that load one freshly-mounted `motion.span` can get stuck
 * forever at its literal `initial` style (`opacity: 0`, `y: '0.5em'`) --
 * present in the DOM, its enter transition simply never starts. This
 * isn't reproducible by feeding it a single value change (confirmed:
 * every settled-price update since always renders correctly and always
 * has), only by the rapid-fire churn unique to counting up from 0 --
 * so the fix is to not put this component through that churn at all: the
 * count-up renders as plain (non-animated) text, changing every frame,
 * which still reads as "counting up quickly," and the roll/AnimatePresence
 * path is reserved for what it already handles correctly -- an occasional
 * settled value changing on a live poll.
 */
/**
 * Horizontal breathing room for the `background-clip: text` paint box.
 * The hero runs `letter-spacing: -0.085em`, which makes each character's
 * box *narrower* than the glyph drawn in it -- and a clipped background
 * only paints inside its own padding box, so the right edge of every
 * glyph got sheared off (confirmed live in Chrome at 70px type: 43.8px of
 * ink against a 40.7px box, i.e. ~3px of each digit missing). Padding
 * widens the paint box; the matching negative margin hands the width
 * straight back, so tracking, advance width and centering are unchanged.
 * Horizontal only -- the gradient is vertical, so inline padding can't
 * shift it, whereas block padding would.
 */
const CLIP_BLEED: CSSProperties = { paddingInline: '0.12em', marginInline: '-0.12em' };

export function GradientDigitRoll({ text, style, animated = true }: { text: string; style?: CSSProperties; animated?: boolean }) {
  const reduced = useReducedMotion();
  if (reduced || !animated) return <span style={{ ...style, ...CLIP_BLEED }}>{text}</span>;

  const chars = [...text].reverse();
  return (
    <span style={{ display: 'inline-flex', flexDirection: 'row-reverse' }}>
      <AnimatePresence initial={false} mode="popLayout">
        {chars.map((char, i) => (
          <motion.span
            animate={{ y: 0, opacity: 1 }}
            exit={{ y: '-0.5em', opacity: 0 }}
            initial={{ y: '0.5em', opacity: 0 }}
            key={`${i}-${char}`}
            style={{ ...style, ...CLIP_BLEED, display: 'inline-block', whiteSpace: 'pre' }}
            transition={{ duration: 0.5, ease: EASE }}
          >
            {char}
          </motion.span>
        ))}
      </AnimatePresence>
    </span>
  );
}
