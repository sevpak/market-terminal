/** The live indicator: a breathing accent dot beside the word "live".
 * Replaces the `ShimmeringText text="· live"` treatment app-wide -- the
 * mockup has exactly one looping animation on the page and this is it.
 * `ShimmeringText` is kept for the dashboard greeting (a one-shot mount
 * sweep, which the static mockup cannot express and does not contradict). */
export function LiveDot({ className = '' }: { className?: string }) {
  return (
    <span
      className={`live-dot ml-2 inline-flex items-center gap-1.5 font-mono text-[10.5px] uppercase tracking-[0.1em] ${className}`}
      style={{ color: 'hsl(var(--mode-accent))' }}
    >
      <i aria-hidden />
      live
    </span>
  );
}
