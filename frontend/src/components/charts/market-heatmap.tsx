import { useEffect, useId, useMemo, useRef, useState } from 'react';
import { Link } from 'react-router-dom';
import { motion } from 'motion/react';
import { ParentSize } from '@visx/responsive';
import { Treemap, hierarchy, treemapSquarify } from '@visx/hierarchy';
import type { HeatmapTile } from '@/types/api';
import { fmt } from '@/lib/format';
import { useIsMobile } from '@/lib/use-is-mobile';
import { type TimeframeKey } from '@/lib/timeframe';
import { useSettings } from '@/lib/use-settings';
import { TimeframePills } from './timeframe-pills';
import {
  type TileInfo,
  GREY, RED, GREEN,
  medianOrFallback, percentileOrFallback, hslToString, tileStyle, poppedStyle,
  getPopBounds, nearestTileInDirection, fitTickerLabel, foldTail,
} from '@/components/charts/market-heatmap-utils';

// Reuses the price chart's own TimeframeKey (lib/timeframe.ts) instead of a
// separately-declared identical union -- the two used to drift apart from
// each other's default (the heatmap kept its own localStorage-persisted
// window, entirely disconnected from the site-wide "Default chart
// timeframe" setting every PriceGlowChart caller already honors).
type Window = TimeframeKey;
type PctField =
  | 'pct_change_10min'
  | 'pct_change_30min'
  | 'pct_change_1h'
  | 'pct_change_3h'
  | 'pct_change_6h'
  | 'pct_change_12h'
  | 'pct_change_1d'
  | 'pct_change_7d'
  | 'pct_change_30d'
  | 'pct_change_60d'
  | 'pct_change_3m'
  | 'pct_change_6m'
  | 'pct_change_1y'
  | 'pct_change_all';

// Exhaustive over TimeframeKey by construction -- a new key added to
// lib/timeframe.ts without a field here is a type error, not a silent
// undefined tile colour.
const WINDOW_FIELD: Record<Window, PctField> = {
  '10MIN': 'pct_change_10min',
  '30MIN': 'pct_change_30min',
  '1H': 'pct_change_1h',
  '3H': 'pct_change_3h',
  '6H': 'pct_change_6h',
  '12H': 'pct_change_12h',
  '1D': 'pct_change_1d',
  '7D': 'pct_change_7d',
  '30D': 'pct_change_30d',
  '60D': 'pct_change_60d',
  '3M': 'pct_change_3m',
  '6M': 'pct_change_6m',
  '1Y': 'pct_change_1y',
  ALL: 'pct_change_all',
};

// Ticker label fonts, matching the `font-mono font-medium text-[12px]`
// (desktop) / `text-[10.5px]` (mobile) classes applied to the rendered label
// below -- kept in sync by hand, since canvas measureText needs a real font
// string, not a CSS class. Mobile gets its own smaller size so a higher
// MOBILE_TILE_CAP (see below) still leaves room for labels on the now-
// smaller tiles, rather than shrinking the tiles but keeping desktop-sized
// text that no longer fits.
const TICKER_FONT_DESKTOP = '500 12px "IBM Plex Mono", ui-monospace, monospace';
const TICKER_FONT_MOBILE = '500 10.5px "IBM Plex Mono", ui-monospace, monospace';
const LABEL_PADDING_X = 16; // px -- horizontal p-1.5 (12px) plus a small safety margin
// Two separate height thresholds rather than one: a tile can be wide
// enough for the ticker text but too short for both the ticker AND the
// pct line, and previously showed neither -- MIN_TICKER_HEIGHT alone lets
// it show just the ticker. This was the main reason "plenty of tiles that
// could clearly fit a title" were showing nothing at all. Mobile gets
// shorter thresholds to match its smaller font (see TICKER_FONT_MOBILE).
const MIN_TICKER_HEIGHT = 30; // px -- one line (ticker) plus padding
const MIN_PCT_HEIGHT = 44; // px -- ticker + pct lines plus padding
const MOBILE_MIN_TICKER_HEIGHT = 24;
const MOBILE_MIN_PCT_HEIGHT = 36;
// Floor every tile's sizing value at this fraction of the largest ticker's
// value, so the smallest real tickers still get *some* area rather than
// shrinking toward zero under sqrt sizing. Actual label visibility is still
// gated per-tile by the width/height checks above (measured against each
// ticker's real text width), since area alone doesn't guarantee a tile is
// wide enough for its specific ticker string.
// Liquidity mode's floor was lowered from an earlier 0.1 (see issue #161):
// since treemap area is conserved, letting the smallest-liquidity tail
// shrink further into small "blobs" hands that freed-up area to the
// biggest tiles, which is exactly what more room for their labels needs.
// Movers mode keeps the original 0.1 -- it already has separate
// outlier-safe median-anchoring (see minValue below, issue #68), and
// wasn't part of this request.
const MIN_TILE_VALUE_RATIO_LIQUIDITY = 0.05;
const MIN_TILE_VALUE_RATIO_MOVERS = 0.1;
// Movers mode only: cap each tile's size value at this multiple of the
// 90th-percentile mover. A micro-price token can post an absurd pct change
// (+2,389,729,506% seen live, off a near-zero base) that, even after sqrt,
// swallows the entire map. Anchoring on p90 rather than the median keeps
// the cap tracking the top of the realistic mover distribution as its
// magnitude shifts across timeframes (a 1H median move is ~1-3%, an
// all-time one is enormous) -- a median-times-constant cap only clears
// genuine +300% movers when the median lands in a lucky range, otherwise
// it reproduces the #68 tie-at-the-ceiling failure. This is NOT the old
// CLAMP_PCT attempt (#68), which clamped at colour's flat 20% ceiling so
// every real mover tied at one size.
const MOVERS_CAP_P90_MULT = 4;
// squarify's default target aspect ratio is the golden ratio (~1.618:1),
// not square -- that's fine for a handful of big tiles, but once it's
// packing the long tail of many similarly (floor-)sized small tickers into
// whatever narrow leftover space remains, that target let it produce tall
// 1-per-row slivers instead of forcing near-square cells. Pinning the
// target to 1 (square) makes squarify break rows/columns sooner, which
// both reads better and leaves more tiles wide enough to clear the
// ticker-label width check.
const TREEMAP_TILE = treemapSquarify.ratio(1);
const GROW_TRANSITION =
  'left 0.45s cubic-bezier(0.16,1,0.3,1), top 0.45s cubic-bezier(0.16,1,0.3,1), width 0.45s cubic-bezier(0.16,1,0.3,1), height 0.45s cubic-bezier(0.16,1,0.3,1)';
// A separate, slower position/size transition used ONLY while the whole grid
// is reflowing after a liquidity<->movers toggle -- GROW_TRANSITION above
// stays snappy for hover-pop (a quick per-tile preview respond to cursor
// movement wants to feel immediate). A full re-layout is a different kind of
// motion: every tile moves/resizes at once, so it reads better slower and
// with a gentler ease-out -- easeOutExpo's control points (see
// GROW_TRANSITION) front-load almost all the motion into the first ~30% of
// the duration, leaving a barely-perceptible crawl for the rest, which
// disappears entirely at a short duration. easeOutCubic spreads the
// deceleration across the whole duration instead, so the "settle" is
// actually visible rather than implied.
const MODE_SETTLE_TRANSITION =
  'left 0.7s cubic-bezier(0.33,1,0.68,1), top 0.7s cubic-bezier(0.33,1,0.68,1), width 0.7s cubic-bezier(0.33,1,0.68,1), height 0.7s cubic-bezier(0.33,1,0.68,1)';
// How long MODE_SETTLE_TRANSITION stays active after a sizeMode toggle --
// matched to that transition's own duration (plus a hair of slack) so it
// reverts to the snappier hover transition right as the reflow finishes,
// not mid-motion.
const MODE_SETTLE_MS = 720;
const GLASS_TRANSITION =
  'background-color 0.45s cubic-bezier(0.16,1,0.3,1), backdrop-filter 0.45s cubic-bezier(0.16,1,0.3,1), box-shadow 0.45s cubic-bezier(0.16,1,0.3,1), filter 0.32s ease';
// On narrow viewports there simply isn't room to render 45+ tickers
// legibly -- treemaps are a wide-format visualization, and no amount of
// label-fitting logic fixes that. Cap to the top tickers by liquidity
// (the ones actually worth scanning at a glance) with an explicit toggle
// to see the rest, rather than silently cramming everything in. Desktop
// now folds its tail too (DESKTOP_TILE_CAP below); both expand in place via
// the folded "+N more" tile.
// Raised from an earlier 12 now that three things compound to make smaller
// tiles legible: the square-biased squarify tiling (TREEMAP_TILE above),
// the smaller mobile font/thresholds above, and a shorter mobile aspect
// ratio (see MOBILE_ASPECT_RATIO) -- verified live against a real ~390px
// viewport that most of these 20 still clear the label-width threshold.
const MOBILE_TILE_CAP = 20;
// Desktop folds its long tail too (the refined pass): past roughly the top
// 40 the tiles were unlabeled near-identical circles filling half the map --
// texture, not data. The folded tokens become one "+N more" tile (its own
// share of liquidity stated on it) that expands the full map in place.
const DESKTOP_TILE_CAP = 40;
// Sentinel ticker for that folded tile -- not a real token, never linked.
const MORE_KEY = '__more__';
// Was width * 1.3 -- taller than desktop's 0.45 to give squarify enough
// area on a narrow screen, but that produced a panel tall enough that only
// ~11 of the (then-)12 capped tiles were visible without scrolling. Now
// that the cap is higher (20) and each tile is individually smaller, the
// panel doesn't need to be as tall to give squarify workable area.
const MOBILE_ASPECT_RATIO = 1.05;
// How long the cursor sits still (while a tile is popped) before it hides
// -- on a small popped card the cursor itself can sit right on top of the
// newly-revealed text with nowhere to move without leaving the tile's
// (deliberately unchanged, see below) original hit region.
const CURSOR_IDLE_HIDE_MS = 1000;
const ARROW_SIZE = 22; // px
// How long a tile's "just updated" ring flash lasts -- see the pulse
// effect in the component body. Slower than GROW_TRANSITION (0.45s) since
// this needs to be noticeable at a glance, not just a hover-response cue.
const PULSE_DURATION_MS = 700;

type HeatmapNode = HeatmapTile | { children: HeatmapTile[] };

// "liquidity" sizes by liquidity_elix; "movers" by the ABSOLUTE pct change
// of the selected window (see the root memo below for why).
function sizeValueOf(t: HeatmapTile, sizeMode: 'liquidity' | 'movers', win: Window): number {
  return sizeMode === 'movers' ? Math.abs(t[WINDOW_FIELD[win]] ?? 0) : (t.liquidity_elix ?? 0);
}

type MarketHeatmapProps = {
  tiles: HeatmapTile[];
  /** Base path for a tile's drill-through navigation target (both the
   * desktop <Link> and the mobile arrow) -- defaults to '/obsidian/token'
   * (the Obsidian dashboard's crypto token detail route, since the
   * LogoSwitcher mode re-route moved it under /obsidian -- issue #244,
   * this default had gone stale as plain '/token'). The Stock dashboard
   * passes '/stocks' so tiles there navigate to the stock detail page
   * instead of the (data-less, for a stock ticker) crypto one. */
  linkBase?: string;
  /** UI label for the size-mode toggle's non-"movers" option and the
   * hover-tooltip's size-metric row -- defaults to 'liquidity'. The Stock
   * dashboard passes 'market cap', since tile size there is sized by
   * market_cap (still carried over the wire in the liquidity_elix field,
   * which stays unchanged -- this only affects displayed copy). */
  sizeLabel?: string;
  /** Initial window, driven by the user's "Default chart timeframe"
   * setting -- same prop/re-sync pattern as PriceGlowChart's own
   * `defaultTimeframe` (that setting loads async, after first mount, so a
   * plain useState initializer alone would miss it). Defaults to '7D',
   * matching every other chart's own fallback while the setting is still
   * loading or the caller hasn't wired one up. Previously seeded from a
   * heatmap-only localStorage key, entirely disconnected from this
   * setting -- removed in favor of the one site-wide default every other
   * chart already follows. */
  defaultTimeframe?: Window;
};

export function MarketHeatmap({
  tiles,
  linkBase = '/obsidian/token',
  sizeLabel = 'liquidity',
  defaultTimeframe = '7D',
}: MarketHeatmapProps) {
  const [win, setWin] = useState<Window>(defaultTimeframe);
  const sizeModePillLayoutId = useId();
  const [sizeMode, setSizeMode] = useState<'liquidity' | 'movers'>('liquidity');
  const [modeTransitioning, setModeTransitioning] = useState(false);
  const [hovered, setHovered] = useState<string | null>(null);
  const [showAll, setShowAll] = useState(false);
  const [cursorHidden, setCursorHidden] = useState(false);
  const [pulsing, setPulsing] = useState<Set<string>>(new Set());
  const isMobile = useIsMobile();
  // Shares the ['settings'] React Query cache with every other useSettings()
  // consumer, so calling it here costs no extra request.
  const { enabledTimeframes } = useSettings();
  const anyHovered = hovered !== null;
  const idleTimerRef = useRef<number | null>(null);
  const modeSettleTimerRef = useRef<number | null>(null);
  const tileRefs = useRef<Map<string, HTMLElement>>(new Map());
  const prevTilesRef = useRef<Map<string, { price: number | null; pct: number | null }> | null>(null);
  const prevWinRef = useRef(win);

  // Swaps in MODE_SETTLE_TRANSITION for the duration of the reflow, then
  // hands control back to the normal (faster) hover transition -- see
  // MODE_SETTLE_TRANSITION above for why the two are kept separate.
  const handleSizeModeChange = (mode: 'liquidity' | 'movers') => {
    if (mode === sizeMode) return;
    setSizeMode(mode);
    setModeTransitioning(true);
    if (modeSettleTimerRef.current) window.clearTimeout(modeSettleTimerRef.current);
    modeSettleTimerRef.current = window.setTimeout(() => setModeTransitioning(false), MODE_SETTLE_MS);
  };

  useEffect(() => {
    return () => {
      if (modeSettleTimerRef.current) window.clearTimeout(modeSettleTimerRef.current);
    };
  }, []);

  // Re-applies once `defaultTimeframe` actually resolves (it starts at the
  // '7D' fallback and updates once the async settings fetch lands) --
  // mirrors PriceGlowChart's identical resync effect. Only fires again on
  // a genuine prop-value change, so it won't stomp a manual pill click
  // made after the setting has already loaded.
  useEffect(() => {
    setWin(defaultTimeframe);
  }, [defaultTimeframe]);

  // Poll refreshes hand down a brand-new `tiles` array every time (react
  // query's refetch), whether or not anything actually changed -- diff
  // against the previous poll's values (for whichever field is currently
  // displayed) so only tickers that genuinely moved get a pulse, not the
  // whole grid on every tick. Guarded on `winChanged` because switching
  // timeframes changes what "pct" means for every tile at once; that's a
  // user action, not a live update, and shouldn't flash the whole map --
  // resync the baseline silently instead.
  useEffect(() => {
    const winChanged = prevWinRef.current !== win;
    prevWinRef.current = win;
    const snapshot = new Map(
      tiles.map((tile) => [tile.ticker, { price: tile.price, pct: tile[WINDOW_FIELD[win]] ?? null }]),
    );
    if (!winChanged && prevTilesRef.current) {
      const changed = new Set<string>();
      for (const [ticker, next] of snapshot) {
        const before = prevTilesRef.current.get(ticker);
        if (before && (before.price !== next.price || before.pct !== next.pct)) changed.add(ticker);
      }
      if (changed.size > 0) {
        setPulsing(changed);
        prevTilesRef.current = snapshot;
        const timer = window.setTimeout(() => setPulsing(new Set()), PULSE_DURATION_MS);
        return () => window.clearTimeout(timer);
      }
    }
    prevTilesRef.current = snapshot;
  }, [tiles, win]);

  // Auto-hide the cursor after it sits still for a bit while a tile is
  // popped -- on a small popped card there's nowhere to move the cursor
  // without leaving the tile's (deliberately unchanged) original hit
  // region, so it ends up sitting right on top of the newly-revealed text
  // with no way to see past it. Only meaningful on desktop (touch has no
  // persistent cursor) and only while something is actually popped.
  useEffect(() => {
    if (!anyHovered) {
      setCursorHidden(false);
      if (idleTimerRef.current) window.clearTimeout(idleTimerRef.current);
    }
  }, [anyHovered]);

  const handleMouseMove = () => {
    if (isMobile) return;
    setCursorHidden(false);
    if (idleTimerRef.current) window.clearTimeout(idleTimerRef.current);
    if (anyHovered) {
      idleTimerRef.current = window.setTimeout(() => setCursorHidden(true), CURSOR_IDLE_HIDE_MS);
    }
  };

  // Folding a single tile into a "+1 more" tile would save nothing, hence +1.
  const tileCap = isMobile ? MOBILE_TILE_CAP : DESKTOP_TILE_CAP;
  const isCapped = !showAll && tiles.length > tileCap + 1;
  const { visibleTiles, moreTile } = useMemo(() => {
    if (!isCapped) return { visibleTiles: tiles, moreTile: null };
    const { shown, more } = foldTail(tiles, tileCap, (t) => sizeValueOf(t, sizeMode, win), MORE_KEY);
    return { visibleTiles: shown, moreTile: more };
  }, [tiles, isCapped, tileCap, sizeMode, win]);
  const totalLiquidity = useMemo(() => tiles.reduce((sum, t) => sum + (t.liquidity_elix ?? 0), 0), [tiles]);

  const root = useMemo(() => {
    // Two lenses on the same data: "liquidity" (what's big/important in
    // the market) sizes by liquidity_elix as before; "movers" (what's
    // moving the most right now) sizes by the ABSOLUTE value of the
    // currently selected window's pct change, so a huge loser reads just
    // as large as a huge gainer -- a signed/gains-only version would skew
    // the whole map green, since every loser would shrink toward the
    // floor regardless of how badly it dropped. Movers mode depends on
    // `win` too: switching timeframes changes what "biggest mover" means.
    // Unclamped at the low end -- sizeValue is allowed to span orders of
    // magnitude just like liquidity_elix already does below, so a token
    // up +2500% really does read as one of the biggest tiles on the map,
    // same as a whale token's liquidity would in Liquidity mode -- but
    // bounded at the top by a p90-anchored ceiling (see maxSqrtValue
    // below), because an unbounded ceiling let a single micro-price token
    // posting a billions-of-percent change swallow the whole map. An
    // earlier version instead clamped sizeValue to CLAMP_PCT (matching
    // colour's flat ceiling): that backfired -- every ticker at or past
    // 20% tied at the exact same size, so a +336% mover and a -26% mover
    // became visually identical, and real movers competing at that single
    // ceiling value left much less proportional area for everything else
    // (see the internal design notes
    // (#68) for the original bug, reported again live after that clamp
    // shipped, and again after an unbounded ceiling shipped).
    const sizeValue = (t: HeatmapTile): number => sizeValueOf(t, sizeMode, win);
    // Both metrics can span orders of magnitude -- sqrt compresses the
    // dynamic range (preserving rank order and relative size) so tiles
    // across the board can read as close-to-square. This only affects
    // treemap layout area; displayed pct/liquidity/price values are
    // untouched. squarify also builds rows in child order, so the values
    // still need an explicit descending sort -- sqrt sizing alone isn't
    // enough to get good aspect ratios.
    const allSizeValues = visibleTiles.map((t) => sizeValue(t));
    const maxValue = Math.max(0, ...allSizeValues);
    // Movers mode's floor anchors on the MEDIAN of tickers that actually
    // moved, not the single biggest one -- a lone +2500% pump is real,
    // but it shouldn't set the floor for the other 40 tickers the way a
    // max-anchored floor did (that's the root cause of #68). Liquidity's
    // spread doesn't have this single-extreme-outlier problem in
    // practice, so it keeps the original max-anchored floor unchanged.
    // Falls back to maxValue if every visible tile is null/flat (nothing
    // to take a median of).
    const minValue =
      sizeMode === 'movers'
        ? Math.sqrt(medianOrFallback(allSizeValues, maxValue)) * MIN_TILE_VALUE_RATIO_MOVERS
        : Math.sqrt(maxValue) * MIN_TILE_VALUE_RATIO_LIQUIDITY;
    // Ceiling (movers only) -- anchored on the 90th-percentile mover so one
    // artificially-inflated pct can't dominate the layout, while genuine
    // big movers below MOVERS_CAP_P90_MULT * p90 keep their true relative
    // sizes. p90 tracks the realistic distribution across timeframes in a
    // way a median multiple doesn't (see MOVERS_CAP_P90_MULT). Falls back
    // to maxValue when nothing moved. No cap in liquidity mode:
    // liquidity_elix's spread is real, not a display artifact.
    const maxSqrtValue =
      sizeMode === 'movers'
        ? Math.sqrt(percentileOrFallback(allSizeValues, 0.9, maxValue) * MOVERS_CAP_P90_MULT)
        : Infinity;
    const clamp = (t: HeatmapTile) => Math.min(Math.max(Math.sqrt(sizeValue(t)), minValue), maxSqrtValue);
    // The folded tile is sized at twice the smallest shown tile: big enough
    // for its two-line label, never competing with the named tokens.
    const moreValue = moreTile ? 2 * Math.min(...visibleTiles.map(clamp)) : 0;
    return hierarchy<HeatmapNode>({ children: moreTile ? [...visibleTiles, moreTile] : visibleTiles })
      .sum((d) => ('liquidity_elix' in d ? (d.ticker === MORE_KEY ? moreValue : clamp(d)) : 0))
      // squarify packs in child order, so pinning the folded tile last puts
      // it at the end of the map instead of wherever its size would rank.
      .sort((a, b) => {
        const aMore = 'ticker' in a.data && a.data.ticker === MORE_KEY;
        const bMore = 'ticker' in b.data && b.data.ticker === MORE_KEY;
        return aMore !== bMore ? (aMore ? 1 : -1) : (b.value ?? 0) - (a.value ?? 0);
      });
  }, [visibleTiles, moreTile, sizeMode, win]);

  if (tiles.length === 0) {
    return (
      <div className="flex h-[220px] items-center justify-center text-[13px] text-muted-foreground">
        not enough data yet
      </div>
    );
  }

  return (
    <div>
      {/* Sizing lens toggle -- lives here rather than in the Panel's static
          "size · liquidity" corner seal (dashboard.tsx), since that seal
          has no state of its own and lifting sizeMode up through it would
          mean routing state through a generic wrapper component just to
          display it. The seal's copy was loosened to just "size" so it
          doesn't go stale once this can say "movers" too. */}
      {/* Same `.tabs`/`.tab` chrome as the price chart's own timeframe pills
          (price-glow-chart.tsx) -- mono, uppercase, a quiet ivory active
          pill via a sliding `motion.span` -- instead of the old
          bg-foreground/text-background toggle, for one consistent pill
          idiom across the app's chart controls. */}
      {/* `.tabs` is `display: inline-flex` (index.css), so `mx-auto` alone
          (an inline-level box has no auto-centered margin) won't center
          it -- same reason price-glow-chart.tsx's own pill row sits inside
          a separate `flex justify-center` wrapper rather than relying on
          `.tabs` to center itself. */}
      <div className="mb-4 flex justify-center">
      <div className="tabs">
        {(['liquidity', 'movers'] as const).map((mode) => {
          const selected = sizeMode === mode;
          return (
            <button
              aria-pressed={selected}
              aria-selected={selected}
              className="tab relative shrink-0"
              key={mode}
              onClick={() => handleSizeModeChange(mode)}
              style={selected ? { background: 'transparent', boxShadow: 'none' } : undefined}
              type="button"
            >
              {selected && (
                <motion.span
                  className="absolute inset-0 -z-10 rounded-[7px] bg-foreground/[0.08]"
                  layoutId={sizeModePillLayoutId}
                  transition={{ type: 'spring', stiffness: 500, damping: 38 }}
                />
              )}
              {mode === 'liquidity' ? sizeLabel : mode}
            </button>
          );
        })}
      </div>
      </div>
      <ParentSize>
        {({ width }) => {
          // Mobile still needs a taller aspect ratio than desktop's wide
          // 0.45 to give squarify enough total area to work with instead of
          // a short, cramped strip -- see MOBILE_ASPECT_RATIO above for why
          // it's shorter than it used to be.
          const height = isMobile
            ? Math.max(320, Math.round(width * MOBILE_ASPECT_RATIO))
            : Math.max(220, Math.round(width * 0.45));

          return (
            <Treemap root={root} size={[width, height]} tile={TREEMAP_TILE} round paddingInner={2}>
              {(treemap) => {
                const tickerFont = isMobile ? TICKER_FONT_MOBILE : TICKER_FONT_DESKTOP;
                const minTickerHeight = isMobile ? MOBILE_MIN_TICKER_HEIGHT : MIN_TICKER_HEIGHT;
                const minPctHeight = isMobile ? MOBILE_MIN_PCT_HEIGHT : MIN_PCT_HEIGHT;
                const tileInfos: TileInfo[] = treemap.leaves().map((leaf) => {
                  const tile = leaf.data as HeatmapTile;
                  const w = leaf.x1 - leaf.x0;
                  const h = leaf.y1 - leaf.y0;
                  const pct = tile[WINDOW_FIELD[win]] ?? null;
                  const { background } = tileStyle(pct);
                  const tickerLabel =
                    h >= minTickerHeight ? fitTickerLabel(tile.ticker, w - LABEL_PADDING_X, tickerFont) : null;
                  const showPct = tickerLabel !== null && h >= minPctHeight;
                  return { tile, x: leaf.x0, y: leaf.y0, w, h, pct, background, tickerLabel, showPct };
                });

                return (
                  <div
                    className="relative"
                    onMouseMove={handleMouseMove}
                    style={{ width, height, cursor: cursorHidden ? 'none' : undefined }}
                  >
                    {/* Visual layer: fully decorative, pointer-events disabled. A
                  popped tile grows and can visually overlap a neighbor here
                  -- that's fine, since none of this layer ever receives
                  pointer events. The separate hit layer below (which never
                  resizes) is what the cursor actually interacts with. */}
              {tileInfos.map((info) => {
                if (info.tile.ticker === MORE_KEY) {
                  const share = totalLiquidity > 0 ? ((info.tile.liquidity_elix ?? 0) / totalLiquidity) * 100 : null;
                  return (
                    <div
                      aria-hidden="true"
                      className="absolute flex flex-col justify-end overflow-hidden rounded-[4px] border p-1.5 font-mono"
                      key={MORE_KEY}
                      style={{
                        left: info.x, top: info.y, width: info.w, height: info.h, zIndex: 1,
                        borderColor: 'hsl(220 30% 72% / .16)',
                        filter: anyHovered ? 'brightness(0.55)' : undefined,
                        transition: `${modeTransitioning ? MODE_SETTLE_TRANSITION : GROW_TRANSITION}, ${GLASS_TRANSITION}`,
                      }}
                    >
                      <div className={`truncate font-medium text-foreground ${isMobile ? 'text-[10.5px]' : 'text-[12px]'}`}>
                        +{info.tile.name}
                      </div>
                      {info.h >= minPctHeight && (
                        <div className={`leading-tight tabular-nums text-muted-foreground ${isMobile ? 'text-[9px]' : 'text-[10px]'}`}>
                          {sizeMode === 'movers' || share === null ? 'smaller moves' : `${share < 0.1 ? '<0.1' : share.toFixed(1)}% of ${sizeLabel}`}
                        </div>
                      )}
                    </div>
                  );
                }
                const isHovered = hovered === info.tile.ticker;
                const popped = isHovered ? poppedStyle(info.pct) : null;
                // Grow away from whichever edge the tile is closest to,
                // rather than always toward bottom-right -- a tile in the
                // right half of the grid growing rightward (the old fixed
                // behavior) routinely pushed the popped card past the
                // panel's own right edge. Growing inward instead keeps it
                // inside the panel in the common case. Hit-testing is
                // unaffected either way, since it's pinned to `info.x/y/w/h`
                // (the tile's original bounds) regardless of which
                // direction the visual card grows.
                const { popX, popY, popW, popH } = getPopBounds(info.x, info.y, info.w, info.h, width, height);
                return (
                  <div
                    aria-hidden="true"
                    className="absolute overflow-hidden rounded-[4px]"
                    key={info.tile.ticker}
                    style={{
                      left: isHovered ? popX : info.x,
                      top: isHovered ? popY : info.y,
                      width: isHovered ? popW : info.w,
                      height: isHovered ? popH : info.h,
                      zIndex: isHovered ? 2 : 1,
                      background: popped ? popped.background : info.background,
                      boxShadow: popped?.boxShadow,
                      backdropFilter: popped ? 'blur(24px) saturate(1.4)' : undefined,
                      WebkitBackdropFilter: popped ? 'blur(24px) saturate(1.4)' : undefined,
                      filter: !isHovered && anyHovered ? 'brightness(0.55) saturate(0.7)' : undefined,
                      transition: `${modeTransitioning ? MODE_SETTLE_TRANSITION : GROW_TRANSITION}, ${GLASS_TRANSITION}`,
                    }}
                  >
                    {/* "Just updated" flash -- a separate overlay rather than
                        touching this tile's own filter/box-shadow, which
                        already carry the hover-dim and momentum-glow effects
                        and would otherwise fight a pulse animation for the
                        same CSS properties. Neutral white on purpose: green/
                        red already means gain/loss, so a colored flash here
                        would double up on that meaning instead of just
                        signaling "this changed". */}
                    {pulsing.has(info.tile.ticker) && (
                      <div aria-hidden="true" className="pointer-events-none absolute inset-0 heatmap-pulse-ring" />
                    )}
                    <div className="flex h-full flex-col justify-end p-1.5">
                      {(info.tickerLabel !== null || isHovered) && (
                        <div
                          className={`truncate font-mono font-medium leading-tight text-foreground ${isMobile ? 'text-[10.5px]' : 'text-[12px]'}`}
                        >
                          {isHovered ? info.tile.ticker : info.tickerLabel}
                        </div>
                      )}
                      {(info.showPct || isHovered) && info.pct !== null && (
                        <div
                          className={`font-mono tabular-nums text-foreground ${isMobile ? 'text-[9px]' : 'text-[10px]'}`}
                        >
                          {/* Full foreground, not /85 (#127): at /85 the
                              strongest green fills (>= ~+18%) dropped this
                              9-10px line to 4.0:1, under AA's 4.5. */}
                          {info.pct >= 0 ? '+' : ''}
                          {info.pct.toFixed(1)}%
                        </div>
                      )}
                      {/* Only mounted at all while popped -- previously this
                          was always in the DOM with opacity:0 to fade in, but
                          opacity doesn't remove an element from layout: the
                          invisible block was silently eating real height in
                          this flex column and pushing the ticker/pct lines
                          above it up past the top edge (clipped by this
                          tile's own overflow-hidden) on most non-popped
                          tiles -- exactly why "plenty of tiles that could
                          fit a title" were showing nothing. A popped tile is
                          always >= POPPED_MIN_HEIGHT, comfortably big enough
                          that this can just appear without its own fade. */}
                      {isHovered && (
                        <div className="mt-1.5 space-y-0.5 font-mono text-[11px] text-muted-foreground">
                          <div className="flex justify-between gap-4">
                            <span>price</span>
                            <span className="text-foreground">{fmt(info.tile.price, 4)}</span>
                          </div>
                          <div className="flex justify-between gap-4">
                            <span>{sizeLabel}</span>
                            <span className="text-foreground">{fmt(info.tile.liquidity_elix)}</span>
                          </div>
                          <div className="flex justify-between gap-4">
                            <span>{win.toLowerCase()}</span>
                            <span className="text-foreground">
                              {info.pct !== null ? `${info.pct >= 0 ? '+' : ''}${info.pct.toFixed(1)}%` : 'no data'}
                            </span>
                          </div>
                        </div>
                      )}
                    </div>
                  </div>
                );
              })}

              {/* Hit layer: always the tile's ORIGINAL (pre-pop) bounds,
                  never resized, always on top. This is what actually
                  decides which tile is "under the cursor" -- decoupling it
                  from the visual layer above means a popped tile visually
                  overlapping a neighbor never steals that neighbor's
                  hover/click: the cursor always belongs to whichever
                  original cell it's physically over. */}
              {tileInfos.map((info) => {
                const { tile } = info;
                if (tile.ticker === MORE_KEY) {
                  return (
                    <button
                      aria-label={`Show all ${tiles.length} tokens (${tile.name} hidden)`}
                      className="absolute rounded-[4px]"
                      key={MORE_KEY}
                      onClick={() => setShowAll(true)}
                      onKeyDown={(e) => {
                        if (e.key === 'ArrowUp' || e.key === 'ArrowDown' || e.key === 'ArrowLeft' || e.key === 'ArrowRight') {
                          e.preventDefault();
                          const next = nearestTileInDirection(info, e.key, tileInfos);
                          if (next) tileRefs.current.get(next.tile.ticker)?.focus();
                        }
                      }}
                      ref={(el) => {
                        if (el) tileRefs.current.set(MORE_KEY, el);
                        else tileRefs.current.delete(MORE_KEY);
                      }}
                      style={{ left: info.x, top: info.y, width: info.w, height: info.h, zIndex: 10 }}
                      type="button"
                    />
                  );
                }
                const isHovered = hovered === tile.ticker;
                const to = `${linkBase}/${encodeURIComponent(tile.ticker)}`;
                const label = `${tile.name} · ${info.pct !== null ? `${info.pct >= 0 ? '+' : ''}${info.pct.toFixed(1)}%` : 'no data'}`;

                // `key` deliberately isn't part of this object -- React warns
                // (and in future versions will error) on spreading a props
                // object that contains `key`, since key has to be seen
                // directly on the JSX element to do its reconciliation job.
                // Passed explicitly at each usage site below instead.
                const commonProps = {
                  'aria-label': label,
                  className: 'absolute text-inherit no-underline',
                  onBlur: () => !isMobile && setHovered((cur) => (cur === tile.ticker ? null : cur)),
                  onFocus: () => !isMobile && setHovered(tile.ticker),
                  onMouseEnter: () => !isMobile && setHovered(tile.ticker),
                  onMouseLeave: () => !isMobile && setHovered((cur) => (cur === tile.ticker ? null : cur)),
                  // The mobile arrow below is nested inside this div with its
                  // own higher z-index (20), but that only wins against
                  // OTHER children of this same div -- it can't out-rank a
                  // neighboring tile's hit-div one sibling stacking context
                  // over, since that div is `position:absolute` with its own
                  // z-index and paints as one opaque unit regardless of what
                  // z-index its own descendants use. When the popped card
                  // grows toward a neighbor (getPopBounds) and that neighbor
                  // happens to come later in tileInfos/DOM order, its z:10
                  // hit-div painted on top of this one's z:10 hit-div (tie
                  // broken by DOM order), silently covering the arrow --
                  // confirmed live as "the arrow can't be tapped" (issue
                  // #197). Bumping THIS div's own z-index while hovered lifts
                  // its whole stacking context (arrow included) above every
                  // sibling, which a nested z-index alone can never do.
                  style: {
                    left: info.x, top: info.y, width: info.w, height: info.h,
                    zIndex: isHovered ? 30 : 10, overflow: 'visible' as const,
                  },
                };

                if (!isMobile) {
                  // Desktop: hover already previews via mouseenter above, a
                  // click just navigates straight through. Arrow keys move
                  // focus to the geometrically-nearest tile in that
                  // direction (Tab order alone follows squarify's internal
                  // leaf order, not visual position) -- moving focus reuses
                  // the onFocus handler in commonProps above, so the popped
                  // preview follows for free.
                  return (
                    <Link
                      {...commonProps}
                      key={tile.ticker}
                      onKeyDown={(e) => {
                        if (
                          e.key === 'ArrowUp' ||
                          e.key === 'ArrowDown' ||
                          e.key === 'ArrowLeft' ||
                          e.key === 'ArrowRight'
                        ) {
                          e.preventDefault();
                          const next = nearestTileInDirection(info, e.key, tileInfos);
                          if (next) tileRefs.current.get(next.tile.ticker)?.focus();
                        }
                      }}
                      ref={(el) => {
                        if (el) tileRefs.current.set(tile.ticker, el);
                        else tileRefs.current.delete(tile.ticker);
                      }}
                      to={to}
                    >
                      <span className="sr-only">{label}</span>
                    </Link>
                  );
                }

                // Mobile: touch has no hover, so tapping has to do the job
                // hover does on desktop -- but tapping through immediately
                // skipped the preview entirely and (worse) gave no way to
                // back out without navigating. First tap previews; a
                // second tap on the same (already-popped) tile now closes
                // it instead of navigating. Navigating only happens via
                // the explicit arrow below, so the two actions can't be
                // confused for each other.
                // The arrow has to sit on the visually popped card, which
                // can grow in any of 4 directions (see getPopBounds) -- but
                // this hit div itself stays pinned to the tile's ORIGINAL
                // bounds. So the arrow's offset is expressed relative to
                // THIS div's own origin (info.x/info.y), not the panel, by
                // subtracting it back out of the popped card's panel-
                // relative corner.
                const { popX, popY, popW } = getPopBounds(info.x, info.y, info.w, info.h, width, height);
                const arrowLeft = popX - info.x + popW - ARROW_SIZE - 4;
                const arrowTop = popY - info.y + 4;
                return (
                  <div
                    {...commonProps}
                    key={tile.ticker}
                    onClick={() => setHovered((cur) => (cur === tile.ticker ? null : tile.ticker))}
                    onKeyDown={(e) => {
                      if (e.key === 'Enter' || e.key === ' ') {
                        e.preventDefault();
                        setHovered((cur) => (cur === tile.ticker ? null : tile.ticker));
                      }
                    }}
                    role="button"
                    tabIndex={0}
                  >
                    <span className="sr-only">{label}</span>
                    {isHovered && (
                      <Link
                        aria-label={`Open ${tile.name}`}
                        className="glass absolute flex items-center justify-center rounded-full text-foreground"
                        onClick={(e) => e.stopPropagation()}
                        style={{
                          left: arrowLeft,
                          top: arrowTop,
                          width: ARROW_SIZE,
                          height: ARROW_SIZE,
                          zIndex: 20,
                        }}
                        to={to}
                      >
                        →
                      </Link>
                    )}
                  </div>
                );
              })}
                  </div>
                );
              }}
            </Treemap>
          );
        }}
      </ParentSize>

      {/* Same `flex justify-center` wrapper as the sizing toggle above --
          `.tabs`' own `inline-flex` display means `mx-auto` alone can't
          center it. */}
      <div className="mt-3 flex justify-center">
        <TimeframePills enabled={enabledTimeframes} isMobile={isMobile} onSelect={setWin} selected={win} />
      </div>

      {showAll && tiles.length > tileCap + 1 && (
        <button
          className="mx-auto mt-3 block font-mono text-[11px] uppercase tracking-[0.12em] text-muted-foreground hover:text-foreground"
          onClick={() => setShowAll(false)}
          type="button"
        >
          Show top {tileCap} only
        </button>
      )}

      <div className="mt-3 flex justify-center gap-4 font-mono text-[11px] text-muted-foreground">
        <span>
          <span className="mr-1 inline-block h-2.5 w-2.5 rounded-[2px]" style={{ background: hslToString(GREEN) }} />
          gaining
        </span>
        <span>
          <span className="mr-1 inline-block h-2.5 w-2.5 rounded-[2px]" style={{ background: hslToString(RED) }} />
          losing
        </span>
        <span>
          <span className="mr-1 inline-block h-2.5 w-2.5 rounded-[2px]" style={{ background: hslToString(GREY) }} />
          no data
        </span>
      </div>
    </div>
  );
}
