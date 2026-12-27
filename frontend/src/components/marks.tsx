/** The design system's mark family. Every mark is built from the same
 * 45°-cut square: Obsidian = whole facet, Stocks = facet sliced into
 * bars, Gems = facet doubled + mirrored, Admin = facet with a keyed void.
 *
 * Deliberately one module of tiny stateless SVGs rather than a directory
 * of one-file-per-mark -- same "vendored primitive" spirit as
 * `src/charts/`, without pretending four three-line SVGs need packaging.
 *
 * Shared API: every mark takes `{ className }`, renders viewBox 0 0 24 24,
 * sizes via className (default 22px), and paints in `currentColor` so
 * callers control hue with `text-*` or `style={{ color }}`. The one
 * exception is FacetMark's `logo` variant, which hardcodes the Obsidian
 * green so the wordmark stays green in every room. */
import type { ComponentType } from 'react';

const BASE = 'h-[22px] w-[22px]';
// The mockup sets this globally via `.mark path, .mark rect, ...` so
// strokes stay hairline-consistent at every rendered size.
const NS = { vectorEffect: 'non-scaling-stroke' } as const;

interface MarkProps {
  className?: string;
}

function Svg({ children, className }: MarkProps & { children: React.ReactNode }) {
  return (
    <svg aria-hidden className={className ?? BASE} fill="none" viewBox="0 0 24 24">
      {children}
    </svg>
  );
}

/** Obsidian: the whole facet. `variant="logo"` adds the shadowed lower
 * plane and pins the color to Obsidian green (the wordmark keeps its
 * identity across every room). */
export function FacetMark({ className, variant }: MarkProps & { variant?: 'logo' }) {
  const c = variant === 'logo' ? 'hsl(142 84% 55%)' : 'currentColor';
  return (
    <Svg className={className}>
      <path d="M12 2 22 12 12 22 2 12Z" fill={c} fillOpacity={0.22} stroke={c} strokeWidth={1.6} style={NS} />
      <path d="M12 2 22 12 12 12Z" fill={c} />
      {variant === 'logo' && <path d="M12 12 12 22.5 1.5 12Z" fill={c} fillOpacity={0.3} />}
    </Svg>
  );
}

/** Stocks: the facet sliced into bars, with the mockup's zigzag over it. */
export function BarsMark({ className }: MarkProps) {
  return (
    <Svg className={className}>
      <path d="M4 15h3v7H4zM10.5 8h3v14h-3zM17 12h3v10h-3z" fill="currentColor" fillOpacity={0.35} />
      <path
        d="M3 9 9 3l5 5 7-7"
        stroke="currentColor"
        strokeLinecap="square"
        strokeWidth={1.7}
        style={NS}
      />
    </Svg>
  );
}

/** Gems: the facet doubled and mirrored, with cut lines. */
export function GemMark({ className }: MarkProps) {
  return (
    <Svg className={className}>
      <path
        d="M6 3h12l4 6-10 12L2 9Z"
        fill="currentColor"
        fillOpacity={0.2}
        stroke="currentColor"
        strokeLinejoin="round"
        strokeWidth={1.5}
        style={NS}
      />
      <path
        d="M2 9h20M6 3l2 6-2 0M18 3l-2 6 2 0M12 21 8 9M12 21l4-12"
        opacity={0.8}
        stroke="currentColor"
        strokeWidth={1.1}
        style={NS}
      />
    </Svg>
  );
}

/** Admin: the facet with a keyed void. */
export function KeyedFacetMark({ className }: MarkProps) {
  return (
    <Svg className={className}>
      <path d="M12 2 22 12 12 22 2 12Z" fill="currentColor" fillOpacity={0.18} stroke="currentColor" strokeWidth={1.6} style={NS} />
      <circle cx={12} cy={10} r={2.6} stroke="currentColor" strokeWidth={1.6} style={NS} />
      <path d="M12 12.6V18M10 15.4h4" stroke="currentColor" strokeWidth={1.6} style={NS} />
    </Svg>
  );
}

/** Panel mark for "Top tokens": facet within a facet. */
export function NestedFacetMark({ className }: MarkProps) {
  return (
    <Svg className={className}>
      <path d="M12 2 22 12 12 22 2 12Z" fill="currentColor" fillOpacity={0.15} stroke="currentColor" strokeWidth={1.5} style={NS} />
      <path d="M12 7.5 16.5 12 12 16.5 7.5 12Z" fill="currentColor" />
    </Svg>
  );
}

/** Panel mark for "Wealth concentration": a ring with a filled arc. */
export function RingMark({ className }: MarkProps) {
  return (
    <Svg className={className}>
      <circle cx={12} cy={12} opacity={0.5} r={9.5} stroke="currentColor" strokeWidth={1.4} style={NS} />
      <path d="M12 2.5A9.5 9.5 0 0 1 20.9 15" stroke="currentColor" strokeWidth={2.4} style={NS} />
      <circle cx={12} cy={12} fill="currentColor" r={3.2} />
    </Svg>
  );
}

function BrilliantCut({ className }: MarkProps) {
  return (
    <Svg className={className}>
      <path d="M6 3h12l4 6-10 12L2 9Z" fill="currentColor" fillOpacity={0.2} stroke="currentColor" strokeWidth={1.4} style={NS} />
      <path d="M2 9h20M12 21 8 9M12 21l4-12" stroke="currentColor" strokeWidth={1} style={NS} />
    </Svg>
  );
}

function EmeraldCut({ className }: MarkProps) {
  return (
    <Svg className={className}>
      <path d="M4 6h16v12H4Z" fill="currentColor" fillOpacity={0.2} stroke="currentColor" strokeWidth={1.4} style={NS} />
      <path d="M7 9h10v6H7ZM4 6l3 3M20 6l-3 3M4 18l3-3M20 18l-3-3" stroke="currentColor" strokeWidth={1} style={NS} />
    </Svg>
  );
}

function RoseCut({ className }: MarkProps) {
  return (
    <Svg className={className}>
      <path d="M12 2 21 12 12 22 3 12Z" fill="currentColor" fillOpacity={0.2} stroke="currentColor" strokeWidth={1.4} style={NS} />
      <path d="M3 12h18M12 2v20" stroke="currentColor" strokeWidth={1} style={NS} />
    </Svg>
  );
}

function RawCut({ className }: MarkProps) {
  return (
    <Svg className={className}>
      <path
        d="M12 3 20 8v8l-8 5-8-5V8Z"
        fill="currentColor"
        fillOpacity={0.2}
        stroke="currentColor"
        strokeLinejoin="round"
        strokeWidth={1.4}
        style={NS}
      />
      <path d="M12 3v18M4 8l16 8M20 8 4 16" stroke="currentColor" strokeWidth={1} style={NS} />
    </Svg>
  );
}

/** Cut-grade marks, keyed by grade. Rendered at 34px on the gem cut cards. */
export const GEM_CUT_MARKS: Record<'brilliant' | 'emerald' | 'rose' | 'raw', ComponentType<MarkProps>> = {
  brilliant: BrilliantCut,
  emerald: EmeraldCut,
  rose: RoseCut,
  raw: RawCut,
};
