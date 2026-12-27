import { useEffect, useRef, useState } from 'react';
import { useLocation, useNavigate } from 'react-router-dom';
import { useQuery } from '@tanstack/react-query';
import { AnimatePresence, motion } from 'motion/react';
import { Coins, Gem, LineChart, Search, User, X } from 'lucide-react';
import { api } from '@/lib/api';
import { useAuth } from '@/lib/use-auth';
import { useIsMobile } from '@/lib/use-is-mobile';

const COLLAPSED_SIZE = 36;
const DEBOUNCE_MS = 200;

/** Width of the expanded pill, by viewport. Since Task 21 the pill grows
 * left from an `absolute right-0` anchor inside a fixed `h-9 w-9` wrapper
 * in header.tsx's trailing flex group (flush against AccountMenu), rather
 * than hanging off nav's own edge -- these two constants only need to
 * agree with header.tsx's `searchAlwaysOpen` breakpoint math below, not
 * with any offset header.tsx derives from them (there isn't one anymore). */
export const EXPANDED_WIDTH_MOBILE = 190;
export const EXPANDED_WIDTH_DESKTOP = 260;

/** Horizontal room the *pill side* of the header needs inside the grid's
 * trailing `1fr` column before a permanently-expanded pill stops running
 * into the logo/nav: the pill's own width, the 8px gap to AccountMenu,
 * AccountMenu's own 36px box, minus the 20px column gap already counted in
 * the column's own width, plus 8px of breathing room. */
const GEAR_CLEARANCE = EXPANDED_WIDTH_DESKTOP + 8 + 36 - 20 + 8;
/** Cross-browser subpixel/font-rendering slack on top of the exact
 * breakeven -- also covers the ~5px of `nav`'s own padding that
 * `scrollWidth` doesn't report. */
const BREAKPOINT_MARGIN = 20;

/** Above the returned width the pill stops collapsing to a circle and just
 * sits there permanently showing the mockup's placeholder + `/` hint (spec
 * §6.3's `.search`). Below it the collapse-to-circle behavior stays --
 * there is genuinely not enough room between the logo and the trailing
 * group for both a centered nav and a 260px pill at those widths, which is
 * why this is a third band rather than a plain desktop/mobile split.
 *
 * The number is geometry, not taste, and it depends on how wide the mode
 * nav actually is *this session* -- a logged-out visitor sees one mode, an
 * owner sees five, and the pill has correspondingly more or less room.
 * Since Task 21 the trailing group (search + AccountMenu, no separate
 * gear) sits in the grid's trailing `1fr` column same as before, so the
 * same grid algebra as the `min-[950px]:` nav cap above it still applies:
 * each outer column is
 * `L = (viewport - 64px padding - 40px gaps - navWidth) / 2`, and clearing
 * the trailing group needs `L >= GEAR_CLEARANCE`, i.e.
 * `viewport >= 2 * GEAR_CLEARANCE + 104 + navWidth`. Header measures
 * `navWidth` live rather than assuming the 5-mode worst case (~542px,
 * which lands at 1250 -- see task-19-report.md); a one-mode session's nav
 * is ~210px and gets the wide pill from ~920px instead. */
export function searchAlwaysOpenQuery(navWidth: number): string {
  return `(min-width: ${Math.ceil(2 * GEAR_CLEARANCE + 104 + navWidth) + BREAKPOINT_MARGIN}px)`;
}

export function shouldEnableStockSearch(onStocksPath: boolean, hasStockAccess: boolean) {
  return onStocksPath && hasStockAccess;
}

/** Gem Market's own 3 entities -- unlike stocks (21 tickers, fetched once
 * and filtered client-side) or the crypto side (an actual `/api/search`
 * endpoint), this list is small and fixed enough to just be a constant;
 * no query needed. Casing matches `gem_type` exactly (db.py), same as the
 * header's own Diamond/Emerald/Sapphire sub-tabs (modes.ts). */
const GEM_TYPES = ['Diamond', 'Emerald', 'Sapphire'];

interface EntitySearchProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  /** True once the viewport is past `searchAlwaysOpenQuery(navWidth)`.
   * Owned by Header because only Header can measure the nav the threshold
   * depends on. */
  alwaysOpen: boolean;
}

/** The header's search pill -- a `.glass` bubble matching the nav pill
 * beside it (same material, same ~36px height), with a `.glass-popover`
 * results dropdown beneath it (same floating-overlay material
 * `date-range-filter.tsx` uses). Results only ever cover a coin/player
 * that's actually been observed trading at least once -- see
 * `/api/search`'s own doc comment for why (no upstream directory endpoint
 * exists for either).
 *
 * Above `searchAlwaysOpenQuery(navWidth)` it's the mockup's `.search`: a
 * permanently-visible pill showing a magnifier, a "Find token or player"
 * placeholder and a `/` shortcut hint, focusable by click or by pressing
 * `/`. Below it, it's still a 36px circle that expands on click -- see
 * that constant for why that band can't have the wide pill.
 *
 * `open` is owned by `Header`, not local state -- while the pill still
 * collapses, Header needs to know when search is open to squish the
 * nav/account pills into the small arrow button and reposition this
 * component to expand leftward instead of off the right edge of the
 * screen (see header.tsx). Once always-open, `open` degrades to "the user
 * is actually engaged with search" -- it gates the dropdown and the
 * clear-on-close, but no longer the pill's own size or position. */
export function EntitySearch({ open, onOpenChange, alwaysOpen }: EntitySearchProps) {
  const [query, setQuery] = useState('');
  const [debounced, setDebounced] = useState('');
  const containerRef = useRef<HTMLDivElement>(null);
  const inputRef = useRef<HTMLInputElement>(null);
  const navigate = useNavigate();
  const isMobile = useIsMobile();
  // What the pill *looks* like. `open` still means "engaged" (dropdown,
  // clear-on-close); above the wide breakpoint the pill is drawn expanded
  // regardless.
  const expanded = open || alwaysOpen;
  const expandedWidth = isMobile ? EXPANDED_WIDTH_MOBILE : EXPANDED_WIDTH_DESKTOP;
  // Stock Terminal's search is scoped to the 21 tracked stocks, and Gem
  // Market's to its 3 gem types -- neither shares entities with the
  // crypto side's tokens/players, so searching one from another mode
  // would only ever return "no results" or (worse) a false-looking
  // match. `onStocksPath`/`onGemsPath` mirror header.tsx's own mode
  // detection.
  const pathname = useLocation().pathname;
  const onStocksPath = pathname.startsWith('/stocks');
  const onGemsPath = pathname.startsWith('/gems');
  const { hasStockAccess } = useAuth();

  // At every screen size, this pill's expanded size now reads as "the
  // same size, same place" as the switcher pill it replaces (header.tsx),
  // so an animated *width grow* out from the collapsed circle no longer
  // made sense -- the pill now jumps straight to its new width/position
  // and just fades in there instead (nav's own opacity fade, already
  // separate, is what makes it read as one dissolving into the other).
  // A plain CSS transition can't do that fade on its own, since both
  // resting states already read `opacity: 1` -- there's no value change
  // to transition between. Only a class-driven `@keyframes` replays on
  // demand, and only if the class name actually changes between
  // renders, which is why this alternates between two functionally
  // identical, differently-named classes (index.css) every time `open`
  // flips, skipping the very first mount so the collapsed icon doesn't
  // flash on initial page load.
  //
  // Skipped entirely once the pill is always open: nothing crossfades
  // there (nav never squishes away, the pill never changes size or
  // place), so replaying a fade on every focus would just be a flicker.
  const [fadeClass, setFadeClass] = useState('');
  const mountedRef = useRef(false);
  useEffect(() => {
    if (!mountedRef.current) {
      mountedRef.current = true;
      return;
    }
    if (alwaysOpen) return;
    setFadeClass((prev) => (prev === 'search-pill-fade-in' ? 'search-pill-fade-in-alt' : 'search-pill-fade-in'));
  }, [open, alwaysOpen]);

  // While the pill collapses back to a circle, closing it takes the text
  // off screen with it, so *any* close discards the query -- the X button,
  // Escape, click-outside, or the mobile arrow button up in Header.
  //
  // Once the pill is always open it stays visibly on screen with the text
  // still in it, so silently wiping it on a click-away would look like the
  // field ate what was typed for no reason. There, only an explicit
  // dismissal clears (`dismiss()` below); a plain click-away just drops
  // the dropdown and leaves the text where the user can see it and pick up
  // where they left off.
  useEffect(() => {
    if (!open && !alwaysOpen) {
      setQuery('');
      setDebounced('');
    }
  }, [open, alwaysOpen]);

  // Debounced so a fast typist doesn't fire a request every keystroke --
  // the endpoint itself is cheap (local SQLite, capped result count), but
  // there's no reason to hit it more often than the user can actually
  // read the dropdown update.
  useEffect(() => {
    const id = setTimeout(() => setDebounced(query.trim()), DEBOUNCE_MS);
    return () => clearTimeout(id);
  }, [query]);

  const hasQuery = debounced.length > 0;
  const { data, isFetching: cryptoFetching } = useQuery({
    queryKey: ['search', debounced],
    queryFn: () => api.search(debounced),
    enabled: hasQuery && !onStocksPath && !onGemsPath,
  });
  // Fetches the full 21-stock list once (not per-keystroke) and filters
  // client-side -- there's no dedicated stock-search endpoint, and 21
  // rows is cheap enough that a dedicated backend route isn't worth it
  // yet. Only enabled for users with effective Stocks access.
  const { data: stocksList, isFetching: stocksFetching } = useQuery({
    queryKey: ['admin-stocks-search-source'],
    queryFn: api.adminStocks,
    enabled: shouldEnableStockSearch(onStocksPath, hasStockAccess),
  });
  // Gems has no fetch to wait on at all -- GEM_TYPES is a local constant.
  const isFetching = onStocksPath ? stocksFetching : onGemsPath ? false : cryptoFetching;

  // Click-away: drop the dropdown only. Below the breakpoint the effect
  // above still clears, because the pill itself is going away.
  function close() {
    onOpenChange(false);
  }

  // Deliberate "I'm done with this search": the X, Escape, or following a
  // result. Clears in both bands -- above the breakpoint the effect won't
  // do it, and leaving stale text sitting in a pill the user just
  // dismissed would be the opposite bug.
  function dismiss() {
    setQuery('');
    setDebounced('');
    onOpenChange(false);
  }

  function openAndFocus() {
    onOpenChange(true);
    requestAnimationFrame(() => inputRef.current?.focus());
  }

  // The `/` hint the pill now renders has to actually do something.
  // Ignored while the user is already typing somewhere (any input,
  // textarea or contenteditable) or holding a modifier, so it can't eat a
  // literal slash or a browser shortcut.
  useEffect(() => {
    function onKeyDown(e: KeyboardEvent) {
      if (e.key !== '/' || e.metaKey || e.ctrlKey || e.altKey) return;
      const target = e.target as HTMLElement | null;
      if (target?.isContentEditable || target?.tagName === 'INPUT' || target?.tagName === 'TEXTAREA') return;
      e.preventDefault();
      openAndFocus();
    }
    document.addEventListener('keydown', onKeyDown);
    return () => document.removeEventListener('keydown', onKeyDown);
  }, []);

  function goTo(path: string) {
    navigate(path);
    dismiss();
  }

  // Click-outside + Escape close it -- the same plain-listener pattern
  // Layout's `useGlassSheen` already uses for a document-level pointer
  // listener, rather than pulling in a library for this (MUI's
  // ClickAwayListener is a confirmed, scoped exception to "Bklit is
  // vendored, not installed" for exactly one component -- see
  // date-range-filter.tsx -- not a general pattern to reach for again).
  useEffect(() => {
    if (!open) return;
    function onPointerDown(e: PointerEvent) {
      if (!containerRef.current?.contains(e.target as Node)) close();
    }
    function onKeyDown(e: KeyboardEvent) {
      if (e.key === 'Escape') dismiss();
    }
    document.addEventListener('pointerdown', onPointerDown);
    document.addEventListener('keydown', onKeyDown);
    return () => {
      document.removeEventListener('pointerdown', onPointerDown);
      document.removeEventListener('keydown', onKeyDown);
    };
  }, [open]);

  const tokens = onStocksPath || onGemsPath ? [] : data?.tokens ?? [];
  const players = onStocksPath || onGemsPath ? [] : data?.players ?? [];
  const q = debounced.toLowerCase();
  const matchingStocks = onStocksPath
    ? (stocksList ?? [])
        .filter((s) => s.symbol.toLowerCase().includes(q) || (s.name ?? '').toLowerCase().includes(q))
        .slice(0, 8)
    : [];
  const matchingGems = onGemsPath ? GEM_TYPES.filter((g) => g.toLowerCase().includes(q)) : [];
  const noResults = onStocksPath
    ? hasQuery && !isFetching && matchingStocks.length === 0
    : onGemsPath
      ? hasQuery && matchingGems.length === 0
      : hasQuery && !isFetching && tokens.length === 0 && players.length === 0;

  return (
    <div className="relative" ref={containerRef}>
      {/* Width jumps straight to its target instantly (no transition) at
          every screen size now -- see the `fadeClass` comment above for
          why: the fade-in is what sells the "reveal" now, not a grow
          animation, since search ends up the same size/place as the
          switcher pill it replaces regardless of viewport width. */}
      <div
        className={`glass flex h-9 items-center overflow-hidden rounded-[10px] transition-[border-color] duration-[250ms] hover:border-[hsl(var(--mode-accent)/0.45)] ${fadeClass}`}
        style={{ width: expanded ? expandedWidth : COLLAPSED_SIZE }}
      >
        {!expanded ? (
          <button
            aria-label={onStocksPath ? 'Search stocks' : onGemsPath ? 'Search gems' : 'Search coins and players'}
            className="flex h-9 w-9 shrink-0 items-center justify-center text-muted-foreground hover:text-foreground"
            onClick={openAndFocus}
            type="button"
          >
            <Search aria-hidden className="h-4 w-4" />
          </button>
        ) : (
          <div className="flex h-9 w-full items-center gap-[10px] px-[14px] font-mono text-[12px] text-dust-500">
            <Search aria-hidden className="h-3.5 w-3.5 shrink-0 text-muted-foreground" />
            <input
              // `font-semibold` + `sm:text-[13px]` match the switcher
              // pill's own nav-link text (header.tsx) exactly at desktop
              // width. The *actual* font-size stays `text-base` (16px)
              // below `sm` regardless -- iOS Safari auto-zooms the whole
              // page on focus for any input under 16px, and 16px is the
              // documented threshold that suppresses it; there's no other
              // way to opt out short of disabling pinch-zoom entirely via
              // the viewport meta tag, which would be worse (kills a real
              // accessibility feature for everyone, not just this one
              // focus moment). To still *look* like the switcher's 12px
              // on mobile, a `transform: scale()` shrinks it visually
              // without touching the font-size iOS actually checks --
              // `transformOrigin: left` keeps the shrink anchored to
              // where the text starts (by the search icon) instead of
              // shrinking toward the input's own center and drifting
              // left. Caveat, tried deliberately anyway: the caret and
              // native text-selection UI are laid out at the real 16px
              // and only visually scaled down with everything else, so
              // tapping to place the cursor mid-string can land a pixel
              // or two off from the scaled glyph underneath it. If that
              // turns out to bother more than the size mismatch it fixes,
              // the fallback is just letting this read at 16px unscaled.
              className="w-full min-w-0 bg-transparent text-base font-semibold text-foreground placeholder:text-muted-foreground focus:outline-none sm:text-[13px]"
              style={isMobile ? { transform: 'scale(0.75)', transformOrigin: 'left center' } : undefined}
              onChange={(e) => setQuery(e.target.value)}
              // Focusing *is* opening now -- above the wide breakpoint
              // there's no expand click to do it, and below it this is a
              // no-op (the pill only renders this input once open).
              onFocus={() => onOpenChange(true)}
              // The full "Search coin or player…" has plenty of room on
              // desktop (260px pill, 13px text) but was getting cut off
              // mid-word on mobile, where the pill is only 190px at a much
              // larger 16px font -- there just isn't 127px+ of room left
              // for it once the icon, padding, and close button are
              // accounted for. Shorter but still clear at that size.
              // `isMobile` is checked first -- the 190px pill is just as
              // narrow on the Stocks path, so "Search stocks…" needs to
              // give way to the short mobile placeholder there too, not
              // just on the crypto/player branch (it was overflowing into
              // the close button, issue reported on the mobile Stocks page).
              // The desktop copy is the mockup's own ("Find token or
              // player", spec §6.3) now that it's permanently on screen
              // rather than only visible mid-interaction.
              placeholder={isMobile ? 'Search…' : onStocksPath ? 'Find a stock' : onGemsPath ? 'Find a gem' : 'Find token or player'}
              ref={inputRef}
              value={query}
            />
            {/* The mockup's `.kbd` hint sits where the close button
                otherwise would: with the pill permanently open and empty
                there's nothing to close, and once there *is* a query the
                shortcut hint is redundant. Never shown while the pill is
                the collapse-on-close kind (below the wide breakpoint) --
                there the X is the only way back to the circle. */}
            {alwaysOpen && !query ? (
              <span
                aria-hidden
                className="shrink-0 rounded-[5px] border border-[hsl(var(--obsidian-700))] px-[6px] py-[2px] text-[10px] leading-none text-dust-500"
              >
                /
              </span>
            ) : (
              <button
                aria-label="Close search"
                className="flex h-6 w-6 shrink-0 items-center justify-center rounded-full text-muted-foreground hover:text-foreground"
                onClick={dismiss}
                type="button"
              >
                <X aria-hidden className="h-3.5 w-3.5" />
              </button>
            )}
          </div>
        )}
      </div>

      <AnimatePresence>
        {open && hasQuery && (
          <motion.div
            animate={{ opacity: 1, y: 0 }}
            // Centered under the pill at every screen size, matching
            // `EntitySearch` itself now always being the header's
            // centered element once open (header.tsx) -- previously
            // right-aligned on desktop, back when only mobile centered
            // the pill and a wider (256/288px) dropdown right-aligned to
            // a still off-to-one-side 260px pill looked fine; centered
            // under a *centered* pill of any width still looks right, so
            // there's no longer a reason for the two to diverge.
            //
            // Centering uses `left-1/2` + a fixed negative `margin-left`
            // (half of the current breakpoint's width -- `-ml-32` for
            // `w-64`'s 256px below `sm`, `-ml-36` for `w-72`'s 288px at
            // `sm` and up), not `-translate-x-1/2` -- this element's own
            // `animate` prop (the y-slide-in) writes an inline
            // `transform`, which completely replaces whatever a
            // `-translate-x-1/2` *class* would otherwise contribute
            // (inline styles win outright over classes for the same CSS
            // property, they don't merge). With the class silently
            // losing that fight, `left-1/2` alone was positioning this
            // dropdown's *left* edge at the pill's horizontal center and
            // then letting its full width run off to the right --
            // confirmed live as "rendered off the page." Margin doesn't
            // touch `transform` at all, so it can't be clobbered the
            // same way (the same fix as the search wrapper's own
            // vertical centering elsewhere in this file).
            className="glass-popover absolute left-1/2 top-[calc(100%+8px)] z-20 -ml-32 max-h-80 w-64 overflow-y-auto rounded-2xl p-2 sm:-ml-36 sm:w-72"
            exit={{ opacity: 0, y: -4 }}
            initial={{ opacity: 0, y: -4 }}
            // `.glass-popover`'s own fill (0.35 alpha) is tuned for a
            // calendar sitting over ordinary body text -- floating this
            // dropdown directly over the hero's huge glowing price digits
            // let a lot more bright green bleed through than that, to the
            // point of being hard to read (confirmed live). Overriding just
            // the background-color here (inline, so it wins over the
            // shared class regardless of stylesheet order) keeps the same
            // blur/border/shadow recipe but makes the fill itself much less
            // transparent, without changing `.glass-popover` for its other
            // caller (date-range-filter.tsx's calendar).
            style={{ backgroundColor: 'hsl(var(--obsidian-800) / 0.96)' }}
            transition={{ duration: 0.15 }}
          >
            {isFetching && !data ? (
              <div className="px-3 py-4 text-center text-[12px] text-muted-foreground">searching…</div>
            ) : noResults ? (
              <div className="px-3 py-4 text-center text-[12px] text-muted-foreground">no results for &ldquo;{debounced}&rdquo;</div>
            ) : onStocksPath ? (
              <div>
                <div className="px-3 pb-1 pt-2 font-mono text-[10.5px] uppercase tracking-wider text-muted-foreground">Stocks</div>
                {matchingStocks.map((s) => (
                  <button
                    className="flex w-full items-center gap-2 rounded-xl px-3 py-2 text-left text-[13px] text-foreground hover:bg-white/5"
                    key={s.symbol}
                    onClick={() => goTo(`/stocks/${encodeURIComponent(s.symbol)}`)}
                    type="button"
                  >
                    <LineChart aria-hidden className="h-3.5 w-3.5 shrink-0 text-muted-foreground" />
                    <span className="truncate">{s.symbol}</span>
                    {s.name && <span className="truncate text-muted-foreground">{s.name}</span>}
                  </button>
                ))}
              </div>
            ) : onGemsPath ? (
              <div>
                <div className="px-3 pb-1 pt-2 font-mono text-[10.5px] uppercase tracking-wider text-muted-foreground">Gems</div>
                {matchingGems.map((gemType) => (
                  <button
                    className="flex w-full items-center gap-2 rounded-xl px-3 py-2 text-left text-[13px] text-foreground hover:bg-white/5"
                    key={gemType}
                    onClick={() => goTo(`/gems/${gemType}`)}
                    type="button"
                  >
                    <Gem aria-hidden className="h-3.5 w-3.5 shrink-0 text-muted-foreground" />
                    <span className="truncate">{gemType}</span>
                  </button>
                ))}
              </div>
            ) : (
              <>
                {tokens.length > 0 && (
                  <div className="mb-1">
                    <div className="px-3 pb-1 pt-2 font-mono text-[10.5px] uppercase tracking-wider text-muted-foreground">Coins</div>
                    {tokens.map((ticker) => (
                      <button
                        className="flex w-full items-center gap-2 rounded-xl px-3 py-2 text-left text-[13px] text-foreground hover:bg-white/5"
                        key={ticker}
                        onClick={() => goTo(`/obsidian/token/${encodeURIComponent(ticker)}`)}
                        type="button"
                      >
                        <Coins aria-hidden className="h-3.5 w-3.5 shrink-0 text-muted-foreground" />
                        <span className="truncate">{ticker}</span>
                      </button>
                    ))}
                  </div>
                )}
                {players.length > 0 && (
                  <div>
                    <div className="px-3 pb-1 pt-2 font-mono text-[10.5px] uppercase tracking-wider text-muted-foreground">Players</div>
                    {players.map((username) => (
                      <button
                        className="flex w-full items-center gap-2 rounded-xl px-3 py-2 text-left text-[13px] text-foreground hover:bg-white/5"
                        key={username}
                        onClick={() => goTo(`/obsidian/player/${encodeURIComponent(username)}`)}
                        type="button"
                      >
                        <User aria-hidden className="h-3.5 w-3.5 shrink-0 text-muted-foreground" />
                        <span className="truncate">{username}</span>
                      </button>
                    ))}
                  </div>
                )}
              </>
            )}
          </motion.div>
        )}
      </AnimatePresence>
    </div>
  );
}
