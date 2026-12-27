import { AnimatedValue } from '@/components/animated-value';

export interface LedgerStat {
  key: string;
  label: string;
  value: number | null;
  decimals?: number;
  suffix?: string;
  accent?: boolean;
}

/** A ruled ledger of stats (the refined pass: hairline-topped cells on
 * the page ground, not individual glass tiles). Values roll via `AnimatedValue`
 * when they change between polls -- that digit motion is the "something
 * changed here" signal now, replacing the old flat CSS flash.
 *
 * `dense`: for panels paired side-by-side at half page width (see
 * OwnerActivity) -- the default `lg:grid-cols-6` assumes a near-full-width
 * container and overflows/squishes tiles at half width. */
export function StatLedger({ stats, dense }: { stats: LedgerStat[]; dense?: boolean }) {
  return (
    <div className={dense ? 'grid grid-cols-2 gap-x-6 sm:grid-cols-4' : 'grid grid-cols-2 gap-x-6 sm:grid-cols-3 lg:grid-cols-6'}>
      {stats.map((s) => (
        <div key={s.key} className="border-t pb-5 pt-4" style={{ borderColor: 'hsl(220 30% 72% / .14)' }}>
          <div className="font-mono text-[10px] font-medium uppercase tracking-[0.16em] text-dust-500">{s.label}</div>
          <div className={`mt-2.5 font-mono text-[1.42rem] font-normal tabular-nums tracking-[-0.02em] ${s.accent ? 'text-primary' : 'text-foreground'}`}>
            <AnimatedValue decimals={s.decimals ?? 2} value={s.value} />
            {s.value !== null && s.suffix}
          </div>
        </div>
      ))}
    </div>
  );
}
