interface HeroStat {
  label: string;
  value: string;
}

/** A small "7D HIGH 18.94 | 7D LOW 16.72 | 7D VOL 4.1M"-style row beneath
 * InstrumentHero's delta pill, matching a user-provided mockup. Shared
 * across Dashboard/Token Detail/Player Detail/Stock Detail/Gem Detail/Stock
 * Overview/Gem Overview rather than duplicated markup in each route.
 * Callers own their own stat computation and label text; this component
 * only renders whatever it's given, including zero stats (renders nothing)
 * rather than deciding what counts as available.
 *
 * VOL follows the selected timeframe (relabeled `${window} VOL`, via
 * lib/timeframe.ts's windowedVolume) only where a per-poll volume history
 * actually exists to reconstruct it from: Stock Detail and Gem Detail.
 * Elsewhere it's a fixed "24H VOL" aggregate -- Token Detail's per-ticker
 * volume isn't reliably available (see that file for why), and
 * Dashboard/Stock Overview/Gem Overview only have a single latest
 * aggregate-volume figure, not a history to window over.
 *
 * The redesign's layout: bordered columns (a hairline left border per column past
 * the first), no `|` glyph separators. Below `sm` the padding is `px-3`
 * (tightened from the mockup's 22px so three stats share one row on a
 * phone); `sm:px-10` is its 40px desktop value. The refined pass: the centered row also sits between two hairline rules, and
 * figures are set at regular weight. */
export function HeroStatsRow({ stats, align = 'center' }: { stats: HeroStat[]; align?: 'center' | 'right' }) {
  if (!stats.length) return null;
  return (
    <div
      className={`flex flex-wrap gap-0 ${align === 'right' ? 'justify-end' : 'mx-auto mt-6 w-fit max-w-full justify-center border-y py-4 sm:mt-10'}`}
      style={align === 'right' ? undefined : { borderColor: 'hsl(220 30% 72% / .09)' }}
    >
      {stats.map((stat, i) => (
        <div
          className="px-3 py-1 sm:px-10"
          key={stat.label}
          style={i > 0 ? { borderLeft: '1px solid hsl(var(--obsidian-700))' } : undefined}
        >
          <div className="font-mono text-[10px] font-medium uppercase tracking-[0.16em] text-dust-500">
            {stat.label}
          </div>
          <div className="mt-2 font-mono text-[1.05rem] font-normal tabular-nums sm:text-[1.2rem]">{stat.value}</div>
        </div>
      ))}
    </div>
  );
}
