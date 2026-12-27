import { useState, type ReactNode } from 'react';
import { useQuery } from '@tanstack/react-query';
import { api } from '@/lib/api';
import { useDocumentTitle } from '@/lib/use-document-title';
import { fmt, timeAgo } from '@/lib/format';
import { heatmapGlow } from '@/lib/theme';
import type { FlowRow, HealthTier, LaunchRow, ObsidianReport, SmartMoneyRow, WhaleRow } from '@/types/api';
import { EntityLink } from '@/components/panels/entity-link';
import { PageIntro } from '@/components/panels/page-intro';
import { Panel } from '@/components/panels/panel';
import { ProLock } from '@/components/panels/pro-lock';
import { Reveal } from '@/components/reveal';

const TIER_COLOR: Record<HealthTier, string> = {
  high: heatmapGlow(-15).color,
  elevated: 'hsl(var(--parchment-100))',
  low: heatmapGlow(null).color,
};

function signed(n: number) {
  return <span style={{ color: heatmapGlow(n).color }}>{`${n > 0 ? '+' : ''}${fmt(n)}`}</span>;
}

function side(s: 'buy' | 'sell') {
  return <span style={{ color: heatmapGlow(s === 'buy' ? 1 : -1).color }}>{s}</span>;
}

const token = (t: string) => <EntityLink to={`/obsidian/token/${encodeURIComponent(t)}`}>{t}</EntityLink>;
const player = (p: string) => <EntityLink to={`/obsidian/player/${encodeURIComponent(p)}`}>{p}</EntityLink>;

interface Column<T> {
  label: string;
  cell: (row: T) => ReactNode;
  /** secondary: hidden below `sm` so the table fits a phone */
  wide?: boolean;
}

function Segmented<V extends number>({ label, options, value, onChange }: {
  label: string;
  options: { value: V; label: string }[];
  value: V;
  onChange: (v: V) => void;
}) {
  return (
    <div className="mb-4 flex gap-1" role="group" aria-label={label}>
      {options.map((o) => (
        <button
          aria-pressed={value === o.value}
          className={`rounded-[7px] border px-3 py-1 font-mono text-[10.5px] uppercase tracking-wider transition-transform duration-300 ease-instrument hover:-translate-y-0.5 ${
            value === o.value ? 'border-white/25 bg-white/10 text-foreground' : 'border-white/10 text-muted-foreground'
          }`}
          key={o.value}
          onClick={() => onChange(o.value)}
          type="button"
        >
          {o.label}
        </button>
      ))}
    </div>
  );
}

/** One teaser+Pro report table: the server withholds rows past the first few
 * for non-Pro viewers (app.py's _pro_teaser); ProLock is only the visual. */
function ReportTable<T>({ query, columns, noun, empty }: {
  query: { data?: ObsidianReport<T>; isLoading: boolean; isError: boolean };
  columns: Column<T>[];
  noun: string;
  empty: string;
}) {
  const { data, isLoading, isError } = query;
  if (isLoading) return <div className="py-5 text-center italic text-muted-foreground">loading…</div>;
  if (isError || !data) return <div className="py-5 text-center text-muted-foreground">couldn&apos;t load {noun}</div>;
  if (!data.rows.length) return <div className="py-5 text-center text-muted-foreground">{empty}</div>;
  return (
    <>
      <div className="overflow-x-auto">
        <table className="panel-table w-full border-collapse font-mono">
          <thead>
            <tr>
              {columns.map((c) => <th className={c.wide ? 'hidden sm:table-cell' : ''} key={c.label}>{c.label}</th>)}
            </tr>
          </thead>
          <tbody>
            {data.rows.map((row, i) => (
              <tr key={i}>
                {columns.map((c) => <td className={c.wide ? 'hidden sm:table-cell' : ''} key={c.label}>{c.cell(row)}</td>)}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {data.locked && (
        <>
          <p className="mt-3 text-center font-mono text-[10.5px] uppercase tracking-wider text-muted-foreground">
            showing {data.rows.length} of {data.total} {noun}
          </p>
          <ProLock label={`Pro required for all ${noun}`}>
            {Array.from({ length: 5 }).map((_, i) => (
              <div className="border-b border-white/10 py-3" key={i}>
                <div className="h-4 w-full rounded bg-white/5" />
              </div>
            ))}
          </ProLock>
        </>
      )}
    </>
  );
}

const SMART_COLUMNS: Column<SmartMoneyRow>[] = [
  { label: 'Trader', cell: (r) => <>{player(r.trader)} <span className="text-muted-foreground">#{r.rank}</span></> },
  { label: 'Side', cell: (r) => side(r.side) },
  { label: 'Token', cell: (r) => token(r.ticker) },
  { label: 'ELIX', cell: (r) => fmt(r.elix_amount) },
  { label: 'Realized P&L', cell: (r) => signed(r.realized_pnl_elix), wide: true },
  { label: 'When', cell: (r) => <span className="text-muted-foreground">{timeAgo(r.at)}</span> },
];

const FLOW_COLUMNS: Column<FlowRow>[] = [
  { label: 'Token', cell: (r) => token(r.ticker) },
  { label: 'Net ELIX', cell: (r) => signed(r.net_elix) },
  { label: 'Bought', cell: (r) => fmt(r.buys_elix), wide: true },
  { label: 'Sold', cell: (r) => fmt(r.sells_elix), wide: true },
  { label: 'Trades', cell: (r) => fmt(r.trades, 0) },
];

const LAUNCH_COLUMNS: Column<LaunchRow>[] = [
  { label: 'Token', cell: (r) => token(r.ticker) },
  { label: 'Risk', cell: (r) => (
    <>
      <span style={{ color: TIER_COLOR[r.tier] }}>{r.risk_score}</span>
      <span className="ml-2 text-[10.5px] uppercase text-muted-foreground">{r.tier}</span>
    </>
  ) },
  { label: 'Holders', cell: (r) => (r.holders === null ? '—' : fmt(r.holders, 0)) },
  { label: 'Pool ELIX', cell: (r) => (r.pool_elix === null ? '—' : fmt(r.pool_elix)), wide: true },
  { label: 'Liquidity', cell: (r) => (r.locked === null ? '—' : r.locked ? 'locked' : 'unlocked'), wide: true },
  { label: 'Creator', cell: (r) => (r.creator_pct === null ? '—' : `${(r.creator_pct * 100).toFixed(0)}%`), wide: true },
  { label: 'Tax', cell: (r) => (r.swap_tax_bps === null ? '—' : `${(r.swap_tax_bps / 100).toFixed(1)}%`), wide: true },
  { label: 'Created', cell: (r) => <span className="text-muted-foreground">{timeAgo(r.created_at)}</span> },
];

const WHALE_COLUMNS: Column<WhaleRow>[] = [
  { label: 'ELIX', cell: (r) => fmt(r.elix_amount) },
  { label: 'Side', cell: (r) => side(r.side) },
  { label: 'Token', cell: (r) => token(r.ticker) },
  { label: 'Trader', cell: (r) => player(r.trader) },
  { label: 'When', cell: (r) => <span className="text-muted-foreground">{timeAgo(r.at)}</span> },
];

const REFRESH = { refetchInterval: 300_000 };

/** Four Obsidian Pro reports (obsidian_reports.py). Teaser + Pro, like
 * Health/Traders. */
export function ObsidianSignals() {
  useDocumentTitle('Obsidian · Signals');
  const [days, setDays] = useState<1 | 3 | 7>(1);
  const [min, setMin] = useState(1_000_000);
  const smart = useQuery({ queryKey: ['obsidian-smart-money'], queryFn: api.obsidianSmartMoney, ...REFRESH });
  const flow = useQuery({ queryKey: ['obsidian-flow'], queryFn: api.obsidianFlow, ...REFRESH });
  const launches = useQuery({ queryKey: ['obsidian-launches', days], queryFn: () => api.obsidianLaunches(days), ...REFRESH });
  const whales = useQuery({ queryKey: ['obsidian-whales', min], queryFn: () => api.obsidianWhales(min), ...REFRESH });

  return (
    <div>
      <PageIntro eyebrow="Obsidian" title="Signals" />
      <Reveal>
        <Panel
          description="Every DEX coin trade in the last 24 hours by the ten players with the highest realized P&L on the Traders board. Anonymous trades are excluded."
          seal="last 24h · top 10 traders"
          title="What top traders buy"
        >
          <ReportTable columns={SMART_COLUMNS} empty="no trades by top traders in the last 24h" noun="trades" query={smart} />
        </Panel>
      </Reveal>
      <Reveal className="mt-4 sm:mt-6" delay={0.07}>
        <Panel
          description="ELIX spent buying each coin minus ELIX received selling it on the DEX over the last 24 hours, biggest imbalance first. Creator buybacks are left out."
          seal="last 24h · ELIX"
          title="Buy/sell pressure"
        >
          <ReportTable columns={FLOW_COLUMNS} empty="no DEX trades in the last 24h" noun="tokens" query={flow} />
        </Panel>
      </Reveal>
      <Reveal className="mt-4 sm:mt-6" delay={0.14}>
        <Panel
          description="Coins launched in the chosen window, newest first, with the same transparent risk rules as the Health board. Heuristic flags, not predictions."
          seal="risk rules · Health board"
          title="Launch scorecards"
        >
          <Segmented
            label="Launch window"
            onChange={setDays}
            options={[{ value: 1, label: '24h' }, { value: 3, label: '3d' }, { value: 7, label: '7d' }]}
            value={days}
          />
          <ReportTable columns={LAUNCH_COLUMNS} empty="no launches in this window" noun="launches" query={launches} />
        </Panel>
      </Reveal>
      <Reveal className="mt-4 sm:mt-6" delay={0.21}>
        <Panel
          description="Single DEX coin trades at or above the chosen ELIX size in the last 24 hours, largest first. Anonymous trades are excluded."
          seal="last 24h · ELIX"
          title="Whale trades"
        >
          <Segmented
            label="Minimum trade size"
            onChange={setMin}
            options={[{ value: 1_000_000, label: '1M' }, { value: 5_000_000, label: '5M' }, { value: 10_000_000, label: '10M' }]}
            value={min}
          />
          <ReportTable columns={WHALE_COLUMNS} empty="no trades this large in the last 24h" noun="trades" query={whales} />
        </Panel>
      </Reveal>
    </div>
  );
}
