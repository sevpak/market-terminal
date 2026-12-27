import { Navigate } from 'react-router-dom';
import { Landing } from '@/routes/landing';
import { useAuth } from '@/lib/use-auth';
import { useSettings } from '@/lib/use-settings';
import { getVisibleModes, resolveSettingsThemeMode } from '@/lib/modes';

/** What `/` renders. Logged out: the Landing page (the only route a
 * logged-out visitor can see -- RequireAuth bounces every other one here).
 * Logged in: redirect to the saved default_mode's dashboard if it's still
 * visible to them, else /obsidian. Reuses resolveSettingsThemeMode
 * (modes.ts) with no `from` param -- same "is this mode still actually
 * visible" guard the Settings page and LoadingIntro both apply, so a
 * revoked access grant never strands anyone on a redirect target they
 * can't see. */
export function RootRedirect() {
  const { isLoggedIn, isAdmin, hasStockAccess, hasGemAccess, hasSecretAccess, isOwner, isLoading } = useAuth();
  const { defaultMode, isLoading: settingsLoading } = useSettings();

  if (isLoading || (isLoggedIn && settingsLoading)) return null;

  if (!isLoggedIn) return <Landing />;

  if (!defaultMode) return <Navigate replace to="/obsidian" />;

  const visibleModes = getVisibleModes(isAdmin, hasSecretAccess, hasStockAccess, hasGemAccess, isOwner);
  const target = resolveSettingsThemeMode(null, defaultMode, visibleModes);
  return <Navigate replace to={target.dashboardPath} />;
}
