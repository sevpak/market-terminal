import { Navigate } from 'react-router-dom';
import { useQuery } from '@tanstack/react-query';
import { api } from '@/lib/api';
import { useDocumentTitle } from '@/lib/use-document-title';
import { useAuth } from '@/lib/use-auth';
import { fmt, timeAgo } from '@/lib/format';
import { useSortableRows } from '@/lib/use-sortable-rows';
import { PageIntro } from '@/components/panels/page-intro';
import { Panel } from '@/components/panels/panel';
import { EntityLink } from '@/components/panels/entity-link';
import { SortableTh } from '@/components/panels/sortable-th';
import { Reveal } from '@/components/reveal';
import type { TrackedPlayerSnapshot, TokenDetail } from '@/types/api';

/** Reachable by the owner OR a granted admin (see
 * the internal design notes) -- a
 * UI-scoping choice, not a confidentiality boundary (see docs/frontend-design-notes.md).
 * Guards client-side on isAdmin in addition to the API's own 403, so a
 * non-admin never sees a flash of an empty/erroring table before being
 * redirected. Shows every player/token
 * poller.sweep_player_details()/sweep_token_details() has ever swept --
 * not just WATCHED_PLAYERS/WATCHED_TOKENS -- so this can grow to hundreds
 * of rows; both tables scroll internally (max-h-[560px]) rather than
 * growing the page. */
export function AdminTracking() {
  useDocumentTitle('Admin · Tracking');
  const { isAdmin, isLoading } = useAuth();
  const tracking = useQuery({ queryKey: ['admin-tracking'], queryFn: api.adminTracking, enabled: isAdmin });

  if (isLoading) return null;
  if (!isAdmin) return <Navigate replace to="/" />;

  return (
    <div>
      <PageIntro eyebrow="Admin" title="Tracked Players &amp; Coins" />
      <Reveal className="mb-16 grid grid-cols-1 gap-6 sm:mb-20 sm:grid-cols-2">
        <Panel seal={`${tracking.data?.players.length ?? 0} shown`} title="Players">
          {tracking.isError ? (
            <div className="py-5 text-center text-[13px] text-haze-400">
              Couldn't load tracked players. Try refreshing.
            </div>
          ) : tracking.isLoading ? (
            <div className="py-5 text-center text-[13px] text-muted-foreground">loading…</div>
          ) : (
            <TrackedPlayersTable rows={tracking.data?.players ?? []} />
          )}
        </Panel>
        <Panel seal={`${tracking.data?.tokens.length ?? 0} shown`} title="Coins">
          {tracking.isError ? (
            <div className="py-5 text-center text-[13px] text-haze-400">
              Couldn't load tracked coins. Try refreshing.
            </div>
          ) : tracking.isLoading ? (
            <div className="py-5 text-center text-[13px] text-muted-foreground">loading…</div>
          ) : (
            <TrackedTokensTable rows={tracking.data?.tokens ?? []} />
          )}
        </Panel>
      </Reveal>
    </div>
  );
}

// `useSortableRows`'s generic is constrained to `Record<string, string |
// number | null>` -- a plain type-literal shape gets TypeScript's implicit
// index signature when checked against that constraint, but the imported
// `interface TrackedPlayerSnapshot` (types/api.ts) does not, so it can't be
// passed directly (same reason `dashboard.tsx`'s remaining `AllTokensTable`
// uses a local `type TokenRow = {...}` rather than an imported interface).
// This local literal type mirrors `TrackedPlayerSnapshot` field-for-field
// purely to satisfy that constraint; the component's public prop type stays
// `TrackedPlayerSnapshot[]` per the shared API contract.
type TrackedPlayerRow = { username: string; elix_balance: number | null; portfolio_elix: number | null; fetched_at: string };

const TRACKED_PLAYERS_COLUMNS: { label: string; col: keyof TrackedPlayerRow; title?: string }[] = [
  { label: 'Player', col: 'username' },
  { label: 'Elix Bal.', col: 'elix_balance' },
  { label: 'Portfolio (elix)', col: 'portfolio_elix' },
  {
    label: 'Last Changed',
    col: 'fetched_at',
    title: "Last time this player's balance or portfolio changed (sweeps run every PLAYER_SWEEP_SECONDS regardless)",
  },
];

function TrackedPlayersTable({ rows }: { rows: TrackedPlayerSnapshot[] }) {
  const { sorted, sort, toggleSort } = useSortableRows(rows as TrackedPlayerRow[], 'username');

  if (!rows.length) {
    return <div className="py-5 text-center text-[13px] text-muted-foreground">no players tracked yet</div>;
  }

  return (
    <div className="max-h-[560px] overflow-auto">
      <table className="w-full border-collapse text-[13px]">
        <thead>
          <tr>
            {TRACKED_PLAYERS_COLUMNS.map(({ label, col, title }) => (
              <SortableTh key={col} label={label} col={col} sort={sort} toggleSort={toggleSort} title={title} />
            ))}
          </tr>
        </thead>
        <tbody>
          {sorted.map((p) => (
            <tr key={p.username}>
              <td className="border-b border-white/10 py-2.5 pr-2 last:border-b-0">
                <EntityLink accent="violet" to={`/obsidian/player/${encodeURIComponent(p.username)}`}>{p.username}</EntityLink>
              </td>
              <td className="border-b border-white/10 py-2.5 pr-2 font-mono text-[12.5px]">{fmt(p.elix_balance)}</td>
              <td className="border-b border-white/10 py-2.5 pr-2 font-mono text-[12.5px] text-violet-500">{fmt(p.portfolio_elix)}</td>
              <td className="border-b border-white/10 py-2.5 font-mono text-[12px] text-muted-foreground" title={p.fetched_at}>
                {timeAgo(p.fetched_at)}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

// Same `Record<string, ...>` constraint workaround as `TrackedPlayerRow`
// above -- mirrors `TokenDetail` (types/api.ts) field-for-field, only for
// the columns of this table.
type TrackedTokenRow = {
  ticker: string;
  price: number | null;
  pool_elix: number | null;
  supply: number | null;
  burned: number | null;
  lock: string | null;
  created_at: string | null;
  fetched_at: string;
};

const TRACKED_TOKENS_COLUMNS: { label: string; col: keyof TrackedTokenRow }[] = [
  { label: 'Ticker', col: 'ticker' },
  { label: 'Price', col: 'price' },
  { label: 'Pool Elix', col: 'pool_elix' },
  { label: 'Supply', col: 'supply' },
  { label: 'Burned', col: 'burned' },
  { label: 'Lock', col: 'lock' },
  { label: 'Created', col: 'created_at' },
  { label: 'Last Updated', col: 'fetched_at' },
];

function formatDate(iso: string | null): string {
  if (!iso) return 'N/A';
  return new Intl.DateTimeFormat('en-US', { month: 'short', day: 'numeric', year: 'numeric' }).format(new Date(iso));
}

function TrackedTokensTable({ rows }: { rows: TokenDetail[] }) {
  const { sorted, sort, toggleSort } = useSortableRows(rows as TrackedTokenRow[], 'ticker');

  if (!rows.length) {
    return <div className="py-5 text-center text-[13px] text-muted-foreground">no coins tracked yet</div>;
  }

  return (
    <div className="max-h-[560px] overflow-auto">
      <table className="w-full border-collapse text-[13px]">
        <thead>
          <tr>
            {TRACKED_TOKENS_COLUMNS.map(({ label, col }) => (
              <SortableTh key={col} label={label} col={col} sort={sort} toggleSort={toggleSort} />
            ))}
          </tr>
        </thead>
        <tbody>
          {sorted.map((t) => (
            <tr key={t.ticker}>
              <td className="border-b border-white/10 py-2.5 pr-2 last:border-b-0">
                <EntityLink accent="violet" to={`/obsidian/token/${encodeURIComponent(t.ticker)}`}>{t.ticker}</EntityLink>
              </td>
              <td className="border-b border-white/10 py-2.5 pr-2 font-mono text-[12.5px]">{fmt(t.price, 6)}</td>
              <td className="border-b border-white/10 py-2.5 pr-2 font-mono text-[12.5px]">{fmt(t.pool_elix)}</td>
              <td className="border-b border-white/10 py-2.5 pr-2 font-mono text-[12.5px]">{fmt(t.supply, 0)}</td>
              <td className="border-b border-white/10 py-2.5 pr-2 font-mono text-[12.5px]">{fmt(t.burned, 0)}</td>
              <td className="border-b border-white/10 py-2.5 pr-2 font-mono text-[12.5px] text-muted-foreground">{t.lock || 'N/A'}</td>
              <td className="border-b border-white/10 py-2.5 pr-2 font-mono text-[12px] text-muted-foreground" title={t.created_at ?? undefined}>
                {formatDate(t.created_at)}
              </td>
              <td className="border-b border-white/10 py-2.5 font-mono text-[12px] text-muted-foreground" title={t.fetched_at}>
                {timeAgo(t.fetched_at)}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
