import { useQuery } from '@tanstack/react-query';
import { api } from '@/lib/api';
import { useDocumentTitle } from '@/lib/use-document-title';
import { heatmapGlow } from '@/lib/theme';
import { fmt, timeAgo } from '@/lib/format';
import { useSortableRows } from '@/lib/use-sortable-rows';
import { StarredSparkline } from '@/components/charts/starred-sparkline';
import { Panel } from '@/components/panels/panel';
import { PageIntro } from '@/components/panels/page-intro';
import { EntityLink } from '@/components/panels/entity-link';
import { ProLock } from '@/components/panels/pro-lock';
import { SortableTh } from '@/components/panels/sortable-th';
import { Reveal } from '@/components/reveal';
import type { HealthStage, HealthTier, HealthToken, ObsidianProtocolResponse } from '@/types/api';

const STAGES: HealthStage[] = ['launching', 'active', 'fading', 'dead', 'rugged'];
const TIERS: HealthTier[] = ['high', 'elevated', 'low'];

// high = the literal momentum red; elevated = plain bright foreground (green
// would read as "good" in this app's momentum palette); low = neutral grey.
const TIER_COLOR: Record<HealthTier, string> = {
  high: heatmapGlow(-15).color,
  elevated: 'hsl(var(--parchment-100))',
  low: heatmapGlow(null).color,
};

function pct(v: number | null) {
  if (v === null) return <span className="text-muted-foreground">—</span>;
  return <span style={{ color: heatmapGlow(v).color }}>{`${v > 0 ? '+' : ''}${v.toFixed(1)}%`}</span>;
}

/** Fee fraction as a plain percent (0.08 -> 8%); deliberately not momentum-coloured. */
const feePct = (v: number | null) => (v == null ? '—' : `${fmt(v * 100, 0)}%`);

function days(v: number | null) {
  if (v === null) return 'never';
  if (v < 1) return `${Math.round(v * 24)}h ago`;
  return `${Math.round(v)}d ago`;
}

function Count({ label, value, color }: { label: string; value: number; color?: string }) {
  return (
    <div className="min-w-[88px] flex-1 px-3 py-2">
      <div className="font-mono text-[10px] uppercase tracking-wider text-muted-foreground">{label}</div>
      <div className="font-mono text-xl text-foreground" style={color ? { color } : undefined}>
        {value}
      </div>
    </div>
  );
}

function BoardRow({ t }: { t: HealthToken }) {
  return (
    <tr>
      <td>
        <EntityLink to={`/obsidian/token/${encodeURIComponent(t.ticker)}`}>{t.ticker}</EntityLink>
      </td>
      <td>
        <span style={{ color: TIER_COLOR[t.tier] }}>{t.risk_score}</span>
        <span className="ml-2 text-[10.5px] uppercase text-muted-foreground">{t.tier}</span>
      </td>
      <td className="uppercase text-[11px]">{t.stage}</td>
      <td>{pct(t.pool_change_24h)}</td>
      <td>{pct(t.pool_change_7d)}</td>
      <td>{days(t.days_since_trade)}</td>
      <td className="hidden !text-left !whitespace-normal min-w-[260px] sm:table-cell">
        <Factors t={t} />
      </td>
    </tr>
  );
}

/** Mobile: factors get their own full-width line under the row instead of a
 * narrow off-screen column whose wrapped chips made every row very tall. */
function BoardRows({ t }: { t: HealthToken }) {
  return (
    <>
      <BoardRow t={t} />
      <tr className="sm:hidden">
        <td className="!text-left !whitespace-normal" colSpan={6}>
          <Factors t={t} />
        </td>
      </tr>
    </>
  );
}

function Factors({ t }: { t: HealthToken }) {
  return (
    <>
      <div className="flex flex-wrap gap-1.5">
        {t.factors.map((f) => (
          <span
            key={f.id}
            className="rounded-[5px] border border-white/10 px-2 py-0.5 font-sans text-[11px] text-foreground"
            title={f.id}
          >
            {f.label} <span className="font-mono text-muted-foreground">{f.weight > 0 ? `+${f.weight}` : f.weight}</span>
          </span>
        ))}
        {t.factors.length === 0 && <span className="text-[11px] text-muted-foreground">no rules fired</span>}
      </div>
      {t.missing_inputs.length > 0 && (
        <div className="mt-1 font-sans text-[10.5px] text-muted-foreground">missing: {t.missing_inputs.join(', ')}</div>
      )}
    </>
  );
}

function Figure({ label, value, sub }: { label: string; value: string; sub?: string }) {
  return (
    <div className="min-w-[140px] flex-1 px-3 py-2">
      <div className="font-mono text-[10px] uppercase tracking-wider text-muted-foreground">{label}</div>
      <div className="font-mono text-xl text-foreground">{value}</div>
      {sub && <div className="font-mono text-[11px] text-muted-foreground">{sub}</div>}
    </div>
  );
}

const cash = (v: number | null | undefined) => (v == null ? 'N/A' : `$${fmt(v)}`);
const elix = (v: number | null | undefined) => (v == null ? 'N/A' : `${fmt(v)} ELIX`);

const SUPPLY = [
  { key: 'held_by_players', label: 'Held by players', alpha: 1 },
  { key: 'in_pool', label: 'In pool', alpha: 0.6 },
  { key: 'in_token_pools', label: 'In token pools', alpha: 0.35 },
  { key: 'burned', label: 'Burned', alpha: 0.15 },
] as const;

const HISTORY = [
  { key: 'bridge_reserve_cash', label: 'Bridge reserve', format: cash },
  { key: 'fee_revenue_30d', label: 'Fee revenue 30d', format: cash },
  { key: 'holders', label: 'Holders', format: (v: number | null) => fmt(v, 0) },
] as const;

function Protocol({ data }: { data: ObsidianProtocolResponse }) {
  const l = data.latest;
  if (!l) return <div className="py-5 text-center text-[13px] text-muted-foreground">no protocol snapshots yet</div>;
  const v = data.vitrine;
  const supplyTotal = SUPPLY.reduce((sum, s) => sum + (l[s.key] ?? 0), 0);

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap gap-2">
        <Figure label="Bridge reserve" sub={elix(l.bridge_reserve_elix)} value={cash(l.bridge_reserve_cash)} />
        <Figure label="Fees today" value={cash(l.fee_revenue_today)} />
        <Figure label="Fees 7d" value={cash(l.fee_revenue_7d)} />
        <Figure label="Fees 30d" value={cash(l.fee_revenue_30d)} />
      </div>
      <div className="flex flex-wrap gap-2 border-t border-white/5 pt-3">
        <Figure label="Holders" value={fmt(l.holders, 0)} />
        <Figure label="Active tokens 24h" value={fmt(l.active_tokens_24h, 0)} />
        <Figure label="Airdrop distributed" value={elix(l.airdrop_distributed_elix)} />
        {/* Upstream sends fractions (0.08 / 0.25); shown as 8% / 25% per owner ruling 2026-12-10. */}
        <Figure label="Entry / exit fee" value={`${feePct(l.entry_fee)} / ${feePct(l.exit_fee)}`} />
      </div>

      {supplyTotal > 0 && (
        <div className="border-t border-white/5 px-3 pt-4">
          <div className="mb-2 font-mono text-[10px] uppercase tracking-wider text-muted-foreground">Supply split</div>
          <div className="flex h-2 overflow-hidden rounded-full bg-white/5">
            {SUPPLY.map((s) => (
              <div key={s.key} style={{ width: `${((l[s.key] ?? 0) / supplyTotal) * 100}%`, background: `hsl(var(--pearl-500) / ${s.alpha})` }} />
            ))}
          </div>
          <div className="mt-2 flex flex-wrap gap-x-5 gap-y-1 font-mono text-[11px] text-muted-foreground">
            {SUPPLY.map((s) => (
              <span key={s.key}>
                <span className="mr-1.5 inline-block h-2 w-2 rounded-full" style={{ background: `hsl(var(--pearl-500) / ${s.alpha})` }} />
                {s.label} <span className="text-foreground">{elix(l[s.key])}</span>
              </span>
            ))}
          </div>
        </div>
      )}

      {v && (
        <div className="flex flex-wrap gap-2 border-t border-white/5 pt-3">
          <Figure label="Vitrine treasury" value={elix(v.elix)} />
          <Figure label="From mint" value={elix(v.from_mint_elix)} />
          <Figure label="From fees" value={elix(v.from_fees_elix)} />
          <Figure label="Minted" value={fmt(v.minted, 0)} />
        </div>
      )}

      <div className="border-t border-white/5 pt-4">
        {data.locked ? (
          <ProLock label="Protocol history is Pro">
            <div className="grid gap-6 sm:grid-cols-3">
              {HISTORY.map((h) => <div key={h.key} className="h-28 rounded bg-white/5" />)}
            </div>
          </ProLock>
        ) : (
          <div className="grid gap-6 sm:grid-cols-3">
            {HISTORY.map((h) => (
              <div key={h.key} className="px-3">
                <div className="mb-1 flex items-baseline justify-between font-mono text-[10px] uppercase tracking-wider text-muted-foreground">
                  <span>{h.label}</span>
                  <span className="text-[11px] normal-case text-foreground">{h.format(l[h.key])}</span>
                </div>
                <StarredSparkline color="hsl(var(--pearl-500))" points={data.history.map((p) => ({ at: p.fetched_at, value: p[h.key] }))} />
              </div>
            ))}
          </div>
        )}
      </div>
    </div>
  );
}

type BoardCol = 'ticker' | 'risk_score' | 'stage' | 'pool_change_24h' | 'pool_change_7d' | 'days_since_trade' | 'factors';

const BOARD_COLUMNS: { label: string; col: BoardCol; className?: string }[] = [
  { label: 'Token', col: 'ticker' },
  { label: 'Risk', col: 'risk_score' },
  { label: 'Stage', col: 'stage' },
  { label: 'Pool 24h', col: 'pool_change_24h' },
  { label: 'Pool 7d', col: 'pool_change_7d' },
  { label: 'Last trade', col: 'days_since_trade' },
  { label: 'Contributing factors', col: 'factors', className: 'hidden !text-left sm:table-cell' },
];

// Stage sorts by lifecycle order, not alphabetically; factors by how many fired.
function boardValue(t: HealthToken, col: BoardCol): string | number | null {
  if (col === 'stage') return STAGES.indexOf(t.stage);
  if (col === 'factors') return t.factors.length;
  return t[col];
}

function BoardTable({ rows }: { rows: HealthToken[] }) {
  // Starts riskiest-first (server order); a header click re-sorts, highest first.
  const { sorted, sort, toggleSort } = useSortableRows<HealthToken, BoardCol>(rows, null, { getValue: boardValue, firstDir: 'desc' });
  return (
    <div className="overflow-x-auto">
      <table className="panel-table w-full">
        <thead>
          <tr>
            {BOARD_COLUMNS.map((c) => (
              <SortableTh className={c.className ?? ''} col={c.col} key={c.col} label={c.label} sort={sort} toggleSort={toggleSort} />
            ))}
          </tr>
        </thead>
        <tbody>
          {sorted.map((t) => (
            <BoardRows key={t.ticker} t={t} />
          ))}
        </tbody>
      </table>
    </div>
  );
}

/** Obsidian Health (#472): a rug/abandonment risk board driven by a
 * transparent rules engine (obsidian_health.py). Summary counts and the
 * rule table are free; the ranked board is a Pro teaser (top 5 riskiest). */
export function ObsidianHealth() {
  useDocumentTitle('Obsidian · Health');
  const q = useQuery({ queryKey: ['obsidian-health'], queryFn: api.obsidianHealth });
  const protocol = useQuery({ queryKey: ['obsidian-protocol'], queryFn: api.obsidianProtocol });

  const status = q.isError ? (
    <div className="py-5 text-center text-[13px] text-haze-400">Couldn't load token health. Try refreshing.</div>
  ) : (
    <div className="py-5 text-center text-[13px] text-muted-foreground">loading…</div>
  );
  const data = q.data;

  return (
    <div>
      <PageIntro eyebrow="Obsidian" title="Health" />
      <p className="mb-6 max-w-2xl text-[13px] text-muted-foreground">
        Heuristic risk flags, not predictions. Each token's score is the sum of the plain rules it trips (liquidity drain,
        trading decay, upstream health, creator holdings), and every contributing factor is shown.
      </p>

      <Reveal>
        <Panel
          description="How many tracked tokens sit in each lifecycle stage and risk tier right now."
          seal={data ? `${data.summary.total} tokens` : undefined}
          title="Summary"
        >
          {!data ? (
            status
          ) : (
            <div className="space-y-4">
              <div className="flex flex-wrap gap-2">
                {STAGES.map((s) => (
                  <Count key={s} label={s} value={data.summary.by_stage[s]} />
                ))}
              </div>
              <div className="flex flex-wrap gap-2 border-t border-white/5 pt-3">
                {TIERS.map((t) => (
                  <Count key={t} color={TIER_COLOR[t]} label={`${t} risk`} value={data.summary.by_tier[t]} />
                ))}
              </div>
            </div>
          )}
        </Panel>
      </Reveal>

      <Reveal className="mt-4 sm:mt-6" delay={0.07}>
        <Panel
          description="Tokens ranked by risk score (0-100): high ≥ 50, elevated ≥ 25. Stage: rugged = pool down ≥80% over 24h/7d; launching = under 3 days old; dead = no trade in 14+ days or never traded; fading = no trade in 3+ days, halving trade count, or pool down ≥40% over 7d; otherwise active. A rule whose input is missing doesn't fire -- the row says which inputs were missing."
          seal="rules engine · riskiest first"
          title="Risk Board"
        >
          {!data ? (
            status
          ) : (
            <>
              <BoardTable rows={data.board.rows} />
              {data.board.locked && (
                <>
                  <div className="mt-3 text-center font-mono text-[11px] text-muted-foreground">
                    Showing {data.board.rows.length} of {data.board.total} tokens
                  </div>
                  <ProLock label="Pro required for the full board">
                    {Array.from({ length: 6 }).map((_, i) => (
                      <div key={i} className="border-b border-white/5 py-4">
                        <div className="h-4 w-full rounded bg-white/5" />
                      </div>
                    ))}
                  </ProLock>
                </>
              )}
            </>
          )}
        </Panel>
      </Reveal>

      <Reveal className="mt-4 sm:mt-6" delay={0.14}>
        <Panel
          description="Every rule the score is built from, with its weight. Negative weights are mitigating."
          seal="score = Σ fired weights, clamped 0–100"
          title="Rules"
        >
          {!data ? (
            status
          ) : (
            <ul className="grid gap-x-8 gap-y-2 sm:grid-cols-2">
              {data.rules.map((r) => (
                <li key={r.id} className="flex items-baseline justify-between gap-4 text-[13px]">
                  <span className="text-foreground">{r.label}</span>
                  <span className="font-mono text-muted-foreground">{r.weight > 0 ? `+${r.weight}` : r.weight}</span>
                </li>
              ))}
            </ul>
          )}
        </Panel>
      </Reveal>

      <Reveal className="mt-4 sm:mt-6" delay={0.21}>
        <Panel
          description="Protocol-wide figures the game reports for the Obsidian economy: the cash bridge reserve, fee revenue, holder and activity counts, how the ELIX supply is split, and the Vitrine treasury. Current figures are free; the hourly history is Pro."
          seal={protocol.data?.latest ? `as of ${timeAgo(protocol.data.latest.fetched_at)}` : undefined}
          title="Protocol"
        >
          {protocol.isError ? (
            <div className="py-5 text-center text-[13px] text-haze-400">Couldn't load protocol figures. Try refreshing.</div>
          ) : !protocol.data ? (
            <div className="py-5 text-center text-[13px] text-muted-foreground">loading…</div>
          ) : (
            <Protocol data={protocol.data} />
          )}
        </Panel>
      </Reveal>
    </div>
  );
}
