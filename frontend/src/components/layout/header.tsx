import { useEffect, useId, useLayoutEffect, useRef, useState } from 'react';
import { Link, useLocation, useNavigate } from 'react-router-dom';
import { motion } from 'motion/react';
import { useQuery } from '@tanstack/react-query';
import { api } from '@/lib/api';
import { ArrowLeft, ChevronDown, ChevronLeft, ChevronRight, ChevronUp } from 'lucide-react';
import { useAuth } from '@/lib/use-auth';
import { useActiveMode } from '@/lib/use-active-mode';
import { EntitySearch, searchAlwaysOpenQuery } from '@/components/layout/entity-search';
import { useMediaQuery } from '@/lib/use-is-mobile';
import { scrollFadeMask, useScrollEdges, useScrollFadeMask } from '@/lib/use-scroll-fade';
import { AccountMenu } from '@/components/layout/account-menu';
import { LogoSwitcher } from '@/components/layout/logo-switcher';
import { getVisibleModes, type ModeDef } from '@/lib/modes';

// Spring used by the nav-pill's own `layoutId="nav-pill"` active-tab
// indicator.
const NAV_PILL_TRANSITION = { type: 'spring', stiffness: 500, damping: 38 } as const;

// Deliberately smaller than the mode row's own links (see TAB_CLASS below)
// -- this is an obviously subordinate, secondary nav, not a second row of
// equals.
// Smaller below `sm` (text-[9px] px-2 py-1 vs the desktop text-[10.5px]
// px-[11px] py-[6px]) -- meets the icon-only mode row (which grows a
// little below `sm`, see the mode `Link`'s own className) partway instead
// of leaving the shelf at full size while the row above it shrinks to a
// tiny icon strip: confirmed live as a "primary nav reads smaller than
// its own secondary nav" hierarchy inversion when only one side scaled.
// `sm:flex-1 sm:min-w-fit`: at `sm` and up the tabs share the shelf's width
// equally (see the mode `Link`'s own matching classes) -- `flex-1`'s zero
// basis is what makes the split even, and `min-w-fit` floors each tab at its
// own content so a shelf wider than the vessel's cap stops stretching and
// scrolls instead of clipping its labels.
const TAB_CLASS =
  'relative shrink-0 whitespace-nowrap rounded-[7px] font-sans text-[11px] font-medium tracking-[0.005em] no-underline transition-[color,background,transform] duration-300 ease-instrument px-2 py-1 hover:-translate-y-[2px] sm:flex sm:flex-1 sm:min-w-fit sm:items-center sm:justify-center sm:text-[12.5px] sm:px-[12px] sm:py-[6px]';

/** The shelf's active-tab indicator: a quiet ivory wash with a hairline in
 * the room's accent -- the accent marks the selection, it doesn't fill it. */
const NAV_PILL_STYLE = { boxShadow: 'inset 0 0 0 1px hsl(var(--mode-accent) / 0.32)' } as const;

/** The sub-tab shelf's overflow chevrons: a 7px grouped-control corner, a
 * fixed margin rather than a translate for vertical centring. */
const SHELF_CHEVRON_CLASS =
  'absolute top-1/2 -mt-[13px] flex h-[26px] w-[22px] items-center justify-center rounded-[7px] text-foreground';
const SHELF_CHEVRON_STYLE = {
  background: 'hsl(var(--obsidian-900) / 0.92)',
  boxShadow: 'inset 0 0 0 1px hsl(220 30% 72% / 0.14), 0 0 12px 6px hsl(var(--obsidian-900) / 0.85)',
} as const;

/** An element's width as if it were shrink-wrapping its own content, even
 * while something (us) has imposed an explicit width on it.
 *
 * Both measurement effects below feed a measured width back onto the very
 * element they measure (the mode row and the shelf are stretched to the
 * vessel's width so their children can share it evenly). Plain `scrollWidth`
 * reports the imposed width in that situation, which ratchets: the vessel
 * grows off its own previous size and can never shrink back when the window
 * narrows again. `width: max-content` makes a flex container shrink-wrap its
 * children -- `flex-1` gets no free space to distribute -- so `scrollWidth`
 * reads the true natural width; restore immediately. One forced reflow per
 * measure, and these only run on resize / font swap / mode-count change. */
function naturalWidth(el: HTMLElement) {
  const prev = el.style.width;
  el.style.width = 'max-content';
  const width = el.scrollWidth;
  el.style.width = prev;
  return width;
}

// Vertical gap between the mode row and the sub-tab shelf, and the radius
// of the concave cove where the shelf's straight side walls tuck under the
// mode row's own underside -- see `buildVesselPath`'s own comment.
const VESSEL_NECK = 0;
const VESSEL_FILLET = 4;

/** The mode row and the sub-tab shelf beneath it render as one continuous
 * clipped piece of glass (`Header`'s `vessel-glass`/`vessel-rim`), not two
 * separately-floating pills -- straight vertical walls drop from the mode
 * row's own underside down to the shelf's edges, with a small concave
 * "cove" softening each junction instead of a hard right angle, and the
 * shelf's own bottom corners fully rounded into a pill cap. The shelf
 * always hangs centered under the mode row as a whole regardless of which
 * mode tab happens to be active -- earlier iterations tried tying the neck
 * to the active tab's own position/width, which produced a shape that
 * visibly lurched sideways on every mode switch and was never reliably
 * symmetric; centering it structurally (both walls are the same distance
 * from the vessel's own midline, always) removes that whole class of bug.
 * `clip-path` clips border/box-shadow along with everything else, cut at
 * the ORIGINAL rectangular box edge rather than the clipped outline -- so
 * neither can draw this shape's actual rim; the caller strokes this same
 * `d` in a separate overlay SVG instead, and drops `.glass`'s own
 * border/shadow for the vessel background. */
function buildVesselPath(vesselWidth: number, modeH: number, edgeL: number, edgeR: number, tabsH: number, maxR = Infinity) {
  const round = (n: number) => Math.round(n * 100) / 100;
  // `maxR` caps every corner. Left at `Infinity` the mode row gets full pill
  // end-caps; the header now always passes 14px so the vessel reads squared
  // and machined -- more foundational, less floating lozenge -- without
  // going hard-cornered.
  const r1 = Math.min(modeH / 2, maxR); // mode row's own end-cap radius
  const rc = Math.min(tabsH / 2, (edgeR - edgeL) / 2, maxR); // shelf's bottom corner radius -- clamped to its own half-width so it never overshoots into a lens shape on a very narrow (2-tab) shelf
  const coveY = modeH + VESSEL_FILLET;
  const shelfBottom = modeH + VESSEL_NECK + tabsH;
  return [
    // Each end of the mode row is two quarter-arcs joined by a straight side,
    // not one top-to-bottom arc: a single arc only fits when r1 === modeH/2.
    // With a smaller (capped) r1, SVG scales the radius up to span the
    // chord, and the cap bulged ~7px outside the vessel's own box -- a
    // ghost pill outline around the squared bar. At r1 === modeH/2 the
    // straight sides are zero-length, so a full pill renders as before.
    `M ${r1} 0`,
    `L ${round(vesselWidth - r1)} 0`,
    `A ${r1} ${r1} 0 0 1 ${round(vesselWidth)} ${r1}`,
    `L ${round(vesselWidth)} ${round(modeH - r1)}`,
    `A ${r1} ${r1} 0 0 1 ${round(vesselWidth - r1)} ${modeH}`,
    `L ${round(edgeR + VESSEL_FILLET)} ${modeH}`,
    `A ${VESSEL_FILLET} ${VESSEL_FILLET} 0 0 0 ${round(edgeR)} ${round(coveY)}`,
    `L ${round(edgeR)} ${round(shelfBottom - rc)}`,
    `A ${rc} ${rc} 0 0 1 ${round(edgeR - rc)} ${round(shelfBottom)}`,
    `L ${round(edgeL + rc)} ${round(shelfBottom)}`,
    `A ${rc} ${rc} 0 0 1 ${round(edgeL)} ${round(shelfBottom - rc)}`,
    `L ${round(edgeL)} ${round(coveY)}`,
    `A ${VESSEL_FILLET} ${VESSEL_FILLET} 0 0 0 ${round(edgeL - VESSEL_FILLET)} ${modeH}`,
    `L ${r1} ${modeH}`,
    `A ${r1} ${r1} 0 0 1 0 ${round(modeH - r1)}`,
    `L 0 ${r1}`,
    `A ${r1} ${r1} 0 0 1 ${r1} 0`,
    'Z',
  ].join(' ');
}

/** Natural width of an owner's full six-mode row (Obsidian/Stocks/Gems/
 * Secret/Admin/Owner) -- the widest the nav ever gets, so the safest thing
 * to assume for the one render before the real measurement lands (assuming
 * *too wide* only means the pill stays a circle a frame longer than it
 * needed to). Bumped from the old five-mode estimate (542) when Owner
 * split off from Admin as its own mode -- undershooting this would make
 * `searchAlwaysOpenQuery` wrongly report the search pill as always-open
 * for that one render, the opposite of this constant's own safe direction. */
const WORST_CASE_NAV_WIDTH = 620;

/** The header follows the mockup's structure exactly: a single centered
 * floating pill nav is the dominant element, nothing competing with it.
 * Brand is demoted to a small, muted corner readout -- the mockup never
 * showed it, but dropping it entirely would lose real information other
 * pages depend on (branding on detail pages) that a single hero
 * screenshot didn't need to carry. Live-poll status moved to `Footer`
 * (see that component) to free up the header's trailing corner.
 *
 * Two nav rows since Task 15: the mockup's mode-switcher pill row on top
 * (Obsidian/Stocks/Gems/Secret/Admin -- click, no press-and-hold), and the
 * active mode's own Dashboard/Feed/sub-tab pill below it. */
export function Header() {
  const [searchOpen, setSearchOpen] = useState(false);
  // Squishing nav/account into the arrow button and centering search in
  // nav's place happens at every screen size below
  // the always-open breakpoint below, not just mobile -- originally a
  // narrow-viewport necessity (nav and the expanded search
  // pill would otherwise collide/overflow), kept mobile-only for a
  // while, then extended to match everywhere for one consistent search
  // interaction across the whole site. `EntitySearch`'s width jumps
  // instantly between collapsed and expanded (a fade replaces an
  // animated grow -- see entity-search.tsx), so there's no animated size
  // lag for this to outrun. An earlier, narrower version of this needed
  // to delay collapsing back to "hang off nav's right edge" until a
  // grow/shrink animation actually finished, or a still-wide box would
  // render anchored where only a 36px circle belongs, running off the
  // right side of the screen -- with the width change no longer
  // animated, position and size always change in the same instant, so
  // that workaround (and the bug it worked around) doesn't apply.
  //
  // Dead above the always-open breakpoint: the pill is permanently
  // expanded there and sits in its resting place beside a fully visible
  // nav, so there's nothing to squish out of the way and nothing to
  // crossfade into (entity-search.tsx). It is *not* dead below it --
  // that band (and mobile) still collapses to a circle and still needs
  // the full squish/recenter treatment.
  //
  // The breakpoint is not one number: it's whatever width leaves the
  // always-open pill clear of the settings gear given how wide the mode
  // nav *actually is for this session* (searchAlwaysOpenQuery's own
  // comment has the algebra). A logged-out visitor sees one mode and gets
  // the wide pill hundreds of pixels earlier than an owner with six, so
  // pinning it to the six-mode worst case would tax the common session
  // for a layout only the widest one is at risk of. `scrollWidth`, not
  // `offsetWidth`: below `min-[950px]:` the nav is capped and scrolls, and
  // what the threshold depends on is the content's natural width, which
  // the cap doesn't change. ResizeObserver rather than a one-shot measure
  // so a late webfont swap (or a mode being granted mid-session) is picked
  // up; the observed box changing is just the cheap trigger, the value
  // read is the uncapped content width and is normally stable.
  const { isLoggedIn, isAdmin, isOwner, hasStockAccess, hasGemAccess, hasSecretAccess } = useAuth();
  // The grid's two outer columns (logo, search+account) must stay exactly
  // the same width for the nav vessel in between to sit truly centered --
  // a bare `1fr`/`1fr` split doesn't do that on its own (each `1fr` track's
  // floor is its own content's intrinsic width, so whichever side has wider
  // content -- normally the trailing group, once the logo's wordmark hides
  // below `sm` -- wins a constant pixel offset off center, worse the
  // narrower the header gets). Both wrappers below measure their own
  // content width (`w-fit`, so the ref reports intrinsic size regardless of
  // the grid track's own stretch), and `edgeWidth` becomes an explicit
  // shared `minmax()` floor for both tracks -- confirmed live as the fix
  // for the nav visibly sliding left over the logo at narrow widths.
  const logoWrapRef = useRef<HTMLDivElement>(null);
  const trailingRef = useRef<HTMLDivElement>(null);
  const [edgeWidth, setEdgeWidth] = useState(0);
  useLayoutEffect(() => {
    const logoEl = logoWrapRef.current;
    const trailingEl = trailingRef.current;
    if (!logoEl || !trailingEl) return;
    const measure = () => setEdgeWidth(Math.max(logoEl.scrollWidth, trailingEl.scrollWidth));
    measure();
    document.fonts?.ready.then(measure);
    const observer = new ResizeObserver(measure);
    observer.observe(logoEl);
    observer.observe(trailingEl);
    return () => observer.disconnect();
  }, []);
  // Every mode the session can see, in MODES order -- this is the mode
  // switcher's own row (Task 15: the mockup's `.modes` pill row replaced
  // LogoSwitcher's press-and-hold drawer). Secret Access shows up here too
  // whenever it's actually granted; the mockup only omits it because it
  // didn't model a secret-access session. Computed above the nav-width
  // measurement effect below because that effect depends on `modes.length`.
  const modes = getVisibleModes(isAdmin, hasSecretAccess, hasStockAccess, hasGemAccess, isOwner);
  const navRef = useRef<HTMLElement>(null);
  const navScrollMask = useScrollFadeMask(navRef);
  const [navWidth, setNavWidth] = useState(WORST_CASE_NAV_WIDTH);
  useLayoutEffect(() => {
    const el = navRef.current;
    if (!el) return;
    // `naturalWidth`, not a bare `scrollWidth`: the vessel effect below puts
    // an explicit width on this same `nav` on desktop, and the breakpoint
    // this feeds depends on the row's own *content* width.
    const measure = () => setNavWidth(naturalWidth(el));
    measure();
    // The first measure lands on fallback-font metrics; the display face
    // swapping in afterwards widened a live 5-mode row 526 -> 540, and
    // ResizeObserver alone was measured *not* to deliver that particular
    // change, so the swap is awaited explicitly rather than assumed to
    // show up as a resize. This promise can resolve after Header itself has
    // unmounted (layout.tsx's `showIntro` early-return does unmount it, even
    // after a deep-link entry -- see that file's own comment). That's still
    // safe, but not because Header "never unmounts": React 18 just silently
    // drops a `setState` call on an already-unmounted component instead of
    // warning or crashing, so the stale `measure()` call here is a no-op.
    document.fonts?.ready.then(measure);
    const observer = new ResizeObserver(measure);
    observer.observe(el);
    return () => observer.disconnect();
    // `modes.length` re-runs this on a mid-session mode-count change (e.g.
    // logging in, or an access grant landing) below the `min-[950px]:` cap:
    // in that band the nav's *border-box* is pinned at 210px regardless of
    // content, so ResizeObserver never fires even though the un-clamped
    // `scrollWidth` this reads did change. Without this dependency, a
    // pre-login measurement can keep driving the breakpoint after the nav
    // actually grew, leaving the always-open pill too close to the gear.
  }, [modes.length]);
  const searchAlwaysOpen = useMediaQuery(searchAlwaysOpenQuery(navWidth));
  // Below Tailwind's `sm` (640px) the header stacks into two rows and the
  // mode vessel spans the full width -- see the grid wrapper's own comment.
  // Used to square the vessel's corners there (see `buildVesselPath`).
  const isNarrow = useMediaQuery('(max-width: 639.98px)');
  const squished = searchOpen && !searchAlwaysOpen;
  const pathname = useLocation().pathname;
  const navigate = useNavigate();
  // Phone mode picker (#565). Below `sm` a row of mode icons only named the
  // active one, so every other mode was an unlabeled glyph; with more than
  // one mode the row becomes a single full-width button naming the current
  // mode in full, which opens a labeled grid of every mode inside the same
  // vessel (the shelf steps aside while it's open). Desktop keeps the row.
  // Open state is keyed to the path it was opened on, so any navigation --
  // picking a mode included -- closes it with no effect to sync.
  const usePicker = isNarrow && modes.length > 1;
  const [pickerOpenAt, setPickerOpenAt] = useState<string | null>(null);
  const pickerOpen = usePicker && !squished && pickerOpenAt === pathname;
  const pickerButtonRef = useRef<HTMLButtonElement>(null);
  const pickerGridId = useId();
  useEffect(() => {
    if (!pickerOpen) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key !== 'Escape') return;
      setPickerOpenAt(null);
      pickerButtonRef.current?.focus();
    };
    const onPointer = (e: PointerEvent) => {
      if (!vesselRef.current?.contains(e.target as Node)) setPickerOpenAt(null);
    };
    document.addEventListener('keydown', onKey);
    document.addEventListener('pointerdown', onPointer);
    return () => {
      document.removeEventListener('keydown', onKey);
      document.removeEventListener('pointerdown', onPointer);
    };
  }, [pickerOpen]);
  // "Dashboard" is mode-aware: it's the Obsidian dashboard ("/obsidian")
  // normally, but while in Stock mode it means the Stock dashboard
  // ("/stocks") instead -- the mode row switches modes, but the secondary
  // pill needs to stay usable *within* whichever mode you're in, not just
  // deselect itself and bounce you back to Obsidian the moment you touch
  // it (the bug this fixes: Dashboard's `to` used to be hardcoded "/", so
  // clicking it while looking at a stock page always exited Stock mode).
  // Admin/Owner browse through this same shelf mechanism as every other
  // mode now (their old in-page AdminTabs pair is retired), so there's no
  // longer a mode that needs excluding here -- one `activeMode` drives both
  // the mode row's own active-tab highlight and the shelf beneath it.
  const activeMode = useActiveMode(modes);
  // Backs the Stocks Health sub-tab's breach badge (see the subTabs map
  // below). Shares its query key with the Health page itself, so opening
  // that page reuses this cache rather than refetching.
  const stocksHealth = useQuery({
    queryKey: ['admin-stocks-health'],
    queryFn: api.adminStocksHealth,
    enabled: activeMode.key === 'stocks' && hasStockAccess,
  });
  const stocksBreachCount = stocksHealth.data?.baselines.breach_count ?? 0;
  const dashboardPath = activeMode.dashboardPath;
  const isDashboard = pathname === dashboardPath;
  // Driven by the active mode's own config now (modes.ts) instead of a
  // hardcoded stocks-vs-not-stocks ternary -- that stopped scaling once
  // Gem Market became a third mode with neither ember's accent nor a
  // feed page of its own.
  const feedPath = activeMode.feedPath;
  const isFeed = feedPath != null && pathname.startsWith(feedPath);
  const isAbout = pathname.startsWith('/about');
  // Without the grant, /stocks and /gems render UpgradePage at the same URL;
  // a search pill there could only ever say "no results".
  const searchLocked =
    (pathname.startsWith('/stocks') && !hasStockAccess) || (pathname.startsWith('/gems') && !hasGemAccess);
  // About replaces this whole slot with a plain back button (see the JSX
  // below) -- it has no shelf to merge the mode row with, so the vessel
  // falls back to a plain 14px-cornered glass bar there (`vesselShape` stays
  // null, see the effect below). Same fallback for a logged-out session:
  // with no account there's nothing to browse beyond the dashboard you're
  // already looking at (only Obsidian is visible, gated modes aside), so
  // the shelf would just show a single redundant "Dashboard" pill under
  // the mode row.
  const showShelf = !isAbout && isLoggedIn;
  // The shelf stays mounted while the phone picker is open (just `hidden`),
  // so its scroll position and the edge tracking below survive the toggle;
  // the vessel drops to a plain bar around the picker meanwhile.
  const shelfVisible = showShelf && !pickerOpen;
  const vesselRef = useRef<HTMLDivElement>(null);
  const shelfNavRef = useRef<HTMLElement>(null);
  const shelfEdges = useScrollEdges(shelfNavRef);
  const shelfScrollMask = scrollFadeMask(shelfEdges);
  const scrollShelf = (dir: -1 | 1) => {
    const el = shelfNavRef.current;
    if (!el) return;
    const reduce = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
    el.scrollBy({ left: dir * el.clientWidth * 0.7, behavior: reduce ? 'auto' : 'smooth' });
  };
  // One hidden, off-layout copy of EVERY browsable mode's shelf content (see
  // the `aria-hidden` block in the JSX below), so the vessel can be sized to
  // the widest shelf any mode in this session would ever need rather than to
  // whichever mode happens to be active. Measuring only the mounted shelf
  // made the vessel -- and, since #483, the mode row stretched to match it --
  // visibly grow and shrink on every mode switch (Stocks' five tabs vs
  // Obsidian's two). A running max learned from shelves as they mount
  // wouldn't do: it would still be wrong until you'd visited the widest mode
  // once. These are measured up front, on the very first layout pass.
  const shelfMeasureRefs = useRef<(HTMLElement | null)[]>([]);
  const [vesselShape, setVesselShape] = useState<{ path: string; width: number; height: number; shelfTop: number; shelfWidth: number } | null>(null);
  useLayoutEffect(() => {
    if (!shelfVisible) {
      setVesselShape(null);
      return;
    }
    const vesselEl = vesselRef.current;
    const modeEl = navRef.current;
    const shelfEl = shelfNavRef.current;
    if (!vesselEl || !modeEl || !shelfEl) return;
    const measure = () => {
      const rowWidth = vesselEl.getBoundingClientRect().width;
      const modeH = modeEl.getBoundingClientRect().height;
      const tabsRect = shelfEl.getBoundingClientRect();
      if (rowWidth <= 0 || modeH <= 0 || tabsRect.height <= 0) return;
      // Below `sm` the vessel's own wrapper (`vesselEl`) is `w-full` -- it
      // has to be, to force its own row (see the wrapper's own comment) --
      // but drawing the glass at that full row width was the pill an
      // owner flagged live as awkward: dead margins past the mode icons
      // and shelf tabs, "make it only as wide as it needs to be". So the
      // *drawn* width is content-driven -- the wider of the mode row and
      // the shelf's own natural content (`scrollWidth`, not the possibly
      // already-narrowed `getBoundingClientRect`, same reasoning as
      // `navWidth`'s own effect above) -- capped at the row's own width so
      // it still shrinks to fit on a genuinely narrow phone. Desktop's
      // `vesselEl` is already content-sized by the grid's own
      // `minmax(0,auto)` track, so this is a no-op there.
      // The refined pass: a 14px corner at every width (see
      // `buildVesselPath`'s `maxR`) -- machined, not a floating lozenge.
      const cornerR = 14;
      const r1 = Math.min(modeH / 2, cornerR);
      // The vessel has to fit the WIDER of its two rows' natural content --
      // the mode switcher up top, or the sub-tab shelf beneath it. The shelf
      // needs `2*r1 + 2*VESSEL_FILLET` extra for the vessel's own side
      // curves (see `buildVesselPath`). Without this floor the vessel
      // collapsed to just the mode row's width, and with Stocks/Gems hidden
      // that row is a single pill -- which clipped the shelf's own
      // Dashboard/Feed/... tabs (the `nav` `maxWidth` below is derived from
      // this).
      // `naturalWidth`, not a bare `scrollWidth`: on desktop both rows are
      // stretched to the width this very computation produces, so reading
      // their imposed width back here would ratchet -- see `naturalWidth`.
      const modeNatural = naturalWidth(modeEl);
      const shelfNatural = naturalWidth(shelfEl);
      // The widest shelf ANY visible mode would need, not just the active
      // one's -- this is what keeps the vessel a fixed width for the whole
      // session (see `shelfMeasureRefs`). Same `naturalWidth` helper, for the
      // same reason: these copies never get a width imposed on them today,
      // but reading a natural width is the invariant, not an optimization.
      const widestShelf = shelfMeasureRefs.current.reduce(
        (max, el) => (el ? Math.max(max, naturalWidth(el)) : max),
        shelfNatural,
      );
      const contentFloor = Math.max(modeNatural, widestShelf + 2 * r1 + 2 * VESSEL_FILLET);
      let vesselWidth: number;
      if (isNarrow) {
        // Below `sm` the vessel deliberately still hugs the ACTIVE mode's own
        // content (`shelfNatural`, not `widestShelf`): "make it only as wide
        // as it needs to be" is an explicit owner call for this breakpoint
        // (see this block's comment above), and pinning it to the widest mode
        // would hand a phone back the dead side margins that call removed.
        // The mode row's own natural width is mode-dependent here too (only
        // the active mode shows its label), so a phone-stable vessel would
        // have to freeze that as well -- a bigger change than the desktop bug
        // being fixed. Mode switching on a phone still nudges the vessel's
        // drawn width; flagged, not silently pinned.
        //
        // Except with the mode picker (#565): it's a full-width control, so
        // the vessel spans the row -- which also stops the drawn width
        // nudging on every mode switch, since nothing in it is mode-sized.
        vesselWidth = usePicker ? rowWidth : Math.min(rowWidth, Math.max(modeNatural, shelfNatural));
      } else {
        // Cap at the room the centre grid track can take without shoving the
        // flanking logo / search columns (each floored at `edgeWidth`);
        // past that the shelf's own `overflow-x-auto` scrolling takes over.
        // Deliberately independent of `vesselEl`'s own box (`rowWidth`) --
        // this effect sets a `minWidth` on it from the result, so reading it
        // back here would ratchet and never shrink. `parentWidth`,
        // `edgeWidth` and the `scrollWidth`s are all intrinsic/stable.
        //
        // No `modeNatural` floor (it predates #483, when the mode row sized
        // itself): the row now takes this width and scrolls past it, while a
        // floor pushed the vessel past its track and over the search/account
        // column between ~800px and `sm`. The grid's two column gaps count
        // against the room too -- omitting them let the vessel overrun by up
        // to their sum even at wider widths.
        const gridEl = vesselEl.parentElement;
        const parentWidth = gridEl?.getBoundingClientRect().width ?? contentFloor;
        const columnGap = gridEl ? parseFloat(getComputedStyle(gridEl).columnGap) || 0 : 0;
        const avail = parentWidth - 2 * edgeWidth - 2 * columnGap;
        vesselWidth = Math.max(0, Math.min(avail, contentFloor));
      }
      const maxHalf = vesselWidth / 2 - r1 - VESSEL_FILLET;
      // `shelfNatural`, not `tabsRect.width` -- the shelf nav below carries a
      // `maxWidth` derived from this same computation once it's ever been
      // capped narrower than its content, so `getBoundingClientRect().width`
      // would just read back our own previous cap forever, unable to grow
      // past it again once the vessel has more room (confirmed live: the
      // shelf got stuck scrollable-narrow after shrinking, even after
      // widening the window back out). `scrollWidth` reports the content's
      // true intrinsic width regardless of that cap, same reasoning as
      // `navWidth`'s own effect above.
      // Desktop: the shelf glass always spans the vessel's full inner width
      // (`maxHalf`) rather than hugging the shelf's own content, because the
      // shelf's tabs stretch to fill it (see `TAB_CLASS`). Below `sm` the
      // shelf still hugs its content, so the glass follows it.
      const half = isNarrow ? Math.min(shelfNatural / 2, maxHalf) : maxHalf;
      const edgeL = vesselWidth / 2 - half;
      const edgeR = vesselWidth / 2 + half;
      setVesselShape({
        path: buildVesselPath(vesselWidth, modeH, edgeL, edgeR, tabsRect.height, cornerR),
        width: vesselWidth,
        height: modeH + VESSEL_NECK + tabsRect.height,
        shelfTop: modeH + VESSEL_NECK,
        // The glass fill clips to `edgeR - edgeL` (via `half`'s own clamp
        // to `maxHalf` above) whenever the shelf's natural content is wider
        // than the vessel has room for, but the shelf `nav` element itself
        // was never given a matching width cap -- it just kept rendering
        // at its own full natural width inside the `inset-x-0` (i.e.
        // full-header-width) wrapper below, so its content spilled out
        // past the narrower glass shape instead of engaging its own
        // `overflow-x-auto`/edge mask (useScrollFadeMask). This is that cap.
        shelfWidth: edgeR - edgeL,
      });
    };
    measure();
    // Same reasoning as navWidth's own effect above: the first measure
    // lands on fallback-font metrics, and Archivo swaps in wider.
    document.fonts?.ready.then(measure);
    const observer = new ResizeObserver(measure);
    observer.observe(vesselEl);
    observer.observe(modeEl);
    observer.observe(shelfEl);
    // The three above carry widths this effect pins, so a narrowing window
    // never resizes them; the grid container is what tracks the viewport.
    if (vesselEl.parentElement) observer.observe(vesselEl.parentElement);
    return () => observer.disconnect();
  }, [shelfVisible, usePicker, modes.length, activeMode.key, activeMode.subTabs?.length, feedPath, isNarrow, edgeWidth]);

  // Keep the active sub-tab in view after navigation: centred when the shelf
  // overflows, a no-op when it fits. Rect-based rather than `scrollIntoView`,
  // which would also scroll the page vertically. Re-centred while the shelf
  // or the tab is still settling (the vessel's measured cap landing, the
  // webfont swap widening labels) -- a single pass on mount was measured
  // landing short of the tab.
  useLayoutEffect(() => {
    const el = shelfNavRef.current;
    const current = el?.querySelector<HTMLElement>('[aria-current="page"]');
    if (!el || !current || !shelfVisible) return;
    const center = () => {
      if (el.scrollWidth <= el.clientWidth) return;
      const offset = current.getBoundingClientRect().left - el.getBoundingClientRect().left + el.scrollLeft;
      el.scrollLeft = offset - (el.clientWidth - current.offsetWidth) / 2;
    };
    center();
    document.fonts?.ready.then(center);
    const observer = new ResizeObserver(center);
    observer.observe(el);
    observer.observe(current);
    return () => observer.disconnect();
  }, [pathname, activeMode.key, shelfVisible]);

  /** One mode destination. The desktop row and the phone picker's grid share
   * it; `labelClass` is the only difference (the row hides inactive labels
   * below `sm`, the grid always names every mode). */
  const renderModeLink = (mode: ModeDef, labelClass: string) => {
    const Icon = mode.icon;
    const current = mode.key === activeMode.key;
    const accent = `hsl(var(${mode.accentVar}))`;
    return (
          <Link
            aria-current={current ? 'page' : undefined}
            // Bigger below `sm` (px-4 py-2.5, 16px icon) than at `sm`
            // and up (px-[12px] py-[7px], 13px icon) -- icon-only mode
            // buttons meeting the shelf's own narrow-screen shrink
            // (TAB_CLASS above) partway, rather than collapsing to a
            // cramped strip under a shelf that stayed full-size.
            // `sm:flex-1 sm:min-w-fit sm:justify-center`: at `sm` and up
            // the pills split the (full-width) row evenly and centre
            // their own icon+label, with `min-w-fit` flooring each at
            // its own content so an over-wide row scrolls rather than
            // clipping labels.
            className={`group flex shrink-0 items-center gap-2 whitespace-nowrap rounded-[10px] font-sans text-[12.5px] font-semibold tracking-[0.005em] no-underline transition-[color,background,box-shadow,transform] duration-300 ease-instrument px-4 py-2.5 hover:-translate-y-[2px] sm:flex-1 sm:min-w-fit sm:justify-center sm:gap-[7px] sm:px-[12px] sm:py-[7px] ${
              current ? 'text-foreground' : 'text-muted-foreground hover:text-foreground'
            }`}
            key={mode.key}
            onClick={() => setPickerOpenAt(null)}
            style={
              current
                ? {
                    background: 'hsl(var(--parchment-100) / 0.06)',
                    boxShadow: `inset 0 0 0 1px hsl(var(${mode.accentVar}) / 0.32)`,
                  }
                : undefined
            }
            to={mode.dashboardPath}
          >
            {/* Wrapper carries the accent color (the mark components
                only accept `className`) and the spec's .65 -> 1 mark
                opacity. */}
            <span
              className={`flex shrink-0 transition-opacity duration-300 group-hover:opacity-100 ${
                current ? 'opacity-100' : 'opacity-[0.65]'
              }`}
              style={current ? { color: accent } : undefined}
            >
              <Icon className="h-4 w-4 sm:h-[13px] sm:w-[13px]" />
            </span>
            {/* Below `sm` only the *active* mode shows its label; the
                rest stay icon-only, so the full-width row reads as
                named-destination + siblings without every label
                competing for the width. Everything is labeled at `sm`
                and up, unchanged. */}
            <span className={labelClass}>{mode.shortLabel}</span>
          </Link>
    );
  };
  const ActiveIcon = activeMode.icon;

  return (
    // `relative z-10` gives the header its own real stacking context above
    // `<main>`'s -- without it, `<header>` itself never establishes one (no
    // transform/position/opacity of its own), so the search dropdown's own
    // z-20 was only ever being compared *inside* whatever ancestor
    // stacking context it landed in, and every Reveal/motion.div panel
    // below it in `<main>` applies its own `transform` (Framer Motion's
    // enter animation), which *does* establish a stacking context -- one
    // effectively painted after (on top of) an unpositioned `<header>` in
    // normal DOM order. Confirmed live: the dropdown was rendering behind
    // the hero price and chart panel despite its own z-index. Same root
    // cause class as the `.instrument-field` stacking fix in layout.tsx --
    // z-index only ever resolves within a shared stacking context, not
    // globally.
    <header className="relative z-10 px-4 py-[26px] pb-[34px] sm:px-8">
      {/* Below `sm` this is a plain flex-wrap row: logo and the trailing
          search/account group sit on line 1 (`justify-between`), and the
          mode vessel -- `order-last w-full` (see its own wrapper below) --
          wraps onto its own full-width line 2. It used to share the single
          centered grid track with everything else, which on a ~390px phone
          left it a tiny pill floating between two dead margins. At `sm` and
          up the original three-column grid is restored unchanged (the
          `gridTemplateColumns` style is inert while `display` isn't
          `grid`). */}
      <div
        className="flex flex-wrap items-center justify-between gap-x-[20px] gap-y-3 sm:grid sm:justify-normal sm:gap-y-0"
        style={{ gridTemplateColumns: `minmax(${edgeWidth}px,1fr) minmax(0,auto) minmax(${edgeWidth}px,1fr)` }}
      >
        <div className="w-fit justify-self-start" ref={logoWrapRef}>
          <LogoSwitcher />
        </div>

        {/* The mode switcher and the active mode's own sub-tab shelf now
            render as one continuous vessel (see buildVesselPath's own
            comment for why and how) instead of two separately-floating
            `.glass` pills. This div is the vessel's own box -- its natural
            height is just the mode row's height (the shelf below is
            `absolute`, so it doesn't stretch this grid cell, which would
            otherwise stretch the header's whole row via `items-center`).

            The mode row itself: plain links, one per visible mode, per the
            approved mockup's `.modes`/`.mode`. Values are spec §6.3; each
            pill paints in its *own* mode accent (not the active room's),
            which is what makes the row readable as five destinations
            rather than one repeated color.

            `nav` ALWAYS renders and ALWAYS stays in the grid's normal flow
            -- only its opacity toggles with `squished` -- instead of
            unmounting. Three earlier bugs traced back to a design where
            this cluster switched between grid placement and
            `position: fixed` depending on `squished`: (1) the grid row's
            height depended on whether the center column had in-flow
            content, so it visibly shrank and grew again on open/close
            ("the rest of the page raises and lowers"); (2) the
            account/arrow button's position was computed relative to two
            *different* things in the two states, and those two
            calculations didn't land on the same pixel despite the math
            looking like they should, so the button visibly jumped; (3)
            making the search pill's expanded width chase nav's own width
            (to fix problem 2) was real complexity in service of a
            workaround for problem 1.

            Task 21 retired the follow-on to that design too: search and
            account used to be `absolute` boxes anchored to *this* nav's
            box, flanking it on opposite sides (account `right-full`,
            search `left-full`), which is what made the whole cluster read
            lopsided -- a 38px circle on one flank against a pill up to
            260px on the other. Both now sit in flow in the trailing `1fr`
            column with the gear (see below), so all three positioning
            special-cases, the two width constants header used to import
            from entity-search, and this nav's own
            `max-w-[min(210px,calc(100vw-176px))] min-[950px]:max-w-full`
            cap are gone with them: that cap only ever existed to stop a
            wide nav from shoving the absolutely-positioned account button
            left into the logo (issue #197, re-derived in Task 15), and
            nothing is positioned against nav any more. Grid does that job
            now -- `minmax(0,auto)` lets this track give way to the outer
            columns' own min-content instead of overlapping them, and
            `overflow-x-auto` scrolls the row when it does. */}
        {/* The whole vessel -- glass background, rim, mode row, and shelf
            together -- fades as one unit while search is squished-open, not
            just the mode row's own links. It used to be only the `nav`
            below that toggled opacity, leaving the glass fill and the
            Dash/Feed shelf fully opaque and interactive behind the search
            pill as it grew left over them -- confirmed live as the vessel's
            rounded edge and the shelf pill visibly peeking out from under
            the search box on narrow screens. */}
        {/* The whole mode-switcher vessel is login-only: a logged-out
            visitor only ever sees the landing page (one mode, nowhere to
            switch to), so the grid's centre track just collapses and the
            wordmark and AccountMenu sit at the two edges. */}
        {isLoggedIn && (
        <div
          className={`relative order-last w-full transition-opacity duration-300 sm:order-none sm:w-auto ${squished ? 'pointer-events-none opacity-0' : 'opacity-100'}`}
          ref={vesselRef}
          // Desktop only: grow the (content-sized) grid track to the vessel's
          // measured width so the shelf-driven widening (see the measurement
          // effect) actually reserves space and the centered glass/rim math
          // stays exact instead of overflowing a too-narrow box. Mobile is
          // `w-full` already.
          style={!isNarrow && vesselShape ? { minWidth: vesselShape.width } : undefined}
        >
          {/* The vessel's own glass fill. `.glass` itself also sets
              `border`/`box-shadow`, but those clip to the rectangular box
              edge rather than `vesselShape.path`'s actual outline (see
              buildVesselPath's comment) -- suppressed here whenever a
              clipped shape is active, in favor of the stroked SVG rim
              below. Falls back to `.glass`'s own border/shadow and a plain
              14px-cornered bar whenever there's no shelf to merge with
              (`vesselShape` is null: Admin mode, About, or not yet
              measured on first paint). */}
          {/* Merged-shelf case only: a full-bleed clipped glass layer behind
              the mode row + shelf. With no shelf (`vesselShape` null: Admin,
              About, logged-out) there's nothing to span, so the `.glass` moves
              onto the `nav` itself below -- which is `w-fit` on mobile, so the
              pill hugs its content and stays centered instead of stretching
              into an empty full-width bar on its own row. */}
          {/* `left-1/2 -translate-x-1/2` + an explicit `width`, not
              `inset-x-0` -- `vesselShape.width` is content-driven below `sm`
              (see the measurement effect above), narrower than this
              wrapper's own full-row width whenever the mode row and shelf
              are both narrower than the screen, so the glass/rim need to
              center themselves at that smaller width rather than stretch to
              fill the row. On desktop `vesselShape.width` already equals
              the wrapper's own width (grid sizes it to content already), so
              this is pixel-identical to the old `inset-x-0` there. */}
          {vesselShape && (
            <div
              aria-hidden
              className="glass absolute left-1/2 top-0 -translate-x-1/2"
              // borderRadius 0: `.glass`'s own 20px box rounding would otherwise
              // clip the fill inside the path's 14px corners, leaving a sliver
              // between the fill and the stroked rim at the top corners.
              style={{ width: vesselShape.width, height: vesselShape.height, clipPath: `path("${vesselShape.path}")`, border: 'none', borderRadius: 0, boxShadow: 'none' }}
            />
          )}
          {vesselShape && (
            <svg
              aria-hidden
              className="pointer-events-none absolute left-1/2 top-0 -translate-x-1/2 overflow-visible"
              height={vesselShape.height}
              style={{ filter: 'drop-shadow(0 22px 40px -22px black)' }}
              width={vesselShape.width}
            >
              <path d={vesselShape.path} fill="none" stroke="hsl(220 30% 72% / .16)" strokeWidth="1" />
            </svg>
          )}
          <nav
            aria-label="Mode"
            ref={navRef}
            // `mx-auto w-fit` below `sm` centers the row within the now
            // full-width vessel when its content is narrower than the vessel
            // (the common case -- a handful of icon buttons); once content
            // outgrows the vessel `max-w-full` + `overflow-x-auto` take over
            // and it scrolls from the left as before. `justify-center` would
            // do the centering too but can make the overflowed left edge
            // unreachable by scroll.
            //
            // At `sm` and up it spans the vessel's own measured width instead,
            // so its pills can share that width evenly (see the `Link`'s
            // `sm:flex-1` below). The old flush-left `sm:w-auto` left a single
            // OBSIDIAN pill stranded at the left end of a vessel that had been
            // widened to fit the (centered) shelf below it.
            //
            // With the phone mode picker it is a full-width column instead:
            // the picker button, then (while open) the grid of modes.
            className={`relative z-[3] flex p-1 ${
              usePicker
                ? 'w-full flex-col'
                : 'no-scrollbar mx-auto w-fit max-w-full gap-[3px] overflow-x-auto sm:mx-0 sm:w-auto'
            } ${vesselShape ? '' : 'glass rounded-[14px]'}`}
            style={
              usePicker
                ? undefined
                : {
                    ...(!isNarrow && vesselShape ? { width: vesselShape.width } : undefined),
                    WebkitMaskImage: navScrollMask,
                    maskImage: navScrollMask,
                  }
            }
          >
            {usePicker ? (
              <>
                {/* aria-controls points at the grid only while it exists. */}
                <button
                  aria-controls={pickerOpen ? pickerGridId : undefined}
                  aria-expanded={pickerOpen}
                  className="flex w-full items-center gap-2.5 whitespace-nowrap rounded-[10px] px-3 py-2.5 text-left font-sans text-[13px] font-semibold tracking-[0.005em] text-foreground transition-[background,transform] duration-300 ease-instrument hover:-translate-y-[2px]"
                  onClick={() => setPickerOpenAt(pickerOpen ? null : pathname)}
                  ref={pickerButtonRef}
                  style={{
                    background: 'hsl(var(--parchment-100) / 0.04)',
                    boxShadow: `inset 0 0 0 1px hsl(var(${activeMode.accentVar}) / 0.28)`,
                  }}
                  type="button"
                >
                  <span className="flex shrink-0" style={{ color: `hsl(var(${activeMode.accentVar}))` }}>
                    <ActiveIcon className="h-4 w-4" />
                  </span>
                  <span className="min-w-0 truncate">
                    <span className="sr-only">Mode: </span>
                    {activeMode.label}
                  </span>
                  <span className="ml-auto font-mono text-[10px] font-normal tracking-[0.04em] text-muted-foreground">
                    {modes.length - 1} more
                  </span>
                  {pickerOpen ? (
                    <ChevronUp aria-hidden className="h-3.5 w-3.5 shrink-0 text-muted-foreground" />
                  ) : (
                    <ChevronDown aria-hidden className="h-3.5 w-3.5 shrink-0 text-muted-foreground" />
                  )}
                </button>
                {pickerOpen && (
                  <div className="grid grid-cols-2 gap-[3px] pt-1" id={pickerGridId}>
                    {modes.map((mode) => renderModeLink(mode, 'inline'))}
                  </div>
                )}
              </>
            ) : (
              modes.map((mode) => renderModeLink(mode, mode.key === activeMode.key ? 'inline' : 'hidden sm:inline'))
            )}
          </nav>

          {/* The sub-tab shelf: the active mode's own pages (Dashboard,
              Feed when the mode has one, plus the mode's own landing-page
              sub-tabs, folded in at every width -- see the sub-tabs' own
              comment below). Content unchanged from the pill this used to
              be on its own (Task 15's addendum only moved it under the mode
              row); what changed is that it's now `absolute`, hanging off
              the vessel rather than contributing to this div's own flow
              height (see this block's own opening comment), and its
              position/width come from the same `vesselShape` measurement
              that drew the glass behind it, so the two can never drift
              apart. */}
          {showShelf && (
            <div
              className={`absolute inset-x-0 z-[3] justify-center ${shelfVisible ? 'flex' : 'hidden'}`}
              style={{ top: vesselShape?.shelfTop }}
            >
              <div className="relative max-w-full">
                <nav
                  aria-label={activeMode.label}
                  className="no-scrollbar inline-flex max-w-full gap-[3px] overflow-x-auto p-[7px] sm:gap-1"
                  ref={shelfNavRef}
                  // Desktop fills the glass's full inner width (the tabs stretch
                  // to share it, see `TAB_CLASS`); below `sm` the shelf still
                  // hugs its content and only takes the cap.
                  style={{
                    ...(vesselShape
                      ? isNarrow
                        ? { maxWidth: vesselShape.shelfWidth }
                        : { width: vesselShape.shelfWidth, maxWidth: vesselShape.shelfWidth }
                      : undefined),
                    WebkitMaskImage: shelfScrollMask,
                    maskImage: shelfScrollMask,
                  }}
                >
                  {/* `aria-current` on the active tab, same as the mode row's own
                      links already do -- this shelf's active state was otherwise
                      conveyed only by the colored pill behind the label, i.e.
                      not at all to a screen reader. */}
                  <Link
                    aria-current={isDashboard ? 'page' : undefined}
                    className={`${TAB_CLASS} ${isDashboard ? 'text-foreground' : 'text-muted-foreground hover:text-foreground'}`}
                    to={dashboardPath}
                  >
                    {isDashboard && (
                      <motion.span
                        className="absolute inset-0 -z-10 rounded-[7px] bg-foreground/[0.07]"
                        style={NAV_PILL_STYLE}
                        layoutId="nav-pill"
                        transition={NAV_PILL_TRANSITION}
                      />
                    )}
                    {activeMode.dashboardLabel ?? (
                      <>
                        <span className="sm:hidden">Dash</span>
                        <span className="hidden sm:inline">Dashboard</span>
                      </>
                    )}
                  </Link>
                  {/* Mode-aware via activeMode.feedPath (modes.ts) -- rendered only
                      when the active mode actually has a feed page (not Admin, not
                      Gem Market -- see
                      the internal design notes). */}
                  {feedPath && (
                    <Link
                      aria-current={isFeed ? 'page' : undefined}
                      className={`${TAB_CLASS} ${isFeed ? 'text-foreground' : 'text-muted-foreground hover:text-foreground'}`}
                      to={feedPath}
                    >
                      {isFeed && (
                        <motion.span
                          className="absolute inset-0 -z-10 rounded-[7px] bg-foreground/[0.07]"
                        style={NAV_PILL_STYLE}
                          layoutId="nav-pill"
                          transition={NAV_PILL_TRANSITION}
                        />
                      )}
                      Feed
                    </Link>
                  )}
                  {/* Fold-in of the active mode's own landing-page tabs (formerly
                      StockTabBar/GemTabBar/SecretTabBar), sharing
                      `layoutId="nav-pill"` with Dashboard/Feed so the active
                      indicator slides between every item as one continuous bar.
                      No Overview entry -- Dashboard's own link already covers
                      that route (see modes.ts). Shown at every width now, not
                      just desktop (`hidden sm:inline-flex` used to gate this to
                      `sm` and up) -- below that, the standalone mobile tab bar
                      components used to render *underneath* this shelf as their
                      own separate floating pill, which read as two competing
                      navs stacked on top of each other rather than the redesign's
                      one continuous vessel. This shelf's own `overflow-x-auto`
                      (see the `nav` above) already handles the case where every
                      item together is wider than the screen. */}
                  {activeMode.subTabs?.map((tab) => {
                    const tabActive = pathname.startsWith(tab.path);
                    return (
                      <Link
                        aria-current={tabActive ? 'page' : undefined}
                        className={`${TAB_CLASS} ${
                          tabActive ? 'text-foreground' : 'text-muted-foreground hover:text-foreground'
                        }`}
                        key={tab.path}
                        to={tab.path}
                      >
                        {tabActive && (
                          <motion.span
                            className="absolute inset-0 -z-10 rounded-[7px] bg-foreground/[0.07]"
                        style={NAV_PILL_STYLE}
                            layoutId="nav-pill"
                            transition={NAV_PILL_TRANSITION}
                          />
                        )}
                        {tab.label}
                        {/* Live breach count on the Stocks Health tab -- inline
                            text inside the Link, so it just widens the tab and
                            the vessel's own ResizeObserver re-measures. */}
                        {tab.badge === 'stocks-health' && stocksBreachCount > 0 && (
                          <span
                            className={`ml-1 rounded-[5px] px-1.5 font-mono text-[10px] ${
                              'bg-ember-500/15 text-ember-500'
                            }`}
                          >
                            {stocksBreachCount}
                          </span>
                        )}
                      </Link>
                    );
                  })}
                </nav>
                {/* Overflow signposts (#565): a chevron over whichever edge has
                    more tabs past it, on top of the existing edge fade. Pointer
                    affordances only -- every tab is already a focusable link,
                    and focusing one scrolls it into view natively. */}
                {shelfEdges.left && (
                  <button
                    aria-hidden
                    className={`${SHELF_CHEVRON_CLASS} left-1`}
                    onClick={() => scrollShelf(-1)}
                    style={SHELF_CHEVRON_STYLE}
                    tabIndex={-1}
                    type="button"
                  >
                    <ChevronLeft className="h-3 w-3" />
                  </button>
                )}
                {shelfEdges.right && (
                  <button
                    aria-hidden
                    className={`${SHELF_CHEVRON_CLASS} right-1`}
                    onClick={() => scrollShelf(1)}
                    style={SHELF_CHEVRON_STYLE}
                    tabIndex={-1}
                    type="button"
                  >
                    <ChevronRight className="h-3 w-3" />
                  </button>
                )}
              </div>
            </div>
          )}

          {/* Measurement-only copies of every browsable mode's shelf -- the
              source of the vessel's width cap (see `shelfMeasureRefs`). Same
              `TAB_CLASS` / gap / padding as the real shelf above so they
              measure identically at every breakpoint, minus `max-w-full` and
              `overflow-x-auto` (a natural width must not be clamped by its
              container). `absolute` + `invisible` keeps them out of layout,
              out of paint and out of the a11y tree; plain spans, so they add
              nothing to tab order either. */}
          {showShelf && (
            <div aria-hidden className="pointer-events-none invisible absolute left-0 top-0">
              {modes.map((mode, i) => (
                <nav
                  className="inline-flex gap-[3px] p-[7px] sm:gap-1"
                  key={mode.key}
                  ref={(el) => {
                    shelfMeasureRefs.current[i] = el;
                  }}
                >
                  <span className={TAB_CLASS}>
                    {mode.dashboardLabel ?? (
                      <>
                        <span className="sm:hidden">Dash</span>
                        <span className="hidden sm:inline">Dashboard</span>
                      </>
                    )}
                  </span>
                  {mode.feedPath && <span className={TAB_CLASS}>Feed</span>}
                  {mode.subTabs?.map((tab) => (
                    <span className={TAB_CLASS} key={tab.path}>
                      {tab.label}
                      {/* A badged tab reserves room for a two-digit count even
                          while the real count is 0 or not yet fetched (the
                          Stocks health query only runs in Stocks mode), so the
                          badge appearing can't widen the shelf past the cap
                          measured for it.
                          ponytail: two digits is the reservation; a three-digit
                          breach count just scrolls the shelf. */}
                      {tab.badge && <span className="ml-1 rounded-[5px] px-1.5 font-mono text-[10px]">00</span>}
                    </span>
                  ))}
                </nav>
              ))}
            </div>
          )}
        </div>
        )}

        {/* Task 21's right-anchored group: search, account, and Settings
            together in this trailing `1fr` column, per the mockup's
            `.topbar-right`. Account and Settings are always in flow at
            their natural size, so the group's own width (and thus the
            nav's centering) never shifts once mounted.

            Search is the one member that isn't a fixed size: it collapses
            to a 36px circle below `searchAlwaysOpenQuery(navWidth)` and
            expands to 190/260px on click. Reflowing the group on that
            expand would shove Account/Settings sideways every time search
            opens, so the fixed-size `h-9 w-9` wrapper below reserves only
            the collapsed circle's footprint in flow, while the actual
            pill renders `absolute right-0` inside it -- anchored to the
            wrapper's own right edge (i.e. flush against Account), growing
            *left* over whatever's behind it (nav, faded to opacity 0 by
            `squished` below) without changing the wrapper's own box. Once
            past the always-open breakpoint the pill is permanently at
            full width with nothing left to squish, so it renders directly
            in flow there instead -- the overlay trick is only needed for
            the collapsible band. */}
        <div className="flex w-fit items-center justify-end justify-self-end gap-2" ref={trailingRef}>
          {/* Search only searches already-traded entities, all behind the
              login wall now -- hidden entirely while logged out, where the
              only header controls are the wordmark and AccountMenu's Sign
              in. */}
          {isLoggedIn && !searchLocked && (searchAlwaysOpen ? (
            <EntitySearch alwaysOpen onOpenChange={setSearchOpen} open={searchOpen} />
          ) : (
            <div className="relative h-9 w-9 shrink-0">
              <div className="absolute right-0 top-0">
                <EntitySearch alwaysOpen={false} onOpenChange={setSearchOpen} open={searchOpen} />
              </div>
            </div>
          ))}
          {/* The standalone Settings gear that used to live here was
              removed -- it was fully redundant with the Settings link
              already inside AccountMenu's own dropdown (account-menu.tsx),
              and having both read as one control too many crammed into
              this corner. AccountMenu is now the sole element here. */}
          <AccountMenu />
        </div>
      </div>

      {/* About stays a footer link, and while on /about this slot is a
          plain circular back button (issue #232) -- the vessel above
          doesn't apply here at all (no shelf, per `showShelf`), so this
          renders as its own small standalone `.glass` circle rather than
          being part of that shape. */}
      {isAbout && (
        <div className="mt-3 flex justify-center">
          <button
            aria-label="Back"
            className="glass flex h-9 w-9 items-center justify-center rounded-full text-muted-foreground hover:text-foreground"
            onClick={() => navigate(-1)}
            type="button"
          >
            <ArrowLeft aria-hidden className="h-4 w-4" />
          </button>
        </div>
      )}
    </header>
  );
}
