import { useLocation } from 'react-router-dom';
import { useAuth } from '@/lib/use-auth';
import { useSettings } from '@/lib/use-settings';
import { getVisibleModes, resolveSettingsThemeMode, type ModeDef } from '@/lib/modes';

/** Hook wrapper around resolveSettingsThemeMode (modes.ts) -- reads the
 * current `from` query param plus the logged-in user's saved default mode
 * and resolves both against the full set of modes visible to this session
 * (including Admin, since /settings can be reached from Admin mode's own
 * gear icon). Safe to call on every route: it only matters on /settings,
 * callers there are responsible for checking pathname themselves. */
export function useSettingsThemeMode(): ModeDef {
  const { isAdmin, isOwner, hasStockAccess, hasGemAccess, hasSecretAccess } = useAuth();
  const { defaultMode } = useSettings();
  const { search } = useLocation();
  const fromParam = new URLSearchParams(search).get('from');
  const visibleModes = getVisibleModes(isAdmin, hasSecretAccess, hasStockAccess, hasGemAccess, isOwner);
  return resolveSettingsThemeMode(fromParam, defaultMode, visibleModes);
}
