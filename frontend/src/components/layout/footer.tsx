import { Link } from 'react-router-dom';
import { useQuery } from '@tanstack/react-query';
import { api, LIVE_REFETCH_MS } from '@/lib/api';
import { ShimmeringText } from '@/components/shimmering-text';
import { useActiveMode } from '@/lib/use-active-mode';
import { useAuth } from '@/lib/use-auth';

const dateFmt = new Intl.DateTimeFormat('en-US', { month: 'short', day: 'numeric', year: 'numeric' });

/** Site-wide "data collected since" note, plus the live-poll status
 * readout (moved here from Header -- see that component's comment) --
 * clarifies that this project's own collection start date is not the
 * same thing as when the game's market went live. `staleTime: Infinity`
 * on the meta query since that value only grows monotonically further
 * into the past on any given deploy and never needs to be refetched
 * mid-session; the status query keeps its own `LIVE_REFETCH_MS` polling,
 * unchanged from its prior life in Header.
 *
 * The "N snapshots" count is mode-aware (issue #309): Obsidian mode reads
 * the public /api/status count (the `snapshots` table); Stocks/Gems mode
 * read their own authenticated /api/admin/{stocks,gems}/status count
 * instead, since those economies poll into entirely separate tables
 * (stock_prices/gem_prices) on their own cadence -- showing the Obsidian
 * count while looking at the Stock/Gem Terminal was meaningless. Admin
 * and Secret Access modes aren't data-collection modes of their own, so
 * they fall back to the Obsidian count, same as before. */
export function Footer() {
  const { isLoggedIn } = useAuth();
  const activeMode = useActiveMode();
  const { data: meta } = useQuery({ queryKey: ['meta'], queryFn: api.meta, staleTime: Infinity });
  const { data: obsidianStatus, isError: obsidianError } = useQuery({
    queryKey: ['status'],
    queryFn: api.status,
    refetchInterval: LIVE_REFETCH_MS,
  });
  const { data: stocksStatus, isError: stocksError } = useQuery({
    queryKey: ['admin-stocks-status'],
    queryFn: api.adminStocksStatus,
    refetchInterval: LIVE_REFETCH_MS,
    enabled: isLoggedIn && activeMode.key === 'stocks',
  });
  const { data: gemsStatus, isError: gemsError } = useQuery({
    queryKey: ['admin-gems-status'],
    queryFn: api.adminGemsStatus,
    refetchInterval: LIVE_REFETCH_MS,
    enabled: isLoggedIn && activeMode.key === 'gems',
  });

  const snapshotsCollected =
    activeMode.key === 'stocks' ? stocksStatus?.snapshots_collected
    : activeMode.key === 'gems' ? gemsStatus?.snapshots_collected
    : obsidianStatus?.snapshots_collected;
  const isError =
    activeMode.key === 'stocks' ? stocksError
    : activeMode.key === 'gems' ? gemsError
    : obsidianError;
  const hasLoaded = activeMode.key === 'stocks' ? !!stocksStatus : activeMode.key === 'gems' ? !!gemsStatus : !!obsidianStatus?.latest;

  const pending = !isError && !hasLoaded;
  const statusColor = isError ? 'bg-haze-400' : hasLoaded ? 'bg-primary' : 'bg-haze-400';
  const statusText = isError ? 'connection lost' : hasLoaded ? `${snapshotsCollected} snapshots` : 'connecting…';

  return (
    <footer className="flex flex-col items-center gap-1.5 pb-6 pt-2 text-center text-[11px] text-muted-foreground">
      {meta?.data_since && <div>Data collected since {dateFmt.format(new Date(meta.data_since))}</div>}
      <div>Please be patient as data load times may vary.</div>
      <div className="flex items-center gap-2 font-mono" aria-atomic="true" aria-live="polite">
        <span className={`h-[6px] w-[6px] shrink-0 rounded-full ${statusColor} shadow-[0_0_6px_currentColor]`} />
        {pending ? <ShimmeringText duration={1.1} text={statusText} /> : <span className="truncate">{statusText}</span>}
      </div>
      {/* About's only entry point now -- moved out of the nav pill so it
          reads as a separate, tucked-away page rather than a peer of
          Dashboard/Feed (issue #232). Same quiet register as the rows
          above it, not a nav item. `from` carries the mode you clicked it
          from through to About's theme (use-active-mode.ts), the same
          pattern Settings already uses -- otherwise About always fell back
          to Obsidian/green regardless of which mode you were browsing. */}
      <Link
        className="underline decoration-white/20 underline-offset-2 hover:text-foreground"
        to={`/about?from=${activeMode.key}`}
      >
        About
      </Link>
    </footer>
  );
}
