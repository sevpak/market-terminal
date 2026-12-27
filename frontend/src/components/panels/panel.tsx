import type { ReactNode } from 'react';
import { DetailsTooltip, InfoTooltip } from '@/components/panels/info-tooltip';

interface PanelProps {
  title?: ReactNode;
  /** Plain-language explanation of what this panel's stat(s) mean,
   * shown via a "?" icon next to the title (issue #308). Omit for panels
   * whose content is already self-evident (a raw table, a price chart). */
  description?: string;
  /** On-demand data-quality/provenance details, shown via a "!" icon. */
  details?: ReactNode;
  seal?: ReactNode;
  mark?: ReactNode;
  fullWidth?: boolean;
  /** `rule` (default): an open section on the page ground -- title, a
   * hairline, then content. `glass`: the slab, reserved for the page's one
   * focal surface (its main price/history chart). The refined pass: glass
   * is scarce, so most panels are ruled. */
  surface?: 'rule' | 'glass';
  className?: string;
  id?: string;
  children: ReactNode;
}

export function Panel({ title, description, details, seal, mark, fullWidth, surface = 'rule', className = '', id, children }: PanelProps) {
  const glass = surface === 'glass';
  return (
    <section
      id={id}
      // h-full: a grid row stretches its items (Reveal's wrapper div) to
      // the tallest sibling by default, but without this the panel's own
      // card (background/border) still only wraps its own content height
      // -- leaving a blank gap below a short panel next to a tall one
      // (e.g. Elix Flow beside Current Holdings, see issue #158) instead
      // of the card visibly extending to match. Only takes effect when
      // the parent actually has a definite (stretched) height, so it's a
      // no-op for Panels used outside a grid row.
      // A ruled panel without a title still opens on a hairline, so it never
      // reads as loose content floating under the previous section.
      className={`h-full ${glass ? 'glass rounded-[20px] px-[26px] pb-[26px] pt-6' : title ? '' : 'border-t pt-5'} ${fullWidth ? 'sm:col-span-2' : ''} ${className}`}
      style={!glass && !title ? { borderTopColor: 'hsl(220 30% 72% / .14)' } : undefined}
    >
      {title && (
        <>
          <div className="mb-[14px] flex flex-wrap items-center justify-between gap-4">
            <span className="flex items-center gap-[11px]">
              {mark}
              <h2 className="h-panel text-foreground">{title}</h2>
              {description && <InfoTooltip text={description} />}
              {details && <DetailsTooltip>{details}</DetailsTooltip>}
            </span>
            {seal && <span className="eyebrow">{seal}</span>}
          </div>
          <div aria-hidden className="rule" />
        </>
      )}
      {children}
    </section>
  );
}
