import { Navigate } from 'react-router-dom';
import { useQuery } from '@tanstack/react-query';
import { api } from '@/lib/api';
import { useDocumentTitle } from '@/lib/use-document-title';
import { useAuth } from '@/lib/use-auth';
import { timeAgo, truncateId } from '@/lib/format';
import { PageIntro } from '@/components/panels/page-intro';
import { Panel } from '@/components/panels/panel';
import { Reveal } from '@/components/reveal';
import type { LoginEvent } from '@/types/api';

/** Owner-only -- deliberately NOT extended to granted admins, unlike
 * /admin/tracking (see
 * the internal design notes). Guards
 * client-side on isOwner in addition to the API's own 403, so a non-owner
 * never sees a flash of an empty/erroring table before being redirected.
 * A granted admin redirects to /admin/tracking (somewhere they can
 * actually see) rather than all the way home. */
export function AdminLogins() {
  useDocumentTitle('Admin · Logins');
  const { isOwner, isAdmin, isLoading } = useAuth();
  const logins = useQuery({ queryKey: ['admin-logins'], queryFn: api.adminLogins, enabled: isOwner });

  if (isLoading) return null;
  if (!isOwner) return <Navigate replace to={isAdmin ? '/admin/tracking' : '/'} />;

  return (
    <div>
      <PageIntro eyebrow="Admin" title="Login Activity" />
      <Reveal>
        <Panel fullWidth seal={`${logins.data?.length ?? 0} shown`} title="Recent Logins">
          {logins.isError ? (
            <div className="py-5 text-center text-[13px] text-haze-400">
              Couldn't load login activity. Try refreshing, or sign in again if your session expired.
            </div>
          ) : logins.isLoading ? (
            <div className="py-5 text-center text-[13px] text-muted-foreground">loading…</div>
          ) : (
            <LoginEventsTable rows={logins.data ?? []} />
          )}
        </Panel>
      </Reveal>
    </div>
  );
}

function LoginEventsTable({ rows }: { rows: LoginEvent[] }) {
  if (!rows.length) {
    return <div className="py-5 text-center text-[13px] text-muted-foreground">no logins recorded yet</div>;
  }
  return (
    <div className="max-h-[560px] overflow-auto">
      <table className="w-full border-collapse text-[13px]">
        <thead>
          <tr>
            {['When', 'Method', 'Name', 'Player ID'].map((h) => (
              <th key={h} className="border-b border-white/10 pb-2 pr-2 text-left text-[10.5px] font-medium uppercase tracking-wider text-muted-foreground">
                {h}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((row, i) => (
            <tr key={`${row.playfab_id}-${row.created_at}-${i}`}>
              <td className="border-b border-white/10 py-2.5 pr-2 font-mono text-[12.5px] last:border-b-0" title={row.created_at}>
                {timeAgo(row.created_at)}
              </td>
              <td className="border-b border-white/10 py-2.5 pr-2">
                <span
                  className={`rounded-[5px] px-2 py-0.5 text-[10.5px] font-semibold uppercase tracking-wider ${
                    row.method === 'admin' ? 'bg-violet-500/15 text-violet-500' : 'bg-white/5 text-muted-foreground'
                  }`}
                >
                  {row.method === 'admin' ? 'Admin' : 'Transfer'}
                </span>
                {row.is_owner && <span className="ml-1.5 text-[10.5px] text-muted-foreground">owner</span>}
              </td>
              <td className="border-b border-white/10 py-2.5 pr-2">
                <div className="text-foreground">{row.display_name ?? 'N/A'}</div>
                {row.aka.length > 0 && (
                  <div className="text-[11px] text-muted-foreground">aka: {row.aka.join(', ')}</div>
                )}
              </td>
              <td className="border-b border-white/10 py-2.5 font-mono text-[12px] text-muted-foreground" title={row.playfab_id}>
                {truncateId(row.playfab_id)}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
