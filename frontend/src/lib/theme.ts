// Momentum-driven color on the base palette. Not decorative --
// resting lime when flat, cool haze-slate on a selloff, bright gold
// on a rally. No red, "down" reads cool rather than alarming -- the
// available fallback for any future chart/glow that wants that read. As
// of issue #198 no page actually uses it though: Dashboard, Token Detail,
// and Player Detail all use heatmapGlow below instead (classic red/green),
// at the user's explicit request.

/** Dither texture for any large, low-contrast gradient that's *static* --
 * 8-bit color channels only give ~256 interpolation steps, which bands
 * visibly across a big smooth gradient, and a faint tiled noise layer
 * blended with `overlay` randomizes those steps enough to hide it. Its own
 * alpha is baked low (via feColorMatrix) rather than left opaque --
 * background layers composite by their own alpha independent of blend
 * mode, so an opaque noise layer on a translucent background makes the
 * whole element opaque (found on `.glass`, verified live). Don't use this
 * on anything that animates the noise's position (a moving/resizing
 * container, characters sliding through it) -- found live on the hero
 * price's digit-roll, where it read as flickering static instead of
 * stable grain, not worth it for text banding this minor anyway. Keep in
 * sync with the literal copy in index.css's `.glass`. */
export const DITHER_NOISE_LOW_ALPHA_URL =
  "url(\"data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' width='120' height='120'%3E%3Cfilter id='n'%3E%3CfeTurbulence type='fractalNoise' baseFrequency='0.85' numOctaves='2' stitchTiles='stitch' result='noise'/%3E%3CfeColorMatrix in='noise' type='matrix' values='0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0.09 0.09 0.09 0 0'/%3E%3C/filter%3E%3Crect width='100%25' height='100%25' filter='url(%23n)'/%3E%3C/svg%3E\")";

interface Hsl {
  h: number;
  s: number;
  l: number;
}

const HAZE: Hsl = { h: 204, s: 16, l: 56 }; // selloff -- cool, not alarming
// Hue 137, s61/l54 -- color-picked from a solid swatch the user supplied,
// through a Display-P3-aware conversion (see index.css's `--palette-500`
// comment for why a naive PIL read of a macOS screenshot gets this wrong),
// then bumped a bit brighter (l48 -> l54) at the user's request. Replaces
// the earlier hue-104 lime. This *is* the lime now, everywhere -- kept in
// sync with index.css's `--palette-*` (which drives
// `text-primary`/`bg-primary`/etc. via Tailwind) and the few places that
// hardcode this as a literal `hsl()` string because Framer Motion can't
// animate a CSS `var()` color prop -- grep the repo for "137 65% 55%" to
// find every copy if this ever moves again.
// Superseded 2026-08-24: the shipped value is now the approved mockup's exact triplet, 137 65% 55% (hue unchanged from the color-pick
// above; s +4, l +1). Red moved with it to 4 65% 57%. Both are literal
// copies in several files -- grep for "137 65% 55%" before changing either.
const PALETTE: Hsl = { h: 137, s: 65, l: 55 }; // flat / resting -- the signature lime
// Rally gold -- kept the same hue offset below PALETTE's own hue (14°) that
// the previous hue-104 version tuned (h90, 14° below h104), so it stays in
// the same close-to-PALETTE family rather than drifting into an off-palette
// amber as PALETTE's hue moves.
const GOLD: Hsl = { h: 123, s: 88, l: 68 }; // rally -- hotter/brighter than resting

function lerp(a: number, b: number, t: number) {
  return a + (b - a) * t;
}

function lerpHsl(a: Hsl, b: Hsl, t: number): Hsl {
  return { h: lerp(a.h, b.h, t), s: lerp(a.s, b.s, t), l: lerp(a.l, b.l, t) };
}

function hslToString({ h, s, l }: Hsl) {
  return `hsl(${h.toFixed(0)} ${s.toFixed(0)}% ${l.toFixed(0)}%)`;
}

const CLAMP_PCT = 15; // % change beyond this reads as maximally hot/cold

export interface MomentumGlow {
  /** CSS color string for the glow/stroke at this momentum. */
  color: string;
  /** 0 (banked) .. 1 (white-hot) -- drive glow blur/opacity/animation speed. */
  intensity: number;
  direction: 'up' | 'down' | 'flat';
}

export function momentumGlow(pctChange: number | null | undefined): MomentumGlow {
  if (pctChange === null || pctChange === undefined || Number.isNaN(pctChange)) {
    return { color: hslToString(PALETTE), intensity: 0.3, direction: 'flat' };
  }
  const clamped = Math.max(-CLAMP_PCT, Math.min(CLAMP_PCT, pctChange));
  const t = clamped / CLAMP_PCT; // -1..1
  const hsl = t < 0 ? lerpHsl(PALETTE, HAZE, -t) : lerpHsl(PALETTE, GOLD, t);
  const intensity = 0.3 + 0.7 * Math.abs(t);
  const direction = Math.abs(pctChange) < 0.05 ? 'flat' : t < 0 ? 'down' : 'up';
  return { color: hslToString(hsl), intensity, direction };
}

export interface StretchState {
  label: 'Extreme High' | 'Stretched High' | 'Normal' | 'Stretched Low' | 'Extreme Low';
  color: string;
}

const STRETCH_THRESHOLD = 2; // |z| beyond this reads as "Stretched"
const EXTREME_THRESHOLD = 3; // |z| beyond this reads as "Extreme"

/** Classifies a price/portfolio z-score into the 5-state "stretch" badge
 * shown beside the hero delta pill. Colored by sampling momentumGlow() at a
 * synthetic pctChange (z * 5, which momentumGlow's own ±15 clamp then caps at
 * z ±3) so the badge matches the app's existing no-red momentum palette
 * instead of introducing a second color scale. */
export function stretchState(zscore: number | null | undefined): StretchState {
  if (zscore === null || zscore === undefined || Number.isNaN(zscore)) {
    return { label: 'Normal', color: momentumGlow(0).color };
  }
  const magnitude = Math.abs(zscore);
  const tier = magnitude > EXTREME_THRESHOLD ? 'Extreme' : magnitude > STRETCH_THRESHOLD ? 'Stretched' : null;
  const label: StretchState['label'] = tier ? `${tier} ${zscore > 0 ? 'High' : 'Low'}` : 'Normal';
  return { label, color: momentumGlow(zscore * 5).color };
}

// Classic stock-ticker red/green, deliberately NOT the momentum palette's no-red rule
// above -- originally scoped to just the Dashboard's ELIX hero delta +
// price chart, mirroring the heatmap's own red/green exception, but
// extended to Token Detail and Player Detail too (issue #198, at the
// user's explicit request) so "trending down" reads red everywhere a
// momentum color is shown, not just the Dashboard.
//
// Green is literally PALETTE -- the app's one signature lime (see PALETTE's own
// comment above for why its hue is 104, not the original 69) -- so this
// reads as a variant of the same brand color, not an unrelated hue. Red is
// NOT PALETTE's true complementary (104's complement is ~284, a violet/
// magenta, not a red at all) -- it's pinned to the same red hue
// market-heatmap.tsx uses (`RED.h=4`) for consistency with the app's other
// red, but matched to PALETTE's own saturation/lightness rather than that
// component's darker tile-fill s/l. Identical s/l, only hue differs, is what
// makes the pair read as color-theory-matched (same vividness/brightness)
// rather than two arbitrarily chosen colors.
const HEAT_GREEN: Hsl = PALETTE;
// Red is hue-matched to PALETTE's saturation but carries its own lightness
// (57, not PALETTE's 55) -- the approved mockup's exact value. Do not
// re-derive `l` from PALETTE; that silently reverts it.
const HEAT_RED: Hsl = { h: 4, s: PALETTE.s, l: 57 };
const HEAT_NEUTRAL: Hsl = { h: 210, s: 10, l: 70 };

/** Raw color strings for `PriceGlowChart`'s split-by-open-price line
 * (`colorMode="heatmap"`) -- the same green/red `heatmapGlow` uses below,
 * exported directly since that chart needs the pinned colors themselves
 * (for a two-stop SVG gradient), not a single momentum-derived blend. */
export const HEATMAP_LINE_ABOVE = hslToString(HEAT_GREEN);
export const HEATMAP_LINE_BELOW = hslToString(HEAT_RED);

/** Stable accents for observed event markers. These stay neutral rather than
 * implying that an event caused the price move. */
export const EVENT_MARKER_COLORS = {
  earnings: 'hsl(var(--ember-500))',
  'whale-trade': 'hsl(var(--azure-500))',
  anomaly: 'hsl(var(--violet-500))',
  'gem-condition': 'hsl(var(--azure-500))',
  'gem-premium': 'hsl(var(--palette-300))',
  'gem-exit-cost': 'hsl(var(--ember-500))',
  'gem-reserve': 'hsl(var(--haze-400))',
  'token-creation': 'hsl(var(--azure-500))',
  buyback: 'hsl(var(--palette-300))',
  'vest-claim': 'hsl(var(--haze-400))',
} as const;

// A large-area cell fill needs a lighter, higher-lightness neutral than
// HEAT_NEUTRAL (h210/s10/l70) -- that value was tuned for a small
// momentum dot/text color, not a 900+ sq px grid of tiles sitting on the
// dark obsidian surface; at l70 with only s10, a whole grid of these
// reads as a muddy blue-gray rather than a clean light chip (confirmed
// live, issue #279 follow-up). Deliberately NOT touching HEAT_NEUTRAL
// itself -- heatmapGlow's flat-momentum state is shipped and used
// pervasively (Dashboard/Token/Player), so it stays as-is.
const CORR_NEUTRAL: Hsl = { h: 210, s: 8, l: 84 };

// Real correlation data clusters tightly around 0 (see the "Findings"
// section of the internal design notes --
// most pairs sit well under |0.3|), so a linear lerp from CORR_NEUTRAL
// leaves almost the entire grid looking identical. This curve
// (sign-preserving power < 1) stretches that low-magnitude range visually
// while still hitting the true poles at exactly ±1 -- e.g. an actual 0.3
// reads with roughly the same visual weight a linear scale would give 0.5.
function correlationCurve(t: number): number {
  return Math.sign(t) * Math.pow(Math.abs(t), 0.55);
}

// Deliberately NOT lerpHsl (which interpolates hue linearly) -- CORR_NEUTRAL
// sits at h210 and the two poles at h137/h4, so a straight hue lerp from
// neutral toward red actually sweeps hue *down through* green's h137 on
// the way there (210 -> 137 -> 4), tinting every weakly-negative cell
// green (confirmed live, issue #279 follow-up screenshot -- the whole
// grid read as a flat blue-gray mush because of this). Pinning hue to the
// destination pole from t=0 and only ramping saturation/lightness sidesteps
// the wraparound entirely: near t=0 saturation is still low enough that
// hue barely registers (a near-gray has no visible hue anyway), so there's
// no visible snap, and the correct hue is already locked in as soon as
// saturation ramps up.
function lerpToPole(neutral: Hsl, pole: Hsl, t: number): Hsl {
  return { h: pole.h, s: lerp(neutral.s, pole.s, t), l: lerp(neutral.l, pole.l, t) };
}

/** Diverging color for a value already on a -1..1 scale (a correlation
 * coefficient). Reuses heatmapGlow's own red/green hue pair (the app's
 * one shipped diverging pair, red/green already validated against the
 * dark chart surface) so a correlation matrix reads as the same visual
 * language as every other red/green momentum surface in the app --
 * just lerped from CORR_NEUTRAL (this scale's own lighter midpoint,
 * see above) rather than jumping straight between the two poles. */
export function divergingColor(value: number | null | undefined): string {
  if (value === null || value === undefined || Number.isNaN(value)) return hslToString(CORR_NEUTRAL);
  const t = correlationCurve(Math.max(-1, Math.min(1, value)));
  const hsl = t < 0 ? lerpToPole(CORR_NEUTRAL, HEAT_RED, -t) : lerpToPole(CORR_NEUTRAL, HEAT_GREEN, t);
  return hslToString(hsl);
}

/** Text color to lay over divergingColor's fill at the same value. Always
 * dark ink, checked at every stop on the scale (both poles included) --
 * dark ink clears WCAG contrast everywhere on this ramp (9.6:1 on the
 * green pole, 4.4:1 on the red pole), while light ink fails badly on the
 * green end (1.7:1) since HEAT_GREEN/HEAT_RED are both mid-lightness
 * (l54), not dark. */
export function divergingTextColor(): string {
  return 'hsl(var(--obsidian-900))';
}

/** Price-impact decay (idea #298, stock-traders.tsx/stock-trader-detail.tsx)
 * -- labels a big trade's impact as Reverts (mostly gives the move back),
 * Holds (roughly stays where it landed), or Continues (price keeps moving
 * the same direction), from db.stock_impact_persistence()'s median
 * frac_retained ratio (1.0 = fully held, 0 = fully reverted, negative =
 * overshoot into reversal, >1 = continuation). */
export function persistenceLabel(frac: number | null): { text: string; className: string } {
  if (frac === null) return { text: 'N/A', className: 'text-muted-foreground' };
  if (frac < 0.5) return { text: 'Reverts', className: 'text-haze-400' };
  if (frac <= 1.3) return { text: 'Holds', className: 'text-muted-foreground' };
  return { text: 'Continues', className: 'text-palette-500' };
}

export function heatmapGlow(pctChange: number | null | undefined): MomentumGlow {
  if (pctChange === null || pctChange === undefined || Number.isNaN(pctChange) || Math.abs(pctChange) < 0.05) {
    return { color: hslToString(HEAT_NEUTRAL), intensity: 0.3, direction: 'flat' };
  }
  const clamped = Math.max(-CLAMP_PCT, Math.min(CLAMP_PCT, pctChange));
  const t = Math.abs(clamped) / CLAMP_PCT; // 0..1
  const hsl = pctChange > 0 ? HEAT_GREEN : HEAT_RED;
  const intensity = 0.3 + 0.7 * t;
  return { color: hslToString(hsl), intensity, direction: pctChange > 0 ? 'up' : 'down' };
}
