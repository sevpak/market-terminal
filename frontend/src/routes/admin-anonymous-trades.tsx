import { useState } from 'react';
import { Navigate } from 'react-router-dom';
import { useQuery } from '@tanstack/react-query';
import { api } from '@/lib/api';
import { useDocumentTitle } from '@/lib/use-document-title';
import { useAuth } from '@/lib/use-auth';
import { fmt, timeAgo } from '@/lib/format';
import { PageIntro } from '@/components/panels/page-intro';
import { Panel } from '@/components/panels/panel';
import { EntityLink } from '@/components/panels/entity-link';
import { Reveal } from '@/components/reveal';
import type { AnonymousTradeRow } from '@/types/api';

const LIMIT = 50;

/** Reachable by the owner OR a granted admin (see
 * the internal design notes) -- unlike
 * most of this app's owner-gating (a UI-scoping choice, not a
 * confidentiality boundary, see docs/frontend-design-notes.md), this page's OUTPUT is
 * genuinely sensitive inference about real players; delegated admins are
 * now trusted with that inference too, same as /admin/tracking. Guards
 * client-side on isAdmin in addition to the API's own 403, so a
 * non-admin never sees a flash of an empty/erroring table before being
 * redirected. */
export function AdminAnonymousTrades() {
  useDocumentTitle('Admin · Anon Trades');
  const { isAdmin, isLoading } = useAuth();
  const [page, setPage] = useState(1);
  const trades = useQuery({
    queryKey: ['admin-anonymous-trades', page],
    queryFn: () => api.adminAnonymousTrades(page, LIMIT),
    enabled: isAdmin,
  });

  if (isLoading) return null;
  if (!isAdmin) return <Navigate replace to="/" />;

  const total = trades.data?.total ?? 0;
  const lastPage = Math.max(1, Math.ceil(total / LIMIT));

  return (
    <div>
      <PageIntro eyebrow="Admin" title="Anonymous Trades" />
      <Reveal className="mb-16 sm:mb-20">
        <Panel seal={`${total} total`} title="Likely Traders">
          {trades.isError ? (
            <div className="py-5 text-center text-[13px] text-haze-400">
              Couldn't load anonymous trades. Try refreshing.
            </div>
          ) : trades.isLoading ? (
            <div className="py-5 text-center text-[13px] text-muted-foreground">loading…</div>
          ) : (
            <AnonymousTradesTable rows={trades.data?.rows ?? []} />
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

const STATUS_LABEL: Record<Exclude<AnonymousTradeRow['status'], 'matched'>, string> = {
  ambiguous: 'ambiguous, multiple anon trades overlap',
  no_match: 'no match yet',
};

function AnonymousTradesTable({ rows }: { rows: AnonymousTradeRow[] }) {
  if (!rows.length) {
    return <div className="py-5 text-center text-[13px] text-muted-foreground">no anonymous trades yet</div>;
  }

  return (
    <div className="max-h-[560px] overflow-auto">
      <table className="w-full border-collapse text-[13px]">
        <thead>
          <tr>
            {['When', 'Side', 'Coin', 'Elix', 'Likely trader(s)'].map((h) => (
              <th
                key={h}
                className="border-b border-white/10 pb-2 pr-2 text-left text-[10.5px] font-medium uppercase tracking-wider text-muted-foreground"
              >
                {h}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((row, i) => (
            <tr key={`${row.at}-${row.ticker}-${i}`}>
              <td
                className="border-b border-white/10 py-2.5 pr-2 font-mono text-[12.5px] last:border-b-0"
                title={row.at}
              >
                {timeAgo(row.at)}
              </td>
              <td
                className={`border-b border-white/10 py-2.5 pr-2 font-mono text-[12.5px] ${
                  row.side === 'buy' ? 'text-violet-500' : 'text-haze-400'
                }`}
              >
                {row.side}
              </td>
              <td className="border-b border-white/10 py-2.5 pr-2">
                <EntityLink accent="violet" to={`/obsidian/token/${encodeURIComponent(row.ticker)}`}>{row.ticker}</EntityLink>
              </td>
              <td className="border-b border-white/10 py-2.5 pr-2 font-mono text-[12.5px]">
                {fmt(row.elix_amount)}
              </td>
              <td className="border-b border-white/10 py-2.5 pr-2">
                {row.status === 'matched' ? (
                  <div className="flex flex-col gap-0.5">
                    {row.candidates.map((c) => (
                      <span className="font-mono text-[12px]" key={c.username}>
                        <EntityLink accent="violet" to={`/obsidian/player/${encodeURIComponent(c.username)}`}>{c.username}</EntityLink>{' '}
                        <span className="text-muted-foreground">{c.confidence_pct.toFixed(1)}%</span>
                      </span>
                    ))}
                  </div>
                ) : (
                  <span className="text-[12px] text-muted-foreground">{STATUS_LABEL[row.status]}</span>
                )}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
