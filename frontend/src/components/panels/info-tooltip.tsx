import { useEffect, useId, useLayoutEffect, useRef, useState, type ReactNode } from 'react';
import { createPortal } from 'react-dom';

/** Plain-language description for a stat-heavy panel title (issue #308)
 * -- a small "?" icon that reveals `text` on hover/focus. Portalled to
 * `document.body` (Task 5, the redesign `.glass` clipping audit): `.glass` now
 * sets `overflow: hidden`, and this tooltip renders inside `Panel`'s
 * `<h2>` which sits inside a `.glass` `<section>`, so an in-place
 * `absolute` popover would get clipped at the panel's edge. Position is
 * measured from the trigger's own rect rather than tracked continuously:
 * the tooltip is hover/focus-scoped and there's no reason to pay for a
 * resize/scroll listener on every panel on the page. */
export function InfoTooltip({ text }: { text: string }) {
  const btnRef = useRef<HTMLButtonElement>(null);
  const [open, setOpen] = useState(false);
  const [pos, setPos] = useState<{ top: number; left: number } | null>(null);

  useLayoutEffect(() => {
    if (!open || !btnRef.current) return;
    const r = btnRef.current.getBoundingClientRect();
    setPos({ top: r.bottom + window.scrollY + 8, left: r.left + window.scrollX + r.width / 2 });
  }, [open]);

  return (
    <span className="relative inline-flex shrink-0">
      <button
        aria-label="What does this measure?"
        className="ml-1.5 flex h-4 w-4 items-center justify-center rounded-full border border-white/15 font-mono text-[9px] normal-case tracking-normal text-muted-foreground transition-colors hover:border-white/30 hover:text-foreground focus:outline-none focus-visible:ring-1 focus-visible:ring-white/40"
        onBlur={() => setOpen(false)}
        onFocus={() => setOpen(true)}
        onMouseEnter={() => setOpen(true)}
        onMouseLeave={() => setOpen(false)}
        ref={btnRef}
        type="button"
      >
        ?
      </button>
      {open && pos && createPortal(
        <span
          className="glass glass-popover pointer-events-none absolute z-50 w-64 max-w-[calc(100vw-2.5rem)] -translate-x-1/2 rounded-lg px-3 py-2 text-left font-mono text-[11px] normal-case leading-relaxed tracking-normal text-muted-foreground shadow-lg"
          role="tooltip"
          // More opaque than .glass-popover's own fill (issue #319): panel
          // content directly beneath the icon otherwise bleeds through and
          // makes both readable on narrow panels.
          style={{ top: pos.top, left: pos.left, backgroundColor: 'hsl(var(--obsidian-900) / 0.97)' }}
        >
          {text}
        </span>,
        document.body,
      )}
    </span>
  );
}

/** On-demand detail disclosure for provenance and data-quality metadata.
 * Same portal treatment as InfoTooltip above, for the same reason. Outside-
 * click detection checks both the trigger wrapper and the portalled bubble,
 * since the bubble is no longer a DOM descendant of the wrapper once
 * portalled. */
export function DetailsTooltip({ children }: { children: ReactNode }) {
  const [open, setOpen] = useState(false);
  const id = useId();
  const wrapperRef = useRef<HTMLSpanElement>(null);
  const bubbleRef = useRef<HTMLDivElement>(null);
  const [pos, setPos] = useState<{ top: number; left: number } | null>(null);

  useLayoutEffect(() => {
    if (!open || !wrapperRef.current) return;
    const r = wrapperRef.current.getBoundingClientRect();
    setPos({ top: r.bottom + window.scrollY + 8, left: r.left + window.scrollX + r.width / 2 });
  }, [open]);

  useEffect(() => {
    if (!open) return;
    const closeOnOutsideClick = (event: MouseEvent) => {
      const target = event.target as Node;
      if (wrapperRef.current?.contains(target)) return;
      if (bubbleRef.current?.contains(target)) return;
      setOpen(false);
    };
    const closeOnEscape = (event: KeyboardEvent) => {
      if (event.key === 'Escape') setOpen(false);
    };
    document.addEventListener('mousedown', closeOnOutsideClick);
    document.addEventListener('keydown', closeOnEscape);
    return () => {
      document.removeEventListener('mousedown', closeOnOutsideClick);
      document.removeEventListener('keydown', closeOnEscape);
    };
  }, [open]);

  return (
    <span ref={wrapperRef} className="group relative inline-flex shrink-0">
      <button
        aria-controls={id}
        aria-expanded={open}
        aria-label="Show data details"
        className="ml-1 flex h-4 w-4 items-center justify-center rounded-full border border-ember-500/50 font-mono text-[10px] normal-case tracking-normal text-ember-500 transition-colors hover:border-ember-500 hover:bg-ember-500/10 focus:outline-none focus-visible:ring-1 focus-visible:ring-ember-500/60"
        onClick={() => setOpen((value) => !value)}
        type="button"
      >
        !
      </button>
      {open && pos && createPortal(
        <div
          className="glass glass-popover absolute z-50 -translate-x-1/2 rounded-lg px-3 py-2 shadow-lg"
          aria-label="Data details"
          id={id}
          ref={bubbleRef}
          role="dialog"
          style={{ top: pos.top, left: pos.left, backgroundColor: 'hsl(var(--obsidian-900) / 0.97)' }}
        >
          {children}
        </div>,
        document.body,
      )}
    </span>
  );
}
