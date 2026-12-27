import { useQuery, useQueryClient, useMutation } from '@tanstack/react-query';
import { api, LIVE_REFETCH_MS } from '@/lib/api';
import { useAuth } from '@/lib/use-auth';
import { useDocumentTitle } from '@/lib/use-document-title';
import { PageIntro } from '@/components/panels/page-intro';
import { ProLock } from '@/components/panels/pro-lock';
import { Panel } from '@/components/panels/panel';
import { Reveal } from '@/components/reveal';
import { TokenStarredCard } from '@/components/panels/token-starred-card';
import { PlayerStarredCard } from '@/components/panels/player-starred-card';

/** Pro-only personal dashboard for starred tokens/players -- see
 * the internal design notes. Uses
 * PageIntro rather than InstrumentHero: unlike every other Obsidian page,
 * there's no single aggregate value this page should headline. */
export function Starred() {
  useDocumentTitle('Starred');
  const { isPro } = useAuth();
  const queryClient = useQueryClient();
  const dashboard = useQuery({
    queryKey: ['starred-dashboard'],
    queryFn: api.starredDashboard,
    enabled: isPro,
    refetchInterval: LIVE_REFETCH_MS,
  });
  const unstar = useMutation({
    mutationFn: (args: { kind: 'token' | 'player'; ref: string }) => api.unstarEntity(args.kind, args.ref),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['starred-dashboard'] });
      queryClient.invalidateQueries({ queryKey: ['starred'] });
    },
  });

  const content = (
    <div>
      <Reveal>
        <PageIntro eyebrow="Obsidian · Pro" title="Starred" />
      </Reveal>

      <Reveal className="section" delay={0.07}>
        <Panel fullWidth title="Tokens">
          <div className="grid grid-cols-1 gap-6 lg:grid-cols-2">
            {!isPro ? null : dashboard.isLoading ? (
              <div className="py-5 text-center text-[13px] text-muted-foreground col-span-full">loading…</div>
            ) : dashboard.isError ? (
              <div className="py-5 text-center text-[13px] text-muted-foreground col-span-full">couldn't load starred tokens, try refreshing</div>
            ) : dashboard.data && dashboard.data.tokens.length > 0 ? (
              [...dashboard.data.tokens]
                .sort((a, b) => (b.pct_change_1d ?? -Infinity) - (a.pct_change_1d ?? -Infinity))
                .map((row, i) => (
                  <TokenStarredCard
                    key={row.ticker}
                    onUnstar={() => unstar.mutate({ kind: 'token', ref: row.ticker })}
                    rank={i + 1}
                    row={row}
                    total={dashboard.data.tokens.length}
                  />
                ))
            ) : (
              <div className="py-5 text-center text-[13px] text-muted-foreground col-span-full">
                No tokens starred yet. Star one from its detail page.
              </div>
            )}
          </div>
        </Panel>
      </Reveal>

      <Reveal className="section" delay={0.14}>
        <Panel fullWidth title="Players">
          <div className="grid grid-cols-1 gap-6 lg:grid-cols-2">
            {!isPro ? null : dashboard.isLoading ? (
              <div className="py-5 text-center text-[13px] text-muted-foreground col-span-full">loading…</div>
            ) : dashboard.isError ? (
              <div className="py-5 text-center text-[13px] text-muted-foreground col-span-full">couldn't load starred players, try refreshing</div>
            ) : dashboard.data && dashboard.data.players.length > 0 ? (
              dashboard.data.players.map((row) => (
                <PlayerStarredCard
                  key={row.username}
                  onUnstar={() => unstar.mutate({ kind: 'player', ref: row.username })}
                  row={row}
                />
              ))
            ) : (
              <div className="py-5 text-center text-[13px] text-muted-foreground col-span-full">
                No players starred yet. Star one from their detail page.
              </div>
            )}
          </div>
        </Panel>
      </Reveal>
    </div>
  );

  return isPro ? content : <ProLock>{content}</ProLock>;
}
