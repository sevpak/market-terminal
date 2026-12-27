import { useState } from 'react';
import { heatmapGlow } from '@/lib/theme';

/** Forward market-impact estimate for one ticker: enter a share quantity,
 * get the expected price move from the fitted impact law
 * `move ≈ quantity / outstanding_shares` (the 2026-09-08 pattern report,
 * section 2 -- linear, no persona premium). Directionless magnitude. */
export function MarketImpactCalc({ shares }: { shares: number | null }) {
  const [raw, setRaw] = useState('');

  if (!shares || shares <= 0) {
    return <div className="py-4 text-center text-[13px] text-muted-foreground">outstanding-share count unknown for this ticker</div>;
  }

  const qty = Number(raw.replace(/[, _]/g, ''));
  const valid = Number.isFinite(qty) && qty > 0;
  const participation = valid ? qty / shares : null;
  const movePct = participation === null ? null : participation * 100;
  const band = movePct === null ? null : movePct < 0.02 ? 'free' : movePct > 0.3 ? 'whale' : 'normal';

  return (
    <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 sm:gap-8">
      <label className="block">
        <span className="font-mono text-[10.5px] uppercase tracking-wider text-muted-foreground">Order size (shares)</span>
        <input
          className="mt-1 w-full rounded-lg border border-white/10 bg-white/5 px-3 py-2 font-mono text-[15px] text-foreground outline-none focus:border-ember-500/50"
          inputMode="numeric"
          onChange={(e) => setRaw(e.target.value)}
          placeholder="e.g. 500000"
          value={raw}
        />
        <p className="mt-2 text-[11px] italic text-muted-foreground">
          move ≈ quantity ÷ outstanding shares, from the fitted impact law (linear, no persona premium). A magnitude, not a direction.
        </p>
      </label>

      {valid && movePct !== null ? (
        <div className="font-mono text-[13px]">
          <div>
            <span className="text-muted-foreground">participation </span>
            <span className="text-foreground">{movePct.toFixed(movePct < 0.001 ? 5 : 2)}% of float</span>
          </div>
          <div>
            <span className="text-muted-foreground">estimated move </span>
            <span style={{ color: heatmapGlow(movePct).color }}>≈ ±{movePct.toFixed(movePct < 0.01 ? 4 : 2)}%</span>
          </div>
          <p className="mt-1.5 text-[11.5px] not-italic text-muted-foreground">
            {band === 'free' && 'below ~0.02% of float: essentially free, no measurable price impact.'}
            {band === 'normal' && 'the impact law holds here: the move is roughly your share of the float.'}
            {band === 'whale' && 'above ~0.3%, player / short territory. No AI persona moves price this much in a single trade.'}
          </p>
        </div>
      ) : (
        <div className="self-center font-mono text-[12px] text-muted-foreground">enter a share quantity</div>
      )}
    </div>
  );
}
