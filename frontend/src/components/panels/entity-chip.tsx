/** The two-letter hue-tinted chip in entity tables (the mockup's `.chip`).
 * Not an SVG mark -- a CSS box with text, so it lives here rather than in
 * marks.tsx. `hue` is the raw HSL hue: 142 up, 4 down, 32 stocks. */
export function EntityChip({ className = '', hue, ticker }: { className?: string; hue: number; ticker: string }) {
  return (
    <span
      aria-hidden
      className={`inline-flex h-[26px] w-[26px] items-center justify-center rounded-[8px] font-display text-[11px] font-black tracking-[-0.04em] ${className}`}
      style={{
        background: `hsl(${hue} 70% 55% / .14)`,
        boxShadow: `inset 0 0 0 1px hsl(${hue} 70% 55% / .3)`,
        color: `hsl(${hue} 70% 66%)`,
      }}
    >
      {ticker.slice(0, 2).toUpperCase()}
    </span>
  );
}
