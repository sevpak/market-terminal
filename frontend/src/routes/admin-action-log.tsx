import { Navigate } from 'react-router-dom';
import { useQuery } from '@tanstack/react-query';
import { api } from '@/lib/api';
import { useDocumentTitle } from '@/lib/use-document-title';
import { useAuth } from '@/lib/use-auth';
import { timeAgo, truncateId } from '@/lib/format';
import { PageIntro } from '@/components/panels/page-intro';
import { Panel } from '@/components/panels/panel';
import { Reveal } from '@/components/reveal';
import type { ActionLogEntry } from '@/types/api';

/** Owner-only, same access pattern as AdminLogins -- a bug-fixing/error-
 * deciphering trail of mutating (POST/PUT/PATCH/DELETE) API calls, not a
 * general request log. */
export function AdminActionLog() {
  useDocumentTitle('Admin · Action Log');
  const { isOwner, isAdmin, isLoading } = useAuth();
  const actions = useQuery({ queryKey: ['admin-action-log'], queryFn: api.adminActionLog, enabled: isOwner });

  if (isLoading) return null;
  if (!isOwner) return <Navigate replace to={isAdmin ? '/admin/tracking' : '/'} />;

  return (
    <div>
      <PageIntro eyebrow="Admin" title="Action Log" />
      <Reveal>
        <Panel fullWidth seal={`${actions.data?.length ?? 0} shown`} title="Recent Actions">
          {actions.isError ? (
            <div className="py-5 text-center text-[13px] text-haze-400">
              Couldn't load the action log. Try refreshing, or sign in again if your session expired.
            </div>
          ) : actions.isLoading ? (
            <div className="py-5 text-center text-[13px] text-muted-foreground">loading…</div>
          ) : (
            <ActionLogTable rows={actions.data ?? []} />
          )}
        </Panel>
      </Reveal>
    </div>
  );
}

function ActionLogTable({ rows }: { rows: ActionLogEntry[] }) {
  if (!rows.length) {
    return <div className="py-5 text-center text-[13px] text-muted-foreground">no actions recorded yet</div>;
  }
  return (
    <div className="max-h-[560px] overflow-auto">
      <table className="w-full border-collapse text-[13px]">
        <thead>
          <tr>
            {['When', 'Method', 'Path', 'Status', 'Name', 'Player ID'].map((h) => (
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
                <span className="rounded-[5px] bg-white/5 px-2 py-0.5 text-[10.5px] font-semibold uppercase tracking-wider text-muted-foreground">
                  {row.method}
                </span>
                {row.is_owner && <span className="ml-1.5 text-[10.5px] text-muted-foreground">owner</span>}
              </td>
              <td className="border-b border-white/10 py-2.5 pr-2 font-mono text-[12px] text-foreground">{row.path}</td>
              <td
                className={`border-b border-white/10 py-2.5 pr-2 font-mono text-[12px] ${
                  row.status_code >= 400 ? 'font-semibold text-foreground' : 'text-muted-foreground'
                }`}
              >
                {row.status_code}
              </td>
              <td className="border-b border-white/10 py-2.5 pr-2">
                <div className="text-foreground">{row.display_name ?? 'N/A'}</div>
                {row.real_playfab_id && <div className="text-[11px] text-muted-foreground">via demo-view</div>}
              </td>
              <td className="border-b border-white/10 py-2.5 font-mono text-[12px] text-muted-foreground" title={row.playfab_id}>
                {truncateId(row.real_playfab_id ?? row.playfab_id)}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
