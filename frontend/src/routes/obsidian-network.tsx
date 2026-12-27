import type { ReactNode } from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import { useQuery } from '@tanstack/react-query';
import { api } from '@/lib/api';
import { useDocumentTitle } from '@/lib/use-document-title';
import { heatmapGlow } from '@/lib/theme';
import type { NameAsk, NameHolder, NameSale, NetworkNames, NetworkRelays, ObsidianTeaser, RelayBestBuy, RelayTopEarner } from '@/types/api';
import { EntityLink } from '@/components/panels/entity-link';
import { PageIntro } from '@/components/panels/page-intro';
import { Panel } from '@/components/panels/panel';
import { ProLock } from '@/components/panels/pro-lock';
import { Reveal } from '@/components/reveal';

type Board = 'relays' | 'names';

const GREEN = heatmapGlow(1).color;
const RED = heatmapGlow(-1).color;
const HAIRLINE = { borderColor: 'hsl(220 30% 72% / .14)' };
const SECTION = 'mt-10 sm:mt-14';

const whole = (n: number | null | undefined) => (n == null ? '—' : Math.round(n).toLocaleString('en-US'));
const compactFmt = new Intl.NumberFormat('en-US', { notation: 'compact', maximumFractionDigits: 1 });
const compact = (n: number | null | undefined) => (n == null ? '—' : compactFmt.format(n));
const cash = (elix: number | null, price: number | null) => (elix != null && price ? ` · ≈ $${compact(elix * price)}` : '');
const times = (n: number | null) => (n == null ? '—' : `${n >= 10 ? whole(n) : n.toFixed(1)}×`);
const hubName = (h: string | null) => (h == null ? 'unmapped' : h === 'exchange' ? h : `${h}.elix`);
const hubRing = (h: string | null, ring: number | null) => `${h ?? '—'} · ${ring ?? '—'}`;
const dayLabel = (iso: string, opts: Intl.DateTimeFormatOptions = {}) =>
  new Date(iso.length === 10 ? `${iso}T00:00:00Z` : iso).toLocaleDateString('en-US', { month: 'short', day: 'numeric', timeZone: 'UTC', ...opts });
/** A relay day's allocation is paid at 00:00 UTC the next day. */
const paidOn = (day: string) => new Date(Date.parse(`${day}T00:00:00Z`) + 86_400_000).toISOString().slice(0, 10);

function Segmented<V extends string>({ label, options, value, onChange }: {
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

function Stats({ items }: { items: { label: string; value: ReactNode; sub: ReactNode }[] }) {
  return (
    <div className="grid grid-cols-2 gap-x-6 sm:grid-cols-4" aria-label="Today" role="group">
      {items.map((s) => (
        <div className="border-t pb-5 pt-4" key={s.label} style={HAIRLINE}>
          <div className="font-mono text-[10px] font-medium uppercase tracking-[0.16em] text-dust-500">{s.label}</div>
          <div className="mt-2.5 font-mono text-[1.42rem] font-normal tabular-nums tracking-[-0.02em] text-foreground">{s.value}</div>
          <div className="mt-1 text-[13px] text-muted-foreground">{s.sub}</div>
        </div>
      ))}
    </div>
  );
}

function ProChip() {
  return (
    <Link className="font-mono text-[9.5px] font-medium uppercase tracking-[0.08em] no-underline" style={{ color: GREEN }} to="/upgrade">
      Pro
    </Link>
  );
}

/** `player` absent = withheld for free viewers; null = owner not linked to a player. */
function playerCell(r: { player?: string | null }) {
  if (!('player' in r)) return <ProChip />;
  if (!r.player) return <span className="text-muted-foreground">not linked</span>;
  return <EntityLink to={`/obsidian/player/${encodeURIComponent(r.player)}#names`}>{r.player}</EntityLink>;
}

function Note({ children }: { children: ReactNode }) {
  return <p className="mt-4 text-[12.5px] leading-relaxed text-dust-500">{children}</p>;
}

interface Column<T> {
  label: string;
  cell: (row: T, i: number) => ReactNode;
}

/** A teaser list: the server withholds rows for non-Pro (app.py's _network_view); ProLock is only the visual. */
function Table<T>({ data, columns, lockLabel, empty }: {
  data: ObsidianTeaser<T>;
  columns: Column<T>[];
  lockLabel: string;
  empty: string;
}) {
  return (
    <>
      {data.rows.length > 0 ? (
        <div className="overflow-x-auto">
          <table className="panel-table w-full border-collapse font-mono">
            <thead>
              <tr>{columns.map((c) => <th key={c.label} scope="col">{c.label}</th>)}</tr>
            </thead>
            <tbody>
              {data.rows.map((row, i) => (
                <tr key={i}>{columns.map((c) => <td key={c.label}>{c.cell(row, i)}</td>)}</tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : (
        !data.locked && <div className="py-5 text-center text-muted-foreground">{empty}</div>
      )}
      {data.locked && (
        <ProLock label={lockLabel}>
          {Array.from({ length: 4 }).map((_, i) => (
            <div className="border-b border-white/10 py-3" key={i}>
              <div className="h-4 w-full rounded bg-white/5" />
            </div>
          ))}
        </ProLock>
      )}
    </>
  );
}

function Bars({ rows }: { rows: { label: string; value: number; text: string; muted?: boolean }[] }) {
  const max = Math.max(...rows.map((r) => r.value), 1);
  return (
    <div className="grid grid-cols-[88px_minmax(0,1fr)_auto] items-center gap-x-4 gap-y-3.5 sm:grid-cols-[120px_minmax(0,1fr)_150px]">
      {rows.map((r) => (
        <div className="contents" key={r.label}>
          <span className={`text-[13px] font-medium leading-tight ${r.muted ? 'text-muted-foreground' : 'text-foreground'}`}>{r.label}</span>
          <div className="h-2.5 rounded-full bg-white/5">
            <div
              className="h-2.5 rounded-full"
              style={{ width: `${Math.max((r.value / max) * 100, 0.5)}%`, background: r.muted ? 'hsl(var(--dust-500))' : GREEN }}
            />
          </div>
          <span className={`text-right font-mono text-[13px] tabular-nums ${r.muted ? 'text-muted-foreground' : 'text-foreground'}`}>{r.text}</span>
        </div>
      ))}
    </div>
  );
}

function ClosedNote({ closed }: { closed: boolean }) {
  if (!closed) return null;
  return (
    <p className="mb-4 rounded-[10px] border px-4 py-2.5 font-mono text-[11px] uppercase tracking-wider text-muted-foreground" style={HAIRLINE}>
      Closed upstream — showing last good data
    </p>
  );
}

/** `paid`: "Paid yesterday" or "Paid <date>". `pro`: rows carry the Pro-only per-plot keys (absent for free viewers). */
const earnerColumns = (paid: string, pro: boolean): Column<RelayTopEarner>[] => [
  { label: '#', cell: (_, i) => <span className="text-muted-foreground">{i + 1}</span> },
  { label: 'Plot', cell: (r) => `#${r.plot}` },
  { label: 'Hub · ring', cell: (r) => hubRing(r.hub, r.ring) },
  { label: 'Owner', cell: (r) => r.owner },
  { label: 'Player', cell: playerCell },
  ...(pro
    ? [
        { label: 'Owner paid', cell: (r: RelayTopEarner) => whole(r.owner_paid_elix) },
        { label: 'Earned since', cell: (r: RelayTopEarner) => whole(r.earned_since_elix) },
      ]
    : []),
  { label: paid, cell: (r) => whole(r.paid_elix) },
  { label: 'Est. / week', cell: (r) => <span className="text-muted-foreground">{whole(r.est_week_elix)}</span> },
  { label: 'vs est.', cell: (r) => <span style={{ color: r.vs_est == null ? undefined : r.vs_est >= 1 ? GREEN : RED }}>{times(r.vs_est)}</span> },
];

const buyColumns = (paid: string): Column<RelayBestBuy>[] => [
  { label: 'Plot', cell: (r) => `#${r.plot}` },
  { label: 'Hub · ring', cell: (r) => hubRing(r.hub, r.ring) },
  { label: 'Price', cell: (r) => whole(r.price_elix) },
  { label: paid, cell: (r) => whole(r.paid_elix) },
  { label: 'Days to repay', cell: (r) => (r.days_to_repay == null ? '—' : r.days_to_repay.toLocaleString('en-US', { maximumFractionDigits: 1 })) },
  { label: 'Seller', cell: (r) => r.seller },
];

function RelaysBoard({ d }: { d: NetworkRelays }) {
  const h = d.headline;
  const day = h.payout_day;
  const todayUtc = new Date().toISOString().slice(0, 10);
  const total = day ? (h.paid_last_payout_elix ?? 0) + (h.to_treasury_elix ?? 0) : null;
  const est = d.estimate_week_elix;
  const top = d.by_hub[0];
  const first = d.days.length === 1;
  const yesterday = !!day && paidOn(day) === todayUtc;
  const paidDate = day ? dayLabel(paidOn(day)) : null; // payouts are labelled by the date they were paid
  const when = yesterday ? 'yesterday' : paidDate; // null: no payout seen yet
  const pro = d.top_earners.rows.length > 0 && 'owner_paid_elix' in d.top_earners.rows[0];
  return (
    <>
      <ClosedNote closed={d.closed} />
      <Stats
        items={[
          {
            label: yesterday ? 'Paid to owners yesterday' : `Paid to owners${paidDate ? `, ${paidDate}` : ''}`,
            value: whole(h.paid_last_payout_elix),
            sub: `ELIX${cash(h.paid_last_payout_elix, h.elix_price_cash)}`,
          },
          { label: 'Building for tonight', value: whole(h.pool_elix), sub: 'ELIX · pays 00:00 UTC' },
          { label: 'Plots owned', value: `${h.owned} / ${h.total}`, sub: `${h.listed} listed for resale` },
          {
            label: 'Cheapest unsold plot',
            value: whole(h.cheapest_unsold?.price),
            sub: h.cheapest_unsold
              ? `ELIX · plot #${h.cheapest_unsold.plot}, ${h.cheapest_unsold.hub ?? 'unmapped'} ring ${h.cheapest_unsold.ring ?? '—'}`
              : 'none for sale',
          },
        ]}
      />

      <Reveal className={SECTION}>
        <Panel
          seal={paidDate ?? undefined}
          surface="glass"
          title={first ? 'First payout, by hub' : 'Last payout, by hub'}
        >
          {!day ? (
            <p className="py-6 text-center text-muted-foreground">
              {d.collecting_since ? `Collecting since ${dayLabel(d.collecting_since, { year: 'numeric' })}` : 'Collecting — first payout not seen yet'}
            </p>
          ) : (
            <div className="mt-5 flex flex-col gap-6">
              <Bars
                rows={[
                  ...d.by_hub.map((b) => ({ label: hubName(b.hub), value: b.paid_elix, text: whole(b.paid_elix) })),
                  ...(est ? [{ label: "Page's estimate", value: est, text: `${whole(est)} / wk`, muted: true }] : []),
                ]}
              />
              {d.days.length > 0 && (
                <div className="border-t pt-5" style={HAIRLINE}>
                  <div className="eyebrow mb-3">Each payout</div>
                  <Bars rows={d.days.map((x) => ({ label: dayLabel(paidOn(x.day)), value: x.paid_elix ?? 0, text: whole(x.paid_elix) }))} />
                </div>
              )}
              <p className="text-sm leading-relaxed text-muted-foreground">
                {est && total ? (
                  <>
                    The {first ? 'first' : 'last'} payout was about{' '}
                    <span className="text-foreground">{times(total / est)} its estimate for a whole week</span>
                    {top && total ? `, ${Math.round((top.paid_elix / total) * 100)}% of it from plots near ${hubName(top.hub)}` : ''}.{' '}
                  </>
                ) : null}
                Each new day adds a bar here, so you can see whether fees hold up.
              </p>
            </div>
          )}
        </Panel>
      </Reveal>

      <Reveal className={SECTION} delay={0.07}>
        <Panel seal={`${d.top_earners.rows.length} of ${d.top_earners.total}`} title={!when ? 'Top earners' : yesterday ? 'Top earners yesterday' : `Top earners, ${when}`}>
          <Table
            columns={earnerColumns(when ? `Paid ${when}` : 'Paid', pro)}
            data={d.top_earners}
            empty={day ? 'no owned plot was paid' : 'no payout seen yet'}
            lockLabel={`All ${d.top_earners.total} plots with Pro`}
          />
        </Panel>
      </Reveal>

      <Reveal className={SECTION} delay={0.14}>
        <Panel seal={`For sale, ranked by ${yesterday ? "yesterday's" : when ? `${when}'s` : 'last'} pay ÷ price`} title="Best buys right now">
          <Table
            columns={buyColumns(when ? `Paid ${when}` : 'Paid')}
            data={d.best_buys}
            empty={day ? 'nothing for sale' : 'needs one payout first'}
            lockLabel="Pro required"
          />
          <Note>{yesterday ? 'Yesterday’s' : when ? `${when}’s` : 'One day’s'} pay is one day of fees. It is not a promise of what a plot earns next.</Note>
        </Panel>
      </Reveal>
    </>
  );
}

const HOLDER_COLUMNS: Column<NameHolder>[] = [
  { label: '#', cell: (_, i) => <span className="text-muted-foreground">{i + 1}</span> },
  { label: 'Holder', cell: (r) => r.owner },
  { label: 'Player', cell: playerCell },
  { label: 'Names', cell: (r) => whole(r.names) },
  { label: 'ELIX spent', cell: (r) => whole(r.spent_elix) },
];

type Deal = { kind: 'sold'; row: NameSale } | { kind: 'asking'; row: NameAsk };
const DEAL_COLUMNS: Column<Deal>[] = [
  { label: 'Name', cell: (d) => `${d.row.name}.elix` },
  { label: 'Kind', cell: (d) => <span style={d.kind === 'sold' ? { color: GREEN } : undefined}>{d.kind}</span> },
  { label: 'Who', cell: (d) => (d.kind === 'sold' ? `${d.row.seller ?? '—'} → ${d.row.buyer ?? '—'}` : d.row.seller ?? '—') },
  { label: 'Price (ELIX)', cell: (d) => whole(d.row.price_elix) },
  { label: 'Markup', cell: (d) => times(d.row.markup) },
];

const PRICE_LABELS: [string, string][] = [['1', '1 letter'], ['2', '2'], ['3', '3'], ['4', '4'], ['5+', '5+']];

/** names.elix has no public list of names, so holder counts cover only the names we've found. */
function CoverageNote({ h }: { h: NetworkNames['headline'] }) {
  const total = h.held_upstream;
  const raw = total ? (100 * h.known_held) / total : null;
  const pct = raw == null ? null : raw > 0 && raw < 1 ? '<1' : String(Math.round(raw));
  return (
    <p className="mb-4 text-[13px] leading-relaxed text-muted-foreground">
      <span className="text-foreground">
        We know who owns {whole(h.known_held)}
        {total != null ? ` of ${whole(total)} held names (${pct}%)` : ' held names'}
        {h.owners != null ? `, across ${whole(h.known_owners)} of ${whole(h.owners)} owners` : ''}.
      </span>{' '}
      names.elix doesn&apos;t publish a list of every name, so we only find names that are claimed, sold or listed
      while we watch, plus names we check directly. Counts here are minimums: a holder whose names we haven&apos;t found
      can be missing or ranked too low.
    </p>
  );
}

function NamesBoard({ d }: { d: NetworkNames }) {
  const h = d.headline;
  const free = d.coming_free;
  const deals: ObsidianTeaser<Deal> = {
    rows: [...d.sales.rows.map((row) => ({ kind: 'sold' as const, row })), ...d.asks.rows.map((row) => ({ kind: 'asking' as const, row }))],
    total: d.sales.total + d.asks.total,
    locked: d.sales.locked || d.asks.locked,
  };
  return (
    <>
      <ClosedNote closed={d.closed} />
      <Stats
        items={[
          { label: 'Names held', value: whole(h.held_upstream ?? h.seen), sub: h.owners == null ? 'owners not seen yet' : `by ${whole(h.owners)} owners · ${whole(h.known_held)} found so far` },
          { label: 'For sale', value: whole(h.listed), sub: h.cheapest_ask_elix == null ? 'no asks' : `cheapest ask ${whole(h.cheapest_ask_elix)} ELIX` },
          { label: 'Resales, all time', value: whole(h.resales), sub: `${whole(h.resale_volume_elix)} ELIX traded` },
          { label: 'Paid to the treasury', value: compact(h.to_treasury_elix), sub: `ELIX${cash(h.to_treasury_elix, h.elix_price_cash)}` },
        ]}
      />

      <Reveal className={SECTION}>
        <Panel surface="glass">
          <div className="flex flex-wrap gap-10">
            <div className="flex min-w-0 flex-[1_1_320px] flex-col gap-4">
              <h2 className="h-panel text-foreground">What a name costs per year</h2>
              {d.prices ? (
                <>
                  <div className="grid grid-cols-3 gap-3 sm:grid-cols-5">
                    {PRICE_LABELS.map(([k, label]) => (
                      <div key={k}>
                        <div className="font-mono text-[11px] text-dust-500">{label}</div>
                        <div className="mt-1.5 font-mono text-lg">{compact(d.prices?.[k])}</div>
                      </div>
                    ))}
                  </div>
                  <p className="text-[13px] leading-relaxed text-muted-foreground">
                    ELIX, renewed yearly with 30 days&apos; grace. Resales pay 3% to the treasury.
                  </p>
                </>
              ) : (
                <p className="text-[13px] text-muted-foreground">Prices not seen yet.</p>
              )}
            </div>
            <div className="flex min-w-0 flex-[1_1_320px] flex-col gap-3.5 border-t pt-6 sm:border-l sm:border-t-0 sm:pl-10 sm:pt-0" style={HAIRLINE}>
              <h2 className="h-panel text-foreground">
                Coming free{d.head_start_ends_at ? ` ${dayLabel(d.head_start_ends_at)}, ${new Date(d.head_start_ends_at).toISOString().slice(11, 16)} UTC` : ''}
              </h2>
              <p className="text-[13px] leading-relaxed text-muted-foreground">
                Names held for players open to everyone at this time, if nobody claims them first.
              </p>
              {free.total === 0 ? (
                <span className="text-[13px] text-muted-foreground">No held names seen.</span>
              ) : (
              <details className="group">
                <summary className="w-fit cursor-pointer select-none list-none font-mono text-[11px] uppercase tracking-[0.08em] text-dust-500 hover:text-foreground [&::-webkit-details-marker]:hidden">
                  <span className="group-open:hidden">Show</span><span className="hidden group-open:inline">Hide</span> {free.total} {free.total === 1 ? 'name' : 'names'}
                </summary>
              <div className="mt-3 flex flex-wrap items-center gap-1.5">
                {free.rows.map((n) => (
                  <span className="rounded-[5px] border border-white/15 px-2 py-1 font-mono text-[12.5px]" key={n.name}>{n.name}</span>
                ))}
                {free.locked && free.total > free.rows.length && (
                  <Link className="px-2 py-1 font-mono text-[10.5px] uppercase tracking-[0.08em] no-underline" style={{ color: GREEN }} to="/upgrade">
                    + {free.total - free.rows.length} more with Pro
                  </Link>
                )}
              </div>
              </details>
              )}
            </div>
          </div>
        </Panel>
      </Reveal>

      <Reveal className={SECTION} delay={0.07}>
        <Panel seal={`by names found · ${d.holders.rows.length} of ${d.holders.total}`} title="Known associations">
          <CoverageNote h={h} />
          <Table columns={HOLDER_COLUMNS} data={d.holders} empty="no holders seen yet" lockLabel={`All ${d.holders.total} owners with Pro`} />
          <Note>
            Click a player to see every name we&apos;ve found under them. Player is the game account whose primary name
            matches the owner, as of that player&apos;s last check. An owner
            with no primary name can&apos;t be linked, and a name changed since then shows the old match until the next check.
          </Note>
        </Panel>
      </Reveal>

      <Reveal className={SECTION} delay={0.14}>
        <Panel seal="markup = price ÷ what it cost to claim" title="Sales and asks">
          <Table columns={DEAL_COLUMNS} data={deals} empty="no sales or asks seen yet" lockLabel={`All ${d.asks.total} asks with Pro`} />
        </Panel>
      </Reveal>
    </>
  );
}

const REFRESH = { refetchInterval: 300_000 };

/** Obsidian › Network: relay.elix plots and names.elix names (obsidian_network.py). Teaser + Pro. */
export function ObsidianNetwork() {
  useDocumentTitle('Obsidian · Network');
  const [params, setParams] = useSearchParams();
  const board: Board = params.get('board') === 'names' ? 'names' : 'relays';
  const relays = useQuery({ queryKey: ['network-relays'], queryFn: api.networkRelays, enabled: board === 'relays', ...REFRESH });
  const names = useQuery({ queryKey: ['network-names'], queryFn: api.networkNames, enabled: board === 'names', ...REFRESH });
  const q = board === 'relays' ? relays : names;

  return (
    <div>
      <PageIntro eyebrow="Obsidian · Network" title="Relays and names" />
      <p className="-mt-2 mb-5 max-w-2xl leading-relaxed text-muted-foreground sm:-mt-4">
        Who owns Obsidian&apos;s relays, what they really earn each day, and which plots and .elix names are worth buying.
        Collected from relay.elix and names.elix, before and after every payout.
      </p>
      <Segmented
        label="Board"
        onChange={(v) => setParams(v === 'relays' ? {} : { board: v }, { replace: true })}
        options={[{ value: 'relays', label: 'Relays' }, { value: 'names', label: 'Names' }]}
        value={board}
      />
      <div className="mt-6">
        {q.isLoading ? (
          <div className="py-10 text-center italic text-muted-foreground">loading…</div>
        ) : q.isError || !q.data ? (
          <div className="py-10 text-center text-muted-foreground">couldn&apos;t load the {board} board</div>
        ) : board === 'relays' ? (
          <RelaysBoard d={relays.data!} />
        ) : (
          <NamesBoard d={names.data!} />
        )}
      </div>
    </div>
  );
}
