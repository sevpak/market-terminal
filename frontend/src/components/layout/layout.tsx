import { useEffect, useState, type CSSProperties } from 'react';
import { Outlet, useLocation } from 'react-router-dom';
import { Header } from '@/components/layout/header';
import { Footer } from '@/components/layout/footer';
import { DemoViewBanner } from '@/components/layout/demo-view-banner';
import { ErrorBoundary } from '@/components/error-boundary';
import { LoadingIntro, hasShownIntro } from '@/components/intro/loading-intro';
import { useSettingsThemeMode } from '@/lib/use-settings-theme-mode';
import { getActiveMode } from '@/lib/modes';

/** Delegated pointermove listener for the .glass cursor sheen (see
 * index.css) -- one listener for the whole app rather than one per panel,
 * since every glass surface needs the same --mx/--my tracking. Skipped
 * entirely under prefers-reduced-motion. */
function useGlassSheen() {
  useEffect(() => {
    if (window.matchMedia('(prefers-reduced-motion: reduce)').matches) return;
    function onPointerMove(e: PointerEvent) {
      const target = (e.target as Element | null)?.closest?.('.glass');
      if (!target) return;
      const rect = target.getBoundingClientRect();
      (target as HTMLElement).style.setProperty('--mx', `${e.clientX - rect.left}px`);
      (target as HTMLElement).style.setProperty('--my', `${e.clientY - rect.top}px`);
    }
    window.addEventListener('pointermove', onPointerMove, { passive: true });
    return () => window.removeEventListener('pointermove', onPointerMove);
  }, []);
}

export function Layout() {
  useGlassSheen();
  const { pathname } = useLocation();
  // Lazy initializer runs synchronously during the first render -- this is
  // what avoids a first-paint flash of the real header/dashboard before
  // the intro takes over. The effect below still runs after this (and on
  // every later pathname change) but for the very first render it's a
  // no-op confirming what this initializer already computed; the earlier
  // useEffect-only version left a real window where React had already
  // painted Header+Outlet before the effect could flip showIntro to true.
  const [showIntro, setShowIntro] = useState(() => pathname === '/' && !hasShownIntro());
  const settingsThemeMode = useSettingsThemeMode();

  // The active room's accent. /settings and /about have no mode prefix in
  // their pathname, so they resolve through the same settings-theme hook
  // the header and old field modifier already used.
  const accentVar =
    pathname === '/settings' || pathname === '/about'
      ? settingsThemeMode.accentVar
      : getActiveMode(pathname).accentVar;

  // Layout mounts once for the whole app lifetime (React Router only
  // swaps the Outlet's child across navigations) -- this effect, not a
  // one-time init, is what lets the intro still fire if the session's
  // first page was a deep link elsewhere and the user navigates to `/`
  // later. Leaving `/` also cancels an in-flight intro (e.g. the user
  // types a different URL into the address bar mid-intro).
  useEffect(() => {
    if (pathname === '/') {
      if (!hasShownIntro()) setShowIntro(true);
    } else {
      setShowIntro(false);
    }
  }, [pathname]);

  if (showIntro) {
    return <LoadingIntro onDone={() => setShowIntro(false)} />;
  }

  return (
    <div className="min-h-screen overflow-x-clip bg-background">
      {/* `.room-field` bleeds `-40%` past `.room`'s own (narrower,
          max-w-[1260px]) edges as a decorative tint, which is fine as long
          as it stays inside the viewport. `body { overflow-x: hidden }`
          does NOT contain a case where it doesn't (the scroll container is
          `<html>`, which stays `visible`), so on iOS the document's layout
          width can exceed the visual viewport and Safari shrink-to-fits the
          whole page -- re-evaluated on every reflow (address-bar toggle,
          live-price count-up), which reads as a zoom that flickers in and
          out. Clipping here, on the actual full-width shell, stops that
          without also cutting the bleed off at `.room`'s own narrow box
          (which happened when this lived on `.room` itself -- visible as
          dead unlit margins on wide desktop viewports). */}
      <div aria-hidden className="instrument-field" />
      {/* `.instrument-field` is `position: fixed` with
          `z-index: 0` -- per CSS's painting-order rules, plain static
          (non-positioned) siblings actually paint *behind* a z-index:0
          positioned element, not in front of it, regardless of DOM order
          (positioned descendants are one whole painting step, ordinary
          in-flow block boxes are an earlier one). This one `relative`
          wrapper puts Header/main/Footer into that same positioned step as
          the glow, so tree order (this wrapper comes after it) is what
          decides they paint on top. */}
      {/* `--mode-accent` is set here, not on `.room`, because `Header` is a
          *sibling* of `<main>` -- scoped to the room, every CSS
          `hsl(var(--mode-accent))` consumer in the header (the search
          pill's hover glow, the logo mark, the shelf's active-tab hairline)
          fell back to `:root`'s Obsidian green in
          every mode. This wrapper is the nearest common ancestor of
          Header/main/Footer, so one declaration tints the whole shell. */}
      <div className="relative" style={{ '--mode-accent': `var(${accentVar})` } as CSSProperties}>
        {/* #126: first Tab stop. Focuses <main> directly instead of
            following the hash, so the URL never picks up #main-content. */}
        <a
          className="skip-link"
          href="#main-content"
          onClick={(e) => {
            e.preventDefault();
            document.getElementById('main-content')?.focus();
          }}
        >
          Skip to content
        </a>
        <DemoViewBanner />
        <Header />
        <main className="room mx-auto max-w-[1260px] px-4 pb-16 pt-8 outline-none sm:px-6" id="main-content" tabIndex={-1}>
          <div aria-hidden className="room-field" />
          <div className="room-inner">
            <ErrorBoundary key={pathname}>
              <Outlet />
            </ErrorBoundary>
          </div>
        </main>
        <Footer />
      </div>
    </div>
  );
}
