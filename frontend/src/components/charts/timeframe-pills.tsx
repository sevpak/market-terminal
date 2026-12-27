import { useCallback, useEffect, useId, useLayoutEffect, useMemo, useRef, useState, type CSSProperties } from 'react';
import { createPortal } from 'react-dom';
import { useLocation } from 'react-router-dom';
import { motion } from 'motion/react';
import { ChevronDown } from 'lucide-react';
import { TIMEFRAMES, type TimeframeKey } from '@/lib/timeframe';
import { getActiveMode } from '@/lib/modes';

/** The inline/overflow split is fixed and content-based, NOT width-measured
 * (no ResizeObserver, deliberately): the seven original windows are inline
 * pills, the seven opt-in ones live behind the overflow trigger. Both
 * buckets come out in TIMEFRAMES order regardless of what order the
 * account's stored array happens to be in. An account on the default seven
 * produces an empty overflow bucket, so nothing extra renders at all and
 * the row is identical to what shipped before this feature. */
export function splitTimeframeBuckets(enabled: TimeframeKey[]): { inline: TimeframeKey[]; overflow: TimeframeKey[] } {
  const on = new Set<TimeframeKey>(enabled);
  return {
    inline: TIMEFRAMES.filter((t) => t.defaultEnabled && on.has(t.key)).map((t) => t.key),
    overflow: TIMEFRAMES.filter((t) => !t.defaultEnabled && on.has(t.key)).map((t) => t.key),
  };
}

interface TimeframePillsProps {
  /** Which keys this account has turned on. Rendered in TIMEFRAMES order,
   * never in this array's order. */
  enabled: TimeframeKey[];
  selected: TimeframeKey;
  onSelect: (key: TimeframeKey) => void;
  isMobile?: boolean;
}

const EDGE_MARGIN = 8; // px kept clear of both viewport edges, matching date-range-filter's Popper padding
const TRIGGER_GAP = 8; // px between the trigger and the panel

/** The one timeframe pill row for the whole app -- previously hand-rolled
 * twice (price-glow-chart.tsx and market-heatmap.tsx), which is how the
 * mobile-shrink fix landed on one and not the other. */
export function TimeframePills({ enabled, selected, onSelect, isMobile = false }: TimeframePillsProps) {
  const pillLayoutId = useId();
  // The portalled overflow panel below lands on document.body, outside
  // layout.tsx's --mode-accent wrapper, so it must set its own --mode-accent
  // from the active route -- same accentVar pattern login-modal.tsx uses for
  // its own document.body portal.
  const accentVar = getActiveMode(useLocation().pathname).accentVar;
  const [open, setOpen] = useState(false);
  const [pos, setPos] = useState<{ left: number; top: number } | null>(null);
  const triggerRef = useRef<HTMLButtonElement | null>(null);
  const panelRef = useRef<HTMLDivElement | null>(null);

  const { inline, overflow } = useMemo(() => splitTimeframeBuckets(enabled), [enabled]);
  const overflowSelected = overflow.includes(selected);

  // Hand-rolled equivalent of MUI Popper's `preventOverflow` + `flip`
  // (date-range-filter.tsx) -- MUI stays scoped to Feed's date picker per
  // docs/frontend-design-notes.md, so this does the same two things by hand: clamp inside both
  // viewport edges, and flip above the trigger when there's no room below.
  const reposition = useCallback(() => {
    const trigger = triggerRef.current;
    const panel = panelRef.current;
    if (!trigger || !panel) return;
    const t = trigger.getBoundingClientRect();
    const p = panel.getBoundingClientRect();
    const centered = t.left + t.width / 2 - p.width / 2;
    const left = Math.max(EDGE_MARGIN, Math.min(centered, window.innerWidth - p.width - EDGE_MARGIN));
    const below = t.bottom + TRIGGER_GAP;
    const fitsBelow = below + p.height + EDGE_MARGIN <= window.innerHeight;
    const top = fitsBelow ? below : Math.max(EDGE_MARGIN, t.top - p.height - TRIGGER_GAP);
    setPos({ left, top });
  }, []);

  useLayoutEffect(() => {
    if (!open) {
      setPos(null);
      return;
    }
    reposition();
  }, [open, reposition]);

  useEffect(() => {
    if (!open) return;
    const handleReflow = () => reposition();
    const handlePointerDown = (event: PointerEvent) => {
      const target = event.target as Node;
      if (panelRef.current?.contains(target) || triggerRef.current?.contains(target)) return;
      setOpen(false);
    };
    const handleKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape') setOpen(false);
    };
    window.addEventListener('resize', handleReflow);
    // Capture phase so scrolling the pill row itself (it's overflow-x-auto)
    // moves the panel too, not just page-level scrolling.
    window.addEventListener('scroll', handleReflow, true);
    document.addEventListener('pointerdown', handlePointerDown);
    document.addEventListener('keydown', handleKeyDown);
    return () => {
      window.removeEventListener('resize', handleReflow);
      window.removeEventListener('scroll', handleReflow, true);
      document.removeEventListener('pointerdown', handlePointerDown);
      document.removeEventListener('keydown', handleKeyDown);
    };
  }, [open, reposition]);

  // `.tab`'s desktop 16px side padding made 7 pills plus the two toggle
  // buttons wider than a ~390px phone regardless of the row's own
  // overflow-x-auto, so mobile tightens padding/size (issue: the row
  // rendering visually identical to the pre-scroll broken state at rest).
  const tabClass = `tab relative shrink-0 ${isMobile ? 'px-2 text-[10px]' : ''}`;
  // aria-selected only drives the `.tab[aria-selected]` CSS (it means
  // nothing on a plain button); aria-pressed/aria-checked carry the state
  // to assistive tech.
  // `.tab[aria-selected='true']` also matches the real <button>, so the
  // selected button's own background/glow is inline-overridden to
  // transparent -- otherwise the CSS transition and the layout spring
  // double-animate the same fill instead of one clean slide.
  const selectedStyle = { background: 'transparent', boxShadow: 'none' } as const;
  const slidingPill = (
    <motion.span
      className="absolute inset-0 -z-10 rounded-[7px] bg-foreground/[0.08]"
      layoutId={pillLayoutId}
      transition={{ type: 'spring', stiffness: 500, damping: 38 }}
    />
  );

  return (
    <div className="tabs min-w-0 max-w-full overflow-x-auto">
      {inline.map((key) => (
        <button
          aria-pressed={selected === key}
          aria-selected={selected === key}
          className={tabClass}
          key={key}
          onClick={() => onSelect(key)}
          style={selected === key ? selectedStyle : undefined}
          type="button"
        >
          {selected === key && slidingPill}
          {key}
        </button>
      ))}
      {overflow.length > 0 && (
        <button
          aria-expanded={open}
          aria-haspopup="menu"
          aria-selected={overflowSelected}
          className={`${tabClass} inline-flex items-center gap-0.5`}
          onClick={() => setOpen((v) => !v)}
          ref={triggerRef}
          style={overflowSelected ? selectedStyle : undefined}
          type="button"
        >
          {overflowSelected && slidingPill}
          {/* Shows the live selection rather than "+N" when an overflow
              window is active, so the current window is never hidden. */}
          {overflowSelected ? selected : `+${overflow.length}`}
          <ChevronDown className="h-3 w-3" />
        </button>
      )}
      {open &&
        createPortal(
          // Portalled to document.body rather than absolutely positioned
          // inside the row: both callers' rows are overflow-x-auto, which
          // clips any absolutely-positioned descendant escaping the box --
          // the same containing-block/clipping class of bug docs/frontend-design-notes.md
          // documents for .glass-popover / LoginModal.
          <div
            className="glass glass-popover fixed z-50 flex flex-col gap-1 rounded-2xl p-1.5"
            ref={panelRef}
            role="menu"
            style={{
              left: pos?.left ?? 0,
              top: pos?.top ?? 0,
              visibility: pos ? 'visible' : 'hidden',
              '--mode-accent': `var(${accentVar})`,
            } as CSSProperties}
          >
            {overflow.map((key) => (
              <button
                aria-checked={selected === key}
                aria-selected={selected === key}
                className="tab"
                key={key}
                onClick={() => {
                  onSelect(key);
                  setOpen(false);
                }}
                role="menuitemradio"
                type="button"
              >
                {key}
              </button>
            ))}
          </div>,
          document.body,
        )}
    </div>
  );
}
