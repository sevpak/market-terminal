import { useQuery, useQueryClient } from '@tanstack/react-query';
import { api } from '@/lib/api';
import { useAuth } from '@/lib/use-auth';
import { DEFAULT_ENABLED_TIMEFRAMES, resolveTimeframe, type TimeframeKey } from '@/lib/timeframe';

/** Thin React Query wrapper around /api/settings, mirroring use-auth.ts's
 * pattern -- the query cache itself is the shared state. Disabled while
 * logged out (the endpoint 401s), matching how the settings values don't
 * exist for an anonymous session. */
export function useSettings() {
  const { isLoggedIn } = useAuth();
  const queryClient = useQueryClient();
  const { data, isLoading } = useQuery({ queryKey: ['settings'], queryFn: api.getSettings, enabled: isLoggedIn });

  return {
    defaultMode: data?.default_mode ?? null,
    defaultChartTimeframe: data?.default_chart_timeframe ?? null,
    // Off by default (unset -> false), unlike the other two fields (unset
    // -> null, no fallback) -- event markers are a discoverable extra, not
    // something every chart should show until a user opts in.
    showEventMarkers: data?.show_event_markers ?? false,
    // The query is disabled while logged out, so `data` is undefined for an
    // anonymous visitor and they get the default seven -- the "identical to
    // today for anyone who never opens Settings" guarantee falls straight
    // out of the existing hook shape.
    enabledTimeframes: (data?.enabled_chart_timeframes ?? DEFAULT_ENABLED_TIMEFRAMES) as TimeframeKey[],
    isLoading,
    refresh: () => queryClient.invalidateQueries({ queryKey: ['settings'] }),
  };
}

/** The account's effective starting timeframe for a chart: their saved
 * default when it is still in their enabled set, otherwise `fallback`,
 * otherwise the first enabled window. Every route used to inline the same
 * `(defaultChartTimeframe as TimeframeKey) ?? '7D'` cast twice; this is now
 * the single place that rule lives. */
export function useDefaultTimeframe(fallback: TimeframeKey = '7D'): TimeframeKey {
  const { defaultChartTimeframe, enabledTimeframes } = useSettings();
  return resolveTimeframe(defaultChartTimeframe, enabledTimeframes, fallback);
}
