import type { HeatmapTile } from '@/types/api';

// Pure layout/color/text math extracted out of market-heatmap.tsx (see
// issue #140) -- mixing this with hover/keyboard-nav state and rendering
// in one 800+ line file meant none of it had a unit test despite being
// exactly the kind of math that regresses silently.

export const CLAMP_PCT = 20; // % change beyond this reads as maximally hot/cold

export interface Hsl {
  h: number;
  s: number;
  l: number;
}

// Deliberate, confirmed exception to this app's "no red, ever" rule (see
// theme.ts's momentumGlow and its documentation) -- literal red/green here,
// matching the classic stock-heatmap convention, scoped only to this one
// component. Don't "fix" this back to the haze/lime/gold palette; it was
// an explicit, confirmed product decision, not an oversight.
export const GREY: Hsl = { h: 208, s: 15, l: 18 };
export const RED: Hsl = { h: 4, s: 62, l: 40 };
export const GREEN: Hsl = { h: 140, s: 55, l: 30 };

// Every popped (hovered/focused) tile grows to at least this footprint --
// chosen to comfortably fit the ticker/pct lines plus three detail rows
// regardless of how small the tile started.
export const POPPED_MIN_WIDTH = 190;
export const POPPED_MIN_HEIGHT = 130;

// Below this many real characters, an ellipsis-truncated label reads as
// noise rather than a useful hint -- fall back to hiding it instead.
export const MIN_TICKER_CHARS = 2;

export function lerp(a: number, b: number, t: number) {
  return a + (b - a) * t;
}

// Median of the strictly-positive values in `values`, or `fallback` if
// there are none -- used to anchor movers-mode's size floor on a value
// resistant to a single extreme outlier.
export function medianOrFallback(values: number[], fallback: number): number {
  const positive = values.filter((v) => v > 0).sort((a, b) => a - b);
  return positive.length ? positive[Math.floor(positive.length / 2)] : fallback;
}

// Nearest-rank p-quantile (p in 0..1) of the strictly-positive values, or
// `fallback` if there are none. No interpolation -- this only anchors a
// layout bound, not reports a statistic. Used for movers-mode's size
// *ceiling*: anchoring on a high quantile (rather than a fixed multiple of
// the median) keeps the ceiling tracking the top of the realistic mover
// distribution as its magnitude shifts across timeframes -- a median-times-
// constant ceiling is only outlier-safe when the median happens to land in
// a lucky range, and on short windows (1-3% typical move) it can bind on
// genuine +300% movers, reproducing the #68 tie-at-the-ceiling failure.
export function percentileOrFallback(values: number[], p: number, fallback: number): number {
  const positive = values.filter((v) => v > 0).sort((a, b) => a - b);
  if (!positive.length) return fallback;
  return positive[Math.min(positive.length - 1, Math.floor(positive.length * p))];
}

export function hslToString({ h, s, l }: Hsl) {
  return `hsl(${h.toFixed(0)} ${s.toFixed(0)}% ${l.toFixed(0)}%)`;
}

// Losing tiles: pin hue to RED.h and only ramp s/l with magnitude, rather
// than interpolating hue at all. A circular hue lerp from GREY (208deg) to
// RED (4deg) takes the shortest path through purple/magenta (~270-340deg)
// for most of the range, only reaching true red at the full -20% clamp --
// so a realistic loss (e.g. -12.5%) would read as purple, not red. Pinning
// hue guarantees every losing tile reads as a shade of red throughout the
// range: pale red-grey near 0%, fully saturated red at -20%.
// Gaining tiles: same technique, mirrored.
export function momentumHsl(pctChange: number | null): Hsl {
  if (pctChange === null) return GREY;
  const clamped = Math.max(-CLAMP_PCT, Math.min(CLAMP_PCT, pctChange));
  const t = clamped / CLAMP_PCT; // -1..1
  return t < 0
    ? { h: RED.h, s: lerp(GREY.s, RED.s, -t), l: lerp(GREY.l, RED.l, -t) }
    : { h: GREEN.h, s: lerp(GREY.s, GREEN.s, t), l: lerp(GREY.l, GREEN.l, t) };
}

// The refined pass: a flat momentum fill, no halo -- the fill's own
// saturation/lightness ramp (momentumHsl) already encodes magnitude, and the
// old magnitude-scaled outer glow bled neon across neighbouring tiles.
export function tileStyle(pctChange: number | null): { background: string } {
  return { background: hslToString(momentumHsl(pctChange)) };
}

// Popped (hovered/focused) tile: tinted glass instead of a flat fill --
// same recipe as this app's real .glass panels (translucent fill +
// backdrop blur/saturate + inset highlight edge), just hue-matched to the
// tile's own momentum color instead of neutral obsidian. A neutral lift
// shadow, no colored halo (the refined pass).
export function poppedStyle(pctChange: number | null): { background: string; boxShadow: string } {
  const hsl = momentumHsl(pctChange);
  const fillAlpha = pctChange === null ? 0.45 : 0.38;
  return {
    background: `hsl(${hsl.h.toFixed(0)} ${hsl.s.toFixed(0)}% ${hsl.l.toFixed(0)}% / ${fillAlpha})`,
    boxShadow: 'inset 0 1px 0 hsl(0 0% 100% / 0.16), inset 0 0 0 1px hsl(0 0% 100% / 0.06), 0 20px 44px rgba(0,0,0,0.55)',
  };
}

// Shared by both the visual layer (which draws the popped card here) and
// the hit layer's mobile arrow (which has to point at the popped card's
// actual on-screen position, not the tile's original pre-pop corner) --
// computing this in two places previously let them drift apart whenever a
// tile grew left/up instead of the default right/down.
export function getPopBounds(x: number, y: number, w: number, h: number, panelWidth: number, panelHeight: number) {
  const popW = Math.max(w, POPPED_MIN_WIDTH);
  const popH = Math.max(h, POPPED_MIN_HEIGHT);
  const growLeft = x + w / 2 > panelWidth / 2;
  const growUp = y + h / 2 > panelHeight / 2;
  const popX = growLeft ? x - (popW - w) : x;
  const popY = growUp ? y - (popH - h) : y;
  return { popX, popY, popW, popH };
}

export type ArrowKey = 'ArrowUp' | 'ArrowDown' | 'ArrowLeft' | 'ArrowRight';

export interface TileInfo {
  tile: HeatmapTile;
  x: number;
  y: number;
  w: number;
  h: number;
  pct: number | null;
  background: string;
  tickerLabel: string | null;
  showPct: boolean;
}

// Tab order alone isn't spatially meaningful in a treemap -- it follows
// squarify's internal leaf order, not visual position -- so arrow keys
// need their own geometry-aware nav. Candidates are filtered to tiles
// whose center actually lies in the pressed direction from `from`, then
// scored so the perpendicular offset counts far more than the along-axis
// distance: this makes a same-row/column neighbor win over a diagonal one
// even when the diagonal tile is technically closer in raw distance,
// which is how a real 2D grid nav is expected to feel.
export function nearestTileInDirection(from: TileInfo, key: ArrowKey, infos: TileInfo[]): TileInfo | null {
  const fromCx = from.x + from.w / 2;
  const fromCy = from.y + from.h / 2;
  let best: TileInfo | null = null;
  let bestScore = Infinity;
  for (const info of infos) {
    if (info === from) continue;
    const dx = info.x + info.w / 2 - fromCx;
    const dy = info.y + info.h / 2 - fromCy;
    let primary: number;
    let perpendicular: number;
    if (key === 'ArrowRight') {
      if (dx <= 0) continue;
      primary = dx;
      perpendicular = dy;
    } else if (key === 'ArrowLeft') {
      if (dx >= 0) continue;
      primary = -dx;
      perpendicular = dy;
    } else if (key === 'ArrowDown') {
      if (dy <= 0) continue;
      primary = dy;
      perpendicular = dx;
    } else {
      if (dy >= 0) continue;
      primary = -dy;
      perpendicular = dx;
    }
    const score = primary + Math.abs(perpendicular) * 3;
    if (score < bestScore) {
      bestScore = score;
      best = info;
    }
  }
  return best;
}

let measureCanvas: HTMLCanvasElement | null = null;

// Real pixel width of `text` at `font`, via an offscreen canvas -- lets the
// label-visibility check below be exact per-ticker instead of a guessed
// area/width threshold. This is what actually fixes the "single letter +
// ellipsis" artifact: a tile can clear an area or width threshold while
// still being too narrow for its *specific* ticker string (e.g. "FRANBANK"
// vs "OF"), which a blanket threshold can't account for.
export function measureTextWidth(text: string, font: string): number {
  if (!measureCanvas) measureCanvas = document.createElement('canvas');
  const ctx = measureCanvas.getContext('2d');
  if (!ctx) return text.length * 8; // crude fallback; not expected in a real browser
  ctx.font = font;
  return ctx.measureText(text).width;
}

// Finds the longest ticker prefix (plus a trailing ellipsis) that fits
// within `availableWidth`, falling back to the full ticker if it already
// fits, or null if not even MIN_TICKER_CHARS + an ellipsis fits.
export function fitTickerLabel(ticker: string, availableWidth: number, font: string): string | null {
  if (measureTextWidth(ticker, font) <= availableWidth) return ticker;
  for (let len = ticker.length - 1; len >= MIN_TICKER_CHARS; len--) {
    const candidate = `${ticker.slice(0, len)}…`;
    if (measureTextWidth(candidate, font) <= availableWidth) return candidate;
  }
  return null;
}

/** Folds every tile past the top `cap` (ranked by `sizeValue`, descending)
 * into one sentinel tile keyed `moreKey`, so the long unlabelable tail packs
 * into the treemap as a single "+N more" leaf. Its `name` is "<N> more" and
 * its `liquidity_elix` is the folded group's summed liquidity (for the
 * "% of liquidity" readout); every pct field is null. */
export function foldTail(
  tiles: HeatmapTile[],
  cap: number,
  sizeValue: (t: HeatmapTile) => number,
  moreKey: string,
): { shown: HeatmapTile[]; more: HeatmapTile | null } {
  if (tiles.length <= cap + 1) return { shown: tiles, more: null };
  const sorted = [...tiles].sort((a, b) => sizeValue(b) - sizeValue(a));
  const folded = sorted.slice(cap);
  return {
    shown: sorted.slice(0, cap),
    more: {
      ticker: moreKey,
      name: `${folded.length} more`,
      price: null,
      liquidity_elix: folded.reduce((sum, t) => sum + (t.liquidity_elix ?? 0), 0),
      pct_change_1h: null, pct_change_6h: null, pct_change_12h: null, pct_change_1d: null,
      pct_change_7d: null, pct_change_30d: null, pct_change_all: null,
    },
  };
}
