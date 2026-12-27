import { useCallback, useEffect, useState, type RefObject } from 'react';

const FADE_PX = 20; // matches the old static .scroll-fade-x mask's hard-coded stop

export interface ScrollEdges {
  left: boolean;
  right: boolean;
}

/** Whether a horizontally-scrolling element currently has content hidden
 * past its left / right edge. Re-measures on scroll, on the element's own
 * resize (content changes included, via ResizeObserver) and on window
 * resize. Drives both the fade mask below and the header shelf's edge
 * chevrons. */
export function useScrollEdges(ref: RefObject<HTMLElement | null>): ScrollEdges {
  const [edges, setEdges] = useState<ScrollEdges>({ left: false, right: false });

  const measure = useCallback(() => {
    const el = ref.current;
    if (!el) return;
    const left = el.scrollLeft > 1;
    const right = el.scrollLeft + el.clientWidth < el.scrollWidth - 1;
    setEdges((prev) => (prev.left === left && prev.right === right ? prev : { left, right }));
  }, [ref]);

  useEffect(() => {
    const el = ref.current;
    if (!el) return;
    measure();
    el.addEventListener('scroll', measure, { passive: true });
    const ro = new ResizeObserver(measure);
    ro.observe(el);
    window.addEventListener('resize', measure);
    return () => {
      el.removeEventListener('scroll', measure);
      ro.disconnect();
      window.removeEventListener('resize', measure);
    };
    // Re-measure whenever the ref's element identity is stable across
    // renders; content changes inside it (e.g. mode-dependent pill counts)
    // still trigger via the ResizeObserver above.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [ref.current, measure]);

  return edges;
}

/** Overflow-aware replacement for the old always-on `.scroll-fade-x` CSS
 * mask (index.css), which faded both edges of a horizontally-scrolling row
 * unconditionally -- including rows whose content fits with nothing to
 * scroll to, which read as a stray decorative gradient with no purpose.
 * Only fades an edge while there's real content beyond it; returns
 * `undefined` (no mask, full opacity) once neither edge has anything to
 * scroll to. Apply the result as `style={{ WebkitMaskImage: mask, maskImage:
 * mask }}` on the same scrolling element the old class went on. */
export function scrollFadeMask({ left, right }: ScrollEdges): string | undefined {
  if (!left && !right) return undefined;
  return (
    `linear-gradient(to right, ${left ? 'transparent' : 'black'}, black ${FADE_PX}px, ` +
    `black calc(100% - ${FADE_PX}px), ${right ? 'transparent' : 'black'})`
  );
}

export function useScrollFadeMask(ref: RefObject<HTMLElement | null>): string | undefined {
  return scrollFadeMask(useScrollEdges(ref));
}
