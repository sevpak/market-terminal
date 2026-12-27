import { useState } from 'react';
import { Navigate } from 'react-router-dom';
import { useQueryClient, useQuery } from '@tanstack/react-query';
import { api } from '@/lib/api';
import { useDocumentTitle } from '@/lib/use-document-title';
import { useAuth } from '@/lib/use-auth';
import { timeAgo, truncateId } from '@/lib/format';
import { formatProRemaining } from '@/lib/pro';
import { PageIntro } from '@/components/panels/page-intro';
import { Panel } from '@/components/panels/panel';
import { Reveal } from '@/components/reveal';
import type { RegisteredAccount } from '@/types/api';

// Mirrors auth.py's DEMO_SESSION_PLAYFAB_ID -- the owner "demo view" session's
// sentinel playfab_id. Keep in sync.
const DEMO_SESSION_PLAYFAB_ID = '__demo__';

/** Owner-only -- granting/revoking admin is itself a true-owner-only
 * power, not delegable to another admin (see
 * the internal design notes). Guards
 * client-side on isOwner in addition to the API's own 403. A granted
 * admin redirects to /admin/tracking rather than all the way home. */
export function AdminUsers() {
  useDocumentTitle('Admin · Users');
  const { isOwner, isAdmin, isLoading } = useAuth();
  const users = useQuery({ queryKey: ['admin-users'], queryFn: api.adminUsers, enabled: isOwner });

  if (isLoading) return null;
  if (!isOwner) return <Navigate replace to={isAdmin ? '/admin/tracking' : '/'} />;

  return (
    <div>
      <PageIntro eyebrow="Admin" title="Registered Accounts" />
      <Reveal>
        <Panel fullWidth seal={`${users.data?.length ?? 0} shown`} title="Accounts">
          {users.isError ? (
            <div className="py-5 text-center text-[13px] text-haze-400">
              Couldn't load accounts. Try refreshing.
            </div>
          ) : users.isLoading ? (
            <div className="py-5 text-center text-[13px] text-muted-foreground">loading…</div>
          ) : (
            <AccountsTable rows={users.data ?? []} />
          )}
        </Panel>
      </Reveal>
    </div>
  );
}

type GrantKind = 'admin' | 'secret' | 'stock' | 'gem';

const GRANT_API: Record<GrantKind, { grant: (id: string) => Promise<unknown>; revoke: (id: string) => Promise<unknown> }> = {
  admin: { grant: api.grantAdmin, revoke: api.revokeAdmin },
  secret: { grant: api.grantSecretAccess, revoke: api.revokeSecretAccess },
  stock: { grant: api.grantStockAccess, revoke: api.revokeStockAccess },
  gem: { grant: api.grantGemAccess, revoke: api.revokeGemAccess },
};

function AccountsTable({ rows }: { rows: RegisteredAccount[] }) {
  const queryClient = useQueryClient();
  const [saving, setSaving] = useState<{ id: string; kind: GrantKind } | null>(null);
  const [errorId, setErrorId] = useState<string | null>(null);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);

  async function mutate(playfabId: string, kind: GrantKind, action: 'grant' | 'revoke') {
    setSaving({ id: playfabId, kind });
    setErrorId(null);
    setErrorMessage(null);
    try {
      await GRANT_API[kind][action](playfabId);
      queryClient.invalidateQueries({ queryKey: ['admin-users'] });
    } catch (e) {
      const err = e as Error & { status?: number };
      setErrorId(playfabId);
      setErrorMessage(
        err.status === 403 ? 'Permission denied.'
          : err.status === 409 ? (action === 'grant' ? 'Already has that access.' : "Doesn't have that access.")
          : 'Something went wrong. Try again.',
      );
    } finally {
      setSaving(null);
    }
  }

  if (!rows.length) {
    return <div className="py-5 text-center text-[13px] text-muted-foreground">no accounts yet</div>;
  }

  // Stable-sort the owner "demo view" sentinel row to the top; everything
  // else keeps the server's order.
  const sortedRows = [...rows].sort((a, b) =>
    a.playfab_id === DEMO_SESSION_PLAYFAB_ID ? -1 : b.playfab_id === DEMO_SESSION_PLAYFAB_ID ? 1 : 0,
  );

  return (
    <div className="space-y-2">
      {errorId && (
        <div className="rounded-lg bg-haze-500/10 px-3 py-2 text-[13px] text-haze-400">
          {errorMessage}
        </div>
      )}
      <div className="max-h-[560px] overflow-auto">
        <table className="w-full border-collapse text-[13px]">
          <thead>
            <tr>
              {['Last Seen', 'Name', 'Player ID', 'Status', 'Pro', ''].map((h) => (
                <th key={h} className="border-b border-white/10 pb-2 pr-2 text-left text-[10.5px] font-medium uppercase tracking-wider text-muted-foreground">
                  {h}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {sortedRows.map((row) => (
              <tr key={row.playfab_id}>
                <td className="border-b border-white/10 py-2.5 pr-2 font-mono text-[12.5px] last:border-b-0" title={row.last_login_at}>
                  {timeAgo(row.last_login_at)}
                </td>
                <td className="border-b border-white/10 py-2.5 pr-2">
                  {row.playfab_id === DEMO_SESSION_PLAYFAB_ID && !row.display_name ? (
                    <div className="text-muted-foreground">Demo account</div>
                  ) : (
                    <div className="text-foreground">{row.display_name ?? 'N/A'}</div>
                  )}
                  {row.aka.length > 0 && (
                    <div className="text-[11px] text-muted-foreground">aka: {row.aka.join(', ')}</div>
                  )}
                </td>
                <td className="border-b border-white/10 py-2.5 pr-2 font-mono text-[12px] text-muted-foreground" title={row.playfab_id}>
                  {truncateId(row.playfab_id)}
                </td>
                <td className="border-b border-white/10 py-2.5 pr-2">
                  <div className="flex flex-wrap gap-1">
                    {row.is_owner && (
                      <span className="rounded-[5px] bg-white/5 px-2 py-0.5 text-[10.5px] font-semibold uppercase tracking-wider text-muted-foreground">
                        Owner
                      </span>
                    )}
                    {row.is_admin && (
                      <span className="rounded-[5px] bg-violet-500/15 px-2 py-0.5 text-[10.5px] font-semibold uppercase tracking-wider text-violet-500">
                        Admin
                      </span>
                    )}
                    {row.has_secret_access && (
                      <span className="rounded-[5px] bg-pearl-500/15 px-2 py-0.5 text-[10.5px] font-semibold uppercase tracking-wider text-pearl-500">
                        Secret
                      </span>
                    )}
                    {row.has_stock_access && (
                      <span className="rounded-[5px] bg-ember-500/15 px-2 py-0.5 text-[10.5px] font-semibold uppercase tracking-wider text-ember-500">
                        Stocks
                      </span>
                    )}
                    {row.has_gem_access && (
                      <span className="rounded-[5px] bg-azure-500/15 px-2 py-0.5 text-[10.5px] font-semibold uppercase tracking-wider text-azure-500">
                        Gems
                      </span>
                    )}
                  </div>
                </td>
                <td className="border-b border-white/10 py-2.5 pr-2">
                  <ProCell
                    account={row}
                    onChanged={() => queryClient.invalidateQueries({ queryKey: ['admin-users'] })}
                    onError={(msg) => {
                      setErrorId(msg ? row.playfab_id : null);
                      setErrorMessage(msg);
                    }}
                  />
                </td>
                <td className="border-b border-white/10 py-2.5 pr-2">
                  {!row.is_owner && (
                    <div className="flex flex-wrap gap-1.5">
                      <GrantToggle kind="admin" has={row.is_admin} noun="admin" grantVerb="Make" playfabId={row.playfab_id} saving={saving} onMutate={mutate} grantClass="bg-violet-500 text-background" />
                      <GrantToggle kind="secret" has={row.has_secret_access} noun="secret" playfabId={row.playfab_id} saving={saving} onMutate={mutate} grantClass="bg-pearl-500 text-obsidian-950" />
                      <GrantToggle kind="stock" has={row.has_stock_access} noun="stocks" playfabId={row.playfab_id} saving={saving} onMutate={mutate} grantClass="bg-ember-500 text-background" />
                      <GrantToggle kind="gem" has={row.has_gem_access} noun="gems" playfabId={row.playfab_id} saving={saving} onMutate={mutate} grantClass="bg-azure-500 text-background" />
                    </div>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}

function GrantToggle({
  kind, has, noun, grantVerb = 'Grant', grantClass, playfabId, saving, onMutate,
}: {
  kind: GrantKind;
  has: boolean;
  noun: string;
  grantVerb?: string;
  grantClass: string;
  playfabId: string;
  saving: { id: string; kind: GrantKind } | null;
  onMutate: (id: string, kind: GrantKind, action: 'grant' | 'revoke') => void;
}) {
  const busy = saving?.id === playfabId && saving?.kind === kind;
  return has ? (
    <button
      className="rounded-lg bg-obsidian-700/60 px-2.5 py-1 text-[11.5px] font-semibold text-muted-foreground hover:text-foreground disabled:opacity-50 disabled:cursor-not-allowed"
      onClick={() => onMutate(playfabId, kind, 'revoke')}
      type="button"
      disabled={saving !== null}
    >
      {busy ? 'Revoking…' : `Revoke ${noun}`}
    </button>
  ) : (
    <button
      className={`rounded-lg ${grantClass} px-2.5 py-1 text-[11.5px] font-semibold hover:opacity-90 disabled:opacity-50 disabled:cursor-not-allowed`}
      onClick={() => onMutate(playfabId, kind, 'grant')}
      type="button"
      disabled={saving !== null}
    >
      {busy ? 'Granting…' : `${grantVerb} ${noun}`}
    </button>
  );
}

function ProCell({
  account,
  onChanged,
  onError,
}: {
  account: RegisteredAccount;
  onChanged: () => void;
  onError: (message: string | null) => void;
}) {
  const [busy, setBusy] = useState(false);
  const [days, setDays] = useState('');
  if (account.is_owner) return <span className="text-dust-500">-</span>;

  function report(e: unknown) {
    const err = e as Error & { status?: number };
    onError(err.status === 403 ? 'Permission denied.' : 'Something went wrong. Try again.');
  }

  async function adjust(d: number) {
    if (!d) return;
    setBusy(true);
    onError(null);
    try { await api.adminAdjustPro(account.playfab_id, d); onChanged(); }
    catch (e) { report(e); }
    finally { setBusy(false); }
  }
  async function revoke() {
    setBusy(true);
    onError(null);
    try { await api.adminRevokePro(account.playfab_id); onChanged(); }
    catch (e) { report(e); }
    finally { setBusy(false); }
  }

  // A past pro_expires_at is an expired subscriber -- fall through to the same
  // Admin/Comped/Free chain the null case uses, don't render them as "Pro".
  const proUntil = account.pro_expires_at ? new Date(account.pro_expires_at) : null;
  const proActive = proUntil !== null && proUntil > new Date();

  return (
    <div className="flex flex-col gap-1 font-mono text-[11px]">
      <span className={proActive ? 'text-foreground' : 'text-dust-500'}>
        {proUntil && proActive
          ? `Pro until ${proUntil.toLocaleString()}`
          : account.is_admin ? 'Admin' : (account.has_stock_access || account.has_gem_access) ? 'Comped' : 'Free'}
      </span>
      {proUntil && proActive && (
        <span className="text-dust-500">{formatProRemaining(proUntil)}</span>
      )}
      <div className="flex flex-wrap items-center gap-1">
        {[1, 7, 30, -7].map((d) => (
          <button key={d} disabled={busy} className="rounded bg-white/5 px-1.5 py-0.5 hover:bg-white/10"
                  onClick={() => adjust(d)} type="button">
            {d > 0 ? `+${d}d` : `${d}d`}
          </button>
        ))}
        <input aria-label="days" className="w-14 rounded bg-white/5 px-1 py-0.5" inputMode="numeric"
               onChange={(e) => setDays(e.target.value)} value={days} />
        <button disabled={busy} className="rounded bg-white/5 px-1.5 py-0.5 hover:bg-white/10"
                onClick={() => { adjust(parseInt(days, 10) || 0); setDays(''); }} type="button">
          Apply
        </button>
        <button disabled={busy} className="rounded bg-white/5 px-1.5 py-0.5 text-haze-400 hover:bg-white/10"
                onClick={revoke} type="button">
          Revoke
        </button>
      </div>
    </div>
  );
}
