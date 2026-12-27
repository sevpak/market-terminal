import { Coins } from 'lucide-react';
import type { ComponentType } from 'react';
import { BarsMark, GemMark, KeyedFacetMark, NestedFacetMark } from '@/components/marks';

export interface ModeDef {
  key: string;
  /** Full descriptive name -- used for aria-labels, not shown as UI copy. */
  label: string;
  /** One word shown next to the icon in the switcher pill row (issue #224). */
  shortLabel: string;
  dashboardPath: string;
  /** Label for the shelf's first tab (the one that links to `dashboardPath`)
   * when it isn't really an "Overview"/"Dashboard" page -- Admin/Owner's
   * first tabs are ordinary pages (Tracking, Logins) that predate this
   * shelf mechanism. Omit for every mode whose dashboardPath genuinely is
   * an overview page; header.tsx falls back to "Dashboard"/"Dash" then. */
  dashboardLabel?: string;
  icon: ComponentType<{ className?: string }>;
  accentVar: '--accent-obsidian' | '--ember-500' | '--violet-500' | '--azure-500' | '--pearl-500' | '--gold-500';
  /** Legacy full-admin gate used by the Admin/Owner modes. */
  adminOnly: boolean;
  /** Data-mode access is separate from the Admin mode and its management tools. */
  requiresStockAccess?: boolean;
  requiresGemAccess?: boolean;
  /** Gated independently of adminOnly -- a mode can require secret access
   * without requiring admin, and vice versa (currently only Secret Access
   * itself uses this). See the internal design notes. */
  requiresSecretAccess?: boolean;
  /** Owner mode only: hidden from a delegated (non-owner) admin, who only
   * ever sees the Admin pill (adminOnly alone isn't enough to tell the two
   * apart -- both are adminOnly). */
  requiresOwner?: boolean;
  /** Path to this mode's own trade/activity feed page, if it has one.
   * Omit for a mode with no feed (Admin, Gem Market) -- header.tsx hides
   * the Feed nav-pill link entirely when the active mode's feedPath is
   * unset. */
  feedPath?: string;
  /** This mode's own landing-page tabs (Stock Terminal's Structure/Flow/
   * Health, Gem Market's Structure), folded into the header's nav pill at
   * every width alongside Dashboard/Feed (issue: "combine the dashboard nav
   * bar and the structure tabs into the nav pill on top"). No `Overview`
   * entry here -- Dashboard's own link already points at that route, so its
   * pill item lights up there too; a separate Overview item would be a
   * redundant second way to say the same thing. The standalone mobile
   * StockTabBar/GemTabBar/SecretTabBar components (which did carry their
   * own separate Overview/Dashboard entry) are retired -- they used to
   * render as a second floating pill directly under this same shelf on
   * narrow screens, which read as two competing navs rather than the redesign's one continuous vessel. */
  /** `badge` opts a tab into a live count pill after its label -- see
   * `header.tsx`: 'stocks-health' (the Health tab's breach count). A new one needs
   * its own fetch there. */
  subTabs?: { label: string; path: string; badge?: 'stocks-health' }[];
}

export const MODES: ModeDef[] = [
  {
    key: 'obsidian',
    label: 'Obsidian Explorer',
    shortLabel: 'Obsidian',
    dashboardPath: '/obsidian',
    icon: Coins,
    accentVar: '--accent-obsidian',
    adminOnly: false,
    feedPath: '/obsidian/feed',
    subTabs: [
      { label: 'Structure', path: '/obsidian/structure' },
      { label: 'Health', path: '/obsidian/health' },
      { label: 'Traders', path: '/obsidian/traders' },
      { label: 'Signals', path: '/obsidian/signals' },
      { label: 'Network', path: '/obsidian/network' },
      { label: 'Starred', path: '/obsidian/starred' },
    ],
  },
  {
    key: 'stocks',
    label: 'Stock Terminal',
    shortLabel: 'Stocks',
    dashboardPath: '/stocks',
    icon: BarsMark,
    accentVar: '--ember-500',
    adminOnly: false,
    requiresStockAccess: true,
    feedPath: '/stocks/feed',
    subTabs: [
      { label: 'Structure', path: '/stocks/structure' },
      { label: 'Flow', path: '/stocks/flow' },
      { label: 'Health', path: '/stocks/health', badge: 'stocks-health' },
    ],
  },
  {
    key: 'gems',
    label: 'Gem Market',
    shortLabel: 'Gems',
    dashboardPath: '/gems',
    icon: GemMark,
    accentVar: '--azure-500',
    adminOnly: false,
    requiresGemAccess: true,
    // No feedPath -- investigated, no gem trade feed exists publicly (see
    // the internal design notes).
    // Gem type casing ("Diamond"/"Emerald"/"Sapphire") must match db.py's
    // own gem_type values exactly -- gem-detail.tsx passes this path segment
    // straight through to the API as `gemType`, unlike the static
    // lowercase `/gems/structure` route above it.
    subTabs: [
      { label: 'Structure', path: '/gems/structure' },
      // 3-letter ticker-style labels, matching the stock ticker convention
      // elsewhere on the site -- the path itself still uses the gem's real
      // name (see this array's own comment above), only the tab's display
      // text is abbreviated.
      { label: 'DIA', path: '/gems/Diamond' },
      { label: 'EMR', path: '/gems/Emerald' },
      { label: 'SAP', path: '/gems/Sapphire' },
    ],
  },

  // Bottom-most options in the switcher (issue #226) -- listed last here
  // since the pill row renders modes in MODES order. Split into two
  // separate pills (delegated-admin-safe tabs vs. owner-only tabs), same
  // split AdminTabs (admin-tabs.tsx) already drew as an in-page Admin/Owner
  // sub-group pair (#494) -- promoted here to the header's own nav-pill
  // mechanism so it works exactly like every other mode's Dashboard/Feed/
  // subTabs shelf, and the old in-page tab component is retired (same
  // precedent as Stock/Gem/Secret's old standalone mobile tab bars, per
  // subTabs' own comment above).
  {
    key: 'admin',
    label: 'Admin',
    shortLabel: 'Admin',
    dashboardPath: '/admin/tracking',
    dashboardLabel: 'Tracking',
    icon: KeyedFacetMark,
    accentVar: '--violet-500',
    adminOnly: true,
    subTabs: [
      { label: 'Anon Trades', path: '/admin/anonymous-trades' },
      { label: 'Export', path: '/admin/export' },
    ],
  },
  {
    key: 'owner',
    label: 'Owner',
    shortLabel: 'Owner',
    dashboardPath: '/admin/logins',
    dashboardLabel: 'Logins',
    icon: NestedFacetMark,
    accentVar: '--gold-500',
    adminOnly: true,
    requiresOwner: true,
    subTabs: [
      { label: 'Users', path: '/admin/users' },
      { label: 'Renames', path: '/admin/player-renames' },
      { label: 'Payments', path: '/admin/payments' },
      { label: 'Action Log', path: '/admin/action-log' },
    ],
  },
];

export function getVisibleModes(
  isAdmin: boolean,
  hasSecretAccess: boolean,
  // Stocks/Gems are hidden entirely (not just locked) from any session
  // without the owner-granted flag -- they're off by default post-launch,
  // even for Pro. See docs/frontend-design-notes.md "Data, auth, and operations invariants".
  hasStockAccess = false,
  hasGemAccess = false,
  isOwner = false,
): ModeDef[] {
  return MODES.filter(
    (mode) =>
      (!mode.adminOnly || isAdmin) &&
      (!mode.requiresSecretAccess || hasSecretAccess) &&
      (!mode.requiresStockAccess || hasStockAccess) &&
      (!mode.requiresGemAccess || hasGemAccess) &&
      (!mode.requiresOwner || isOwner),
  );
}

/** Every path this mode's own nav-pill entry covers -- its dashboard, feed,
 * and sub-tab pages -- longest first so a more specific mode (Owner's
 * `/admin/logins`) wins over a broader one that shares the same `/admin`
 * ancestor (Admin's own `/admin/tracking`). Plain dashboardPath-prefix
 * matching was enough while every mode's subTabs lived under its own
 * dashboardPath (e.g. `/stocks/structure` under `/stocks`); Admin and Owner
 * broke that invariant by splitting one `/admin` tree into two sibling
 * modes, neither of whose own pages is a prefix of the other's. */
function modeOwnPaths(mode: ModeDef): string[] {
  const paths = [mode.dashboardPath, ...(mode.subTabs?.map((tab) => tab.path) ?? [])];
  if (mode.feedPath) paths.push(mode.feedPath);
  return paths;
}

/** Longest-own-path-prefix match wins (see `modeOwnPaths`). Paths outside
 * every mode's own paths (`/about`) fall back to `MODES[0]` (Obsidian). */
export function getActiveMode(pathname: string, modes: ModeDef[] = MODES): ModeDef {
  const candidates = modes.flatMap((mode) => modeOwnPaths(mode).map((path) => ({ mode, path })));
  const sorted = candidates.sort((a, b) => b.path.length - a.path.length);
  return sorted.find(({ path }) => pathname.startsWith(path))?.mode ?? MODES[0];
}

/** Resolves which mode's theme the /settings page (and anything reacting to
 * being on it -- Layout's background glow, Header's Dashboard link) should
 * use: the `from` query param if it names a mode in `visibleModes`, else
 * `savedDefaultMode` if it's in `visibleModes`, else Obsidian. Pure so it's
 * independently testable; `useSettingsThemeMode` (use-settings-theme-mode.ts)
 * is the hook wrapper every UI piece actually calls, so they can never
 * resolve to different modes. */
export function resolveSettingsThemeMode(
  fromParam: string | null,
  savedDefaultMode: string | null,
  visibleModes: ModeDef[],
): ModeDef {
  const byKey = (key: string | null) => (key ? visibleModes.find((m) => m.key === key) : undefined);
  return byKey(fromParam) ?? byKey(savedDefaultMode) ?? MODES[0];
}
