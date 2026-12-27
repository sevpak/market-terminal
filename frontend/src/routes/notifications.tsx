import { useState } from 'react';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { api } from '@/lib/api';
import { useDocumentTitle } from '@/lib/use-document-title';
import { useAuth } from '@/lib/use-auth';
import { timeAgo } from '@/lib/format';
import { NOTIFICATION_ICONS, DefaultNotificationIcon } from '@/lib/notifications';
import { PageIntro } from '@/components/panels/page-intro';
import { Panel } from '@/components/panels/panel';
import { Reveal } from '@/components/reveal';
import type { Notification } from '@/types/api';

const LIMIT = 20;

/** Full paginated history behind the account-menu dropdown's "View all"
 * link -- the dropdown only ever shows the 5 most recent, so this is the
 * only place to see anything older. Same (rows, total)/pager pattern as
 * admin-anonymous-trades.tsx. */
export function Notifications() {
  useDocumentTitle('Notifications');
  const { isLoggedIn, playFabId } = useAuth();
  const queryClient = useQueryClient();
  const [page, setPage] = useState(1);
  const notifs = useQuery({
    queryKey: ['notifications-all', playFabId, page],
    queryFn: () => api.notificationsAll(page, LIMIT),
    enabled: isLoggedIn,
  });

  async function handleClick(n: Notification) {
    if (!n.read_at) {
      await api.markNotificationRead(n.id);
      queryClient.invalidateQueries({ queryKey: ['notifications-all'] });
      queryClient.invalidateQueries({ queryKey: ['notifications'] });
    }
  }

  const total = notifs.data?.total ?? 0;
  const lastPage = Math.max(1, Math.ceil(total / LIMIT));
  const rows = notifs.data?.rows ?? [];

  return (
    <div>
      <PageIntro eyebrow="Account" title="Notifications" />
      <Reveal className="mb-16 sm:mb-20">
        <Panel seal={`${total} total`} title="All Notifications">
          {notifs.isError ? (
            <div className="py-5 text-center text-[13px] text-muted-foreground">
              Couldn't load notifications. Try refreshing.
            </div>
          ) : notifs.isLoading ? (
            <div className="py-5 text-center text-[13px] text-muted-foreground">loading…</div>
          ) : rows.length === 0 ? (
            <div className="py-5 text-center text-[13px] text-muted-foreground">no notifications yet</div>
          ) : (
            <div className="flex flex-col gap-1.5">
              {rows.map((n) => {
                const Icon = NOTIFICATION_ICONS[n.type] ?? DefaultNotificationIcon;
                return (
                  <button
                    className="flex items-start gap-2.5 rounded-lg px-2 py-2 text-left hover:bg-obsidian-700/60"
                    key={n.id}
                    onClick={() => handleClick(n)}
                    type="button"
                  >
                    <Icon
                      aria-hidden
                      className={`mt-0.5 h-4 w-4 shrink-0 ${n.read_at ? 'text-muted-foreground' : 'text-primary'}`}
                    />
                    <span className="flex-1 text-[13px] text-foreground">
                      {n.message}
                      <span className="ml-2 text-[11px] text-muted-foreground">{timeAgo(n.created_at)}</span>
                    </span>
                  </button>
                );
              })}
            </div>
          )}

          <div className="mt-4 flex items-center justify-center gap-4">
            <button
              className="rounded-lg border border-white/10 bg-secondary px-3 py-1.5 font-mono text-xs text-foreground disabled:cursor-default disabled:opacity-40"
              disabled={page <= 1}
              onClick={() => setPage((p) => p - 1)}
              type="button"
            >
              ← Prev
            </button>
            <span className="font-mono text-xs text-muted-foreground">
              page {page} of {lastPage}
            </span>
            <button
              className="rounded-lg border border-white/10 bg-secondary px-3 py-1.5 font-mono text-xs text-foreground disabled:cursor-default disabled:opacity-40"
              disabled={page >= lastPage}
              onClick={() => setPage((p) => p + 1)}
              type="button"
            >
              Next →
            </button>
          </div>
        </Panel>
      </Reveal>
    </div>
  );
}
