/** "Wealth concentration" gauge -- Gini and top-10% holder share as two
 * concentric progress rings, mockup-exact structure (`.ring-svg`/
 * `.ring-track`/`.ring-val`): Gini on the outer ring, top-10% share on the
 * inner ring, each with its own color and matching glow. Plain SVG rather
 * than the vendored `RingChart`/`Ring` primitives (see `charts/ring.tsx`) --
 * those draw arcs from a top start-angle with glow only on hover, while the
 * mockup wants full-circle `stroke-dasharray` progress with a persistent
 * glow, so a small standalone SVG matches it directly without fighting the
 * primitive's own model.
 *
 * The outer (Gini) ring uses the mockup's `hsl(var(--haze))` -- in the
 * mockup's own token set `--haze` IS the momentum red (`4 65% 57%`), not
 * this app's unrelated `--haze-400` muted-slate token (a name collision
 * the spec explicitly warns about). Gini reads as a "how bad is this"
 * metric, so it's colored with the real momentum-red literal
 * (`HEATMAP_LINE_BELOW`, since red has no CSS custom property -- Framer
 * elsewhere in this app can't animate a `var()` color, so red is kept as a
 * literal everywhere, including here for consistency). */

import { HEATMAP_LINE_BELOW } from '@/lib/theme';

// Same literal as HEATMAP_LINE_BELOW ("hsl(4 65% 57%)") with the glow's own
// alpha -- theme.ts only exports the opaque string, so the alpha variant is
// spelled out here rather than string-munging the export.
const GINI_RING_GLOW = 'hsl(4 65% 57% / .7)';

const SIZE = 200;
const CENTER = SIZE / 2;
const STROKE = 13;
const OUTER_R = 82;
const INNER_R = 60;
const OUTER_CIRCUMFERENCE = 2 * Math.PI * OUTER_R;
const INNER_CIRCUMFERENCE = 2 * Math.PI * INNER_R;

export function ConcentrationRings({ gini, top10Pct }: { gini: number | null; top10Pct: number | null }) {
  const giniPct = Math.max(0, Math.min(1, gini ?? 0));
  const top10Frac = Math.max(0, Math.min(100, top10Pct ?? 0)) / 100;

  const giniArc = giniPct * OUTER_CIRCUMFERENCE;
  const top10Arc = top10Frac * INNER_CIRCUMFERENCE;

  const giniLabel = gini !== null ? gini.toFixed(3) : 'N/A';
  const top10Label = top10Pct !== null ? `${top10Pct.toFixed(1)}%` : 'N/A';

  return (
    <svg
      aria-label={`Gini coefficient ${giniLabel} and top ten percent share ${top10Label}.`}
      className="mx-auto block w-full max-w-[180px]"
      role="img"
      viewBox={`0 0 ${SIZE} ${SIZE}`}
    >
      <circle className="fill-none stroke-border" cx={CENTER} cy={CENTER} r={OUTER_R} strokeWidth={STROKE} />
      <circle className="fill-none stroke-border" cx={CENTER} cy={CENTER} r={INNER_R} strokeWidth={STROKE} />
      <circle
        cx={CENTER}
        cy={CENTER}
        fill="none"
        r={OUTER_R}
        stroke={HEATMAP_LINE_BELOW}
        strokeDasharray={`${giniArc} ${OUTER_CIRCUMFERENCE}`}
        strokeWidth={STROKE}
        style={{ filter: `drop-shadow(0 0 8px ${GINI_RING_GLOW})` }}
        transform={`rotate(-90 ${CENTER} ${CENTER})`}
      />
      <circle
        cx={CENTER}
        cy={CENTER}
        fill="none"
        r={INNER_R}
        stroke="hsl(var(--mode-accent))"
        strokeDasharray={`${top10Arc} ${INNER_CIRCUMFERENCE}`}
        strokeWidth={STROKE}
        style={{ filter: 'drop-shadow(0 0 8px hsl(var(--mode-accent) / .7))' }}
        transform={`rotate(-90 ${CENTER} ${CENTER})`}
      />
      <text fill="hsl(var(--foreground))" fontFamily="var(--font-mono)" fontSize={27} fontWeight={600} textAnchor="middle" x={CENTER} y={CENTER - 3}>
        {giniLabel}
      </text>
      <text fill="hsl(var(--dust-500))" fontFamily="var(--font-mono)" fontSize={9} letterSpacing={2.4} textAnchor="middle" x={CENTER} y={CENTER + 16}>
        GINI
      </text>
    </svg>
  );
}
