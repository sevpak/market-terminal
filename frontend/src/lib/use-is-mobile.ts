import { useEffect, useState } from 'react';

const MOBILE_QUERY = '(max-width: 639px)';

/** Reactive `matchMedia` -- same pattern as the reduced-motion check in
 * layout.tsx's `useGlassSheen`, just reactive to viewport size instead of
 * a static user preference. */
export function useMediaQuery(query: string): boolean {
  const [matches, setMatches] = useState(() => window.matchMedia(query).matches);

  useEffect(() => {
    const mql = window.matchMedia(query);
    setMatches(mql.matches);
    const handleChange = (e: MediaQueryListEvent) => setMatches(e.matches);
    mql.addEventListener('change', handleChange);
    return () => mql.removeEventListener('change', handleChange);
  }, [query]);

  return matches;
}

/** Mirrors Tailwind's `sm` breakpoint (640px) -- true below it. */
export function useIsMobile(): boolean {
  return useMediaQuery(MOBILE_QUERY);
}
