import { useLocation } from 'react-router-dom';
import { useSettingsThemeMode } from '@/lib/use-settings-theme-mode';
import { getActiveMode, MODES, type ModeDef } from '@/lib/modes';

/** Single source of truth for "which mode's theme applies to the current
 * page" -- `/settings` and `/about` have no `dashboardPath` prefix of their
 * own, so plain `getActiveMode(pathname)` always fell through to `MODES[0]`
 * (Obsidian/green) there regardless of which mode the user actually
 * came from. `header.tsx` already special-cased `/settings` inline;
 * `LogoSwitcher` and `AccountMenu` didn't, so the logo and the account icon
 * stayed green on every mode's Settings page (confirmed live, issue:
 * settings page theming). `useSettingsThemeMode` (despite its name) is
 * generic -- it just resolves the `from` query param -- so `/about` reuses
 * it the same way rather than needing its own hook; Footer's About link
 * (footer.tsx) sets `from` to the mode it was clicked from. Centralizing it
 * here means every future mode-colored piece gets both routes right
 * automatically instead of needing to remember this special case itself. */
export function useActiveMode(modes: ModeDef[] = MODES): ModeDef {
  const pathname = useLocation().pathname;
  const fromParamMode = useSettingsThemeMode();
  return pathname === '/settings' || pathname === '/about' ? fromParamMode : getActiveMode(pathname, modes);
}
