import { useEffect, useRef } from 'react';

/** Fades the canvas out at its own top/bottom edges so the lines don't end
 * in a hard clip. No veil/darkening layer here: Layout's own `.room-field`
 * (index.css) already paints the room's accent-tinted ambient background on
 * every page, including this one. An earlier version of this component drew
 * its own full-bleed veil on top of that -- two independently-bounded
 * gradients doing the same job, at different math, produced a visible seam
 * where their edges disagreed. Only draw the decorative lines here; let
 * `.room-field` own the background. */
const MASK = 'linear-gradient(180deg, transparent, #000 20%, #000 80%, transparent)';

const LINE_ALPHA = 0.22;
const SEGMENTS = 22;

/**
 * Ambient "price tape" backdrop for the logged-out landing and the Pro
 * upgrade hero: a handful of slow, gently-wobbling polylines drifting
 * leftward. Entirely decorative noise, not a chart -- the landing page's
 * real numbers come only from the curated `/api/public/landing-stats`
 * endpoint (app.py), rendered separately in its own teaser panel.
 *
 * Absolutely positioned; give the parent `position: relative` and put the
 * page content in a `relative z-10` sibling after it.
 */
export function PriceTape() {
  const ref = useRef<HTMLCanvasElement>(null);

  useEffect(() => {
    const canvas = ref.current;
    const ctx = canvas?.getContext('2d');
    if (!canvas || !ctx) return;

    const reduce = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
    // One hue, the room's own accent, never a second decorative colour.
    // getComputedStyle resolves the var() chain Layout sets on the shell.
    const accent = getComputedStyle(canvas).getPropertyValue('--mode-accent').trim() || '137 65% 55%';
    const stroke = `hsl(${accent} / ${LINE_ALPHA})`;
    const dpr = Math.min(window.devicePixelRatio || 1, 2);

    let w = 0;
    let h = 0;
    let frame = 0;
    let lines: { baseY: number; pts: number[]; speed: number; offset: number }[] = [];

    function build() {
      const count = Math.max(5, Math.min(8, Math.floor(w / 170)));
      lines = Array.from({ length: count }, (_, i) => {
        const pts: number[] = [];
        let v = 0;
        for (let s = 0; s <= SEGMENTS; s++) {
          v += (Math.random() - 0.48) * h * 0.03;
          v = Math.max(-h * 0.16, Math.min(h * 0.16, v));
          pts.push(v);
        }
        return {
          baseY: h * (0.15 + 0.7 * (i / Math.max(1, count - 1))),
          pts,
          speed: 0.15 + Math.random() * 0.25,
          offset: Math.random() * 1000,
        };
      });
    }

    function draw(t: number) {
      ctx!.clearRect(0, 0, w, h);
      ctx!.strokeStyle = stroke;
      ctx!.lineWidth = 1.1;
      for (const line of lines) {
        const scroll = reduce ? 0 : (t * 0.00002 * line.speed + line.offset) % 1;
        ctx!.beginPath();
        for (let s = 0; s <= SEGMENTS; s++) {
          const x = (s / SEGMENTS) * w - scroll * (w / SEGMENTS);
          const y = line.baseY + line.pts[s];
          if (s === 0) ctx!.moveTo(x, y);
          else ctx!.lineTo(x, y);
        }
        ctx!.stroke();
      }
      if (!reduce) frame = requestAnimationFrame(draw);
    }

    function resize() {
      const nw = canvas!.clientWidth;
      const nh = canvas!.clientHeight;
      if (!nw || !nh || (nw === w && nh === h)) return;
      w = nw;
      h = nh;
      canvas!.width = w * dpr;
      canvas!.height = h * dpr;
      ctx!.setTransform(dpr, 0, 0, dpr, 0, 0);
      build();
      // Under reduced motion there is no loop to repaint after a resize,
      // so the single static frame is redrawn here instead.
      if (reduce) draw(0);
    }

    // Observes the element, so this covers both window resizes and the hero
    // box growing/shrinking as its own content reflows.
    const observer = new ResizeObserver(resize);
    observer.observe(canvas);
    resize();
    if (!reduce) frame = requestAnimationFrame(draw);

    return () => {
      observer.disconnect();
      cancelAnimationFrame(frame);
    };
  }, []);

  return (
    <div
      aria-hidden
      className="pointer-events-none absolute inset-0 z-0 overflow-hidden"
      style={{ WebkitMaskImage: MASK, maskImage: MASK }}
    >
      <canvas className="absolute inset-0 h-full w-full" ref={ref} />
    </div>
  );
}
