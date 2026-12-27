import { useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { api } from '@/lib/api';
import { useDocumentTitle } from '@/lib/use-document-title';
import { fmt } from '@/lib/format';
import { heatmapGlow } from '@/lib/theme';
import type { RealizedPnlSummary } from '@/types/api';
import { useSortableRows } from '@/lib/use-sortable-rows';
import { EntityLink } from '@/components/panels/entity-link';
import { PageIntro } from '@/components/panels/page-intro';
import { Panel } from '@/components/panels/panel';
import { ProLock } from '@/components/panels/pro-lock';
import { SortableTh } from '@/components/panels/sortable-th';
import { Reveal } from '@/components/reveal';

const dateFmt = new Intl.DateTimeFormat('en-US', { month: 'short', day: 'numeric', year: 'numeric' });

/** Signed ELIX with +/- and classic momentum color (heatmapGlow only reads the sign here). */
function signedElix(n: number) {
  return { text: `${n > 0 ? '+' : ''}${fmt(n)}`, color: heatmapGlow(n).color };
}

type SortCol = 'trader' | 'realized_pnl_elix' | 'win_rate_pct' | 'trades' | 'tokens_traded' | 'sell_volume_elix' | 'best' | 'basis_coverage_pct';

// Columns after Trader/Realized P&L are secondary: hidden below `sm` so the
// table fits a 390px viewport, same data one tap away on player detail.
// "Best / Worst" sorts by the best token's realized P&L.
const COLUMNS: { label: string; col: SortCol; wide?: boolean }[] = [
  { label: 'Trader', col: 'trader' },
  { label: 'Realized P&L', col: 'realized_pnl_elix' },
  { label: 'Win Rate', col: 'win_rate_pct', wide: true },
  { label: 'Trades', col: 'trades', wide: true },
  { label: 'Tokens', col: 'tokens_traded', wide: true },
  { label: 'Sell Vol', col: 'sell_volume_elix', wide: true },
  { label: 'Best / Worst', col: 'best', wide: true },
  { label: 'Coverage', col: 'basis_coverage_pct' },
];

function sortValue(t: RealizedPnlSummary, col: SortCol): string | number | null {
  if (col === 'best') return t.best_token?.realized_pnl_elix ?? null;
  if (col === 'trader') return t.trader.toLowerCase();
  return t[col];
}

function TraderRow({ t }: { t: RealizedPnlSummary }) {
  const pnl = signedElix(t.realized_pnl_elix);
  return (
    <tr>
      <td>
        <EntityLink to={`/obsidian/player/${encodeURIComponent(t.trader)}`}>{t.trader}</EntityLink>
      </td>
      <td className="font-semibold" style={{ color: pnl.color }}>{pnl.text}</td>
      <td className="hidden sm:table-cell">{t.win_rate_pct === null ? 'N/A' : `${t.win_rate_pct.toFixed(0)}%`}</td>
      <td className="hidden sm:table-cell">{fmt(t.trades, 0)}</td>
      <td className="hidden sm:table-cell">{fmt(t.tokens_traded, 0)}</td>
      <td className="hidden sm:table-cell">{fmt(t.sell_volume_elix)}</td>
      <td className="hidden text-[12px] text-muted-foreground sm:table-cell">
        {t.best_token?.ticker ?? '—'} / {t.worst_token?.ticker ?? '—'}
      </td>
      <td className="text-muted-foreground">
        {t.basis_coverage_pct === null ? 'N/A' : `${t.basis_coverage_pct.toFixed(0)}%`}
      </td>
    </tr>
  );
}

function TradersTable({ rows }: { rows: RealizedPnlSummary[] }) {
  // Starts in the server's ranking; a header click re-sorts (highest first).
  const { sorted, sort, toggleSort } = useSortableRows<RealizedPnlSummary, SortCol>(rows, null, { getValue: sortValue, firstDir: 'desc' });
  return (
    <div className="overflow-x-auto">
      <table className="panel-table w-full border-collapse">
        <thead>
          <tr>
            {COLUMNS.map((c) => (
              <SortableTh
                className={c.wide ? 'hidden sm:table-cell' : ''}
                col={c.col}
                key={c.col}
                label={c.label}
                sort={sort}
                toggleSort={toggleSort}
              />
            ))}
          </tr>
        </thead>
        <tbody>
          {sorted.map((t) => <TraderRow key={t.trader} t={t} />)}
        </tbody>
      </table>
    </div>
  );
}

/** Realized-P&L leaderboard for Obsidian players (#472): average-cost replay
 * over dex_feed, anonymous trades excluded, renames merged server-side
 * (obsidian_traders.py). Teaser + Pro: a non-Pro viewer's payload carries
 * only the top rows of each ranking (app.py's _pro_teaser). */
export function ObsidianTraders() {
  useDocumentTitle('Obsidian · Traders');
  const [view, setView] = useState<'gainers' | 'losers'>('gainers');
  const { data, isLoading, isError } = useQuery({
    queryKey: ['obsidian-traders'],
    queryFn: api.obsidianTraders,
    refetchInterval: 300_000,
  });
  const list = data?.[view];
  const since = data?.since ? dateFmt.format(new Date(data.since)) : null;

  return (
    <div>
      <PageIntro eyebrow="Obsidian" title="Traders" />
      <Reveal>
        <Panel
          description="Realized profit or loss in ELIX from buying and selling Obsidian coins on the DEX. Each sell is priced against that player's average buy cost for the coin (average-cost method). Unsold holdings don't count (no unrealized gains), and neither do ELIX↔cash swaps, transfers, or token launches."
          fullWidth
          seal={since ? `since ${since} · realized ELIX` : 'realized ELIX · average cost'}
          title="Realized P&L Leaderboard"
        >
          {since && (
            <p className="mb-4 font-mono text-[12px] text-foreground">
              Counting every non-anonymous DEX coin trade recorded since{' '}
              <span className="font-semibold text-[hsl(var(--mode-accent))]">{since}</span>, the earliest trade in this data. Anything before that isn&apos;t counted.
            </p>
          )}
          <div className="mb-4 flex gap-1" role="group" aria-label="Leaderboard order">
            {(['gainers', 'losers'] as const).map((v) => (
              <button
                aria-pressed={view === v}
                className={`rounded-[7px] border px-3 py-1 font-mono text-[10.5px] uppercase tracking-wider transition-transform duration-300 ease-instrument hover:-translate-y-0.5 ${
                  view === v ? 'border-white/25 bg-white/10 text-foreground' : 'border-white/10 text-muted-foreground'
                }`}
                key={v}
                onClick={() => setView(v)}
                type="button"
              >
                {v === 'gainers' ? 'Top earners' : 'Biggest losers'}
              </button>
            ))}
          </div>
          {isLoading ? (
            <div className="py-5 text-center italic text-muted-foreground">loading…</div>
          ) : isError || !list ? (
            <div className="py-5 text-center text-muted-foreground">couldn't load traders</div>
          ) : !list.rows.length ? (
            <div className="py-5 text-center text-muted-foreground">no closed positions yet</div>
          ) : (
            <>
              <TradersTable rows={list.rows} />
              {list.locked && (
                <>
                  <p className="mt-3 text-center font-mono text-[10.5px] uppercase tracking-wider text-muted-foreground">
                    showing {list.rows.length} of {list.total} traders
                  </p>
                  <ProLock label="Pro required for the full leaderboard">
                    {Array.from({ length: 6 }).map((_, i) => (
                      <div className="border-b border-white/10 py-3" key={i}>
                        <div className="h-4 w-full rounded bg-white/5" />
                      </div>
                    ))}
                  </ProLock>
                </>
              )}
            </>
          )}
          <p className="mt-3 text-center text-[11px] text-muted-foreground">
            A sell of tokens bought before then has no known cost
            basis and realizes nothing here. Coverage is the share of each trader's sell volume
            with a tracked basis; low coverage means the P&L figure is incomplete. Anonymous
            trades are excluded.
          </p>
        </Panel>
      </Reveal>
    </div>
  );
}
