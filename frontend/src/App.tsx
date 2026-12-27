import { lazy, Suspense, type ElementType } from 'react';
import { Navigate, Route, Routes } from 'react-router-dom';
import { Layout } from '@/components/layout/layout';
import { RequireAuth } from '@/components/layout/require-auth';
import { RequireMarketAccess } from '@/components/layout/require-market-access';
import { RootRedirect } from '@/components/layout/root-redirect';
import { Dashboard } from '@/routes/dashboard';
import { UpgradePage } from '@/routes/upgrade';
const About = lazy(() => import('@/routes/about').then((m) => ({ default: m.About })));
const Settings = lazy(() => import('@/routes/settings').then((m) => ({ default: m.Settings })));
const Notifications = lazy(() => import('@/routes/notifications').then((m) => ({ default: m.Notifications })));
const TokenDetail = lazy(() => import('@/routes/token-detail').then((m) => ({ default: m.TokenDetail })));
const PlayerDetail = lazy(() => import('@/routes/player-detail').then((m) => ({ default: m.PlayerDetail })));
const Starred = lazy(() => import('@/routes/starred').then((m) => ({ default: m.Starred })));
const AdminLogins = lazy(() => import('@/routes/admin-logins').then((m) => ({ default: m.AdminLogins })));
const AdminActionLog = lazy(() => import('@/routes/admin-action-log').then((m) => ({ default: m.AdminActionLog })));
const AdminTracking = lazy(() => import('@/routes/admin-tracking').then((m) => ({ default: m.AdminTracking })));
const AdminUsers = lazy(() => import('@/routes/admin-users').then((m) => ({ default: m.AdminUsers })));
const AdminPlayerRenames = lazy(() => import('@/routes/admin-player-renames').then((m) => ({ default: m.AdminPlayerRenames })));
const AdminAnonymousTrades = lazy(() => import('@/routes/admin-anonymous-trades').then((m) => ({ default: m.AdminAnonymousTrades })));
const AdminPayments = lazy(() => import('@/routes/admin-payments').then((m) => ({ default: m.AdminPayments })));
const AdminExport = lazy(() => import('@/routes/admin-export').then((m) => ({ default: m.AdminExport })));
const StockOverview = lazy(() => import('@/routes/stock-overview').then((m) => ({ default: m.StockOverview })));
const ObsidianStructure = lazy(() => import('@/routes/obsidian-structure').then((m) => ({ default: m.ObsidianStructure })));
const ObsidianHealth = lazy(() => import('@/routes/obsidian-health').then((m) => ({ default: m.ObsidianHealth })));
const ObsidianTraders = lazy(() => import('@/routes/obsidian-traders').then((m) => ({ default: m.ObsidianTraders })));
const ObsidianSignals = lazy(() => import('@/routes/obsidian-signals').then((m) => ({ default: m.ObsidianSignals })));
const ObsidianNetwork = lazy(() => import('@/routes/obsidian-network').then((m) => ({ default: m.ObsidianNetwork })));
const StockStructure = lazy(() => import('@/routes/stock-structure').then((m) => ({ default: m.StockStructure })));
const StockHealth = lazy(() => import('@/routes/stock-health').then((m) => ({ default: m.StockHealth })));
const StockFlow = lazy(() => import('@/routes/stock-flow').then((m) => ({ default: m.StockFlow })));
const StockDetail = lazy(() => import('@/routes/stock-detail').then((m) => ({ default: m.StockDetail })));
const StockTraders = lazy(() => import('@/routes/stock-traders').then((m) => ({ default: m.StockTraders })));
const StockTraderDetail = lazy(() => import('@/routes/stock-trader-detail').then((m) => ({ default: m.StockTraderDetail })));
const GemOverview = lazy(() => import('@/routes/gem-overview').then((m) => ({ default: m.GemOverview })));
const GemStructure = lazy(() => import('@/routes/gem-structure').then((m) => ({ default: m.GemStructure })));
const GemDetail = lazy(() => import('@/routes/gem-detail').then((m) => ({ default: m.GemDetail })));
const NotFound = lazy(() => import('@/routes/not-found').then((m) => ({ default: m.NotFound })));

// Feed is the only route that touches MUI/@mui/x-date-pickers/@emotion (see
// date-range-filter.tsx) -- lazy-loading it lets Vite split that whole stack
// into its own chunk instead of shipping it on every visitor's first paint
// (see issue #128).
const Feed = lazy(() => import('@/routes/feed').then((m) => ({ default: m.Feed })));

// Same reasoning as Feed above -- shares FeedRangeFilter's MUI/@emotion
// chunk, so split it out of the main bundle the same way.
const StockFeed = lazy(() => import('@/routes/stock-feed').then((m) => ({ default: m.StockFeed })));

function RouteFallback() {
  return <div className="flex min-h-[40vh] items-center justify-center font-mono text-[12px] uppercase tracking-wider text-muted-foreground">loading…</div>;
}

function lazyRoute(Component: ElementType) {
  return <Suspense fallback={<RouteFallback />}><Component /></Suspense>;
}

export default function App() {
  return (
    <Routes>
      <Route element={<Layout />}>
        {/* Obsidian/crypto mode moved under /obsidian to match how Stock
            Terminal mode already lives under /stocks (issue #225) -- the
            bare "/" now just redirects to the Obsidian dashboard rather
            than being an unprefixed alias for it. */}
        <Route index element={<RootRedirect />} />
        {/* Everything below is data -- logged-out visitors are bounced to
            `/` (the landing page) by RequireAuth, and the API 401s them
            independently. `*` sits inside the guard too, so a logged-out
            deep link to a bad path lands on the landing page, not a 404. */}
        <Route element={<RequireAuth />}>
          <Route path="obsidian" element={<Dashboard />} />
          <Route path="obsidian/feed" element={lazyRoute(Feed)} />
          <Route path="obsidian/token/:ticker" element={lazyRoute(TokenDetail)} />
          <Route path="obsidian/player/:username" element={lazyRoute(PlayerDetail)} />
          <Route path="obsidian/structure" element={lazyRoute(ObsidianStructure)} />
          <Route path="obsidian/health" element={lazyRoute(ObsidianHealth)} />
          <Route path="obsidian/traders" element={lazyRoute(ObsidianTraders)} />
          <Route path="obsidian/signals" element={lazyRoute(ObsidianSignals)} />
          <Route path="obsidian/network" element={lazyRoute(ObsidianNetwork)} />
          <Route path="obsidian/starred" element={lazyRoute(Starred)} />
          <Route path="upgrade" element={<UpgradePage />} />
          <Route path="about" element={lazyRoute(About)} />
          <Route path="settings" element={lazyRoute(Settings)} />
          <Route path="notifications" element={lazyRoute(Notifications)} />
          <Route path="admin/logins" element={lazyRoute(AdminLogins)} />
          <Route path="admin/action-log" element={lazyRoute(AdminActionLog)} />
          <Route path="admin/tracking" element={lazyRoute(AdminTracking)} />
          <Route path="admin/users" element={lazyRoute(AdminUsers)} />
          <Route path="admin/player-renames" element={lazyRoute(AdminPlayerRenames)} />
          <Route path="admin/anonymous-trades" element={lazyRoute(AdminAnonymousTrades)} />
          <Route path="admin/payments" element={lazyRoute(AdminPayments)} />
          <Route path="admin/export" element={lazyRoute(AdminExport)} />
          <Route element={<RequireMarketAccess mode="stocks" />}>
            <Route path="stocks" element={lazyRoute(StockOverview)} />
            <Route path="stocks/structure" element={lazyRoute(StockStructure)} />
            <Route path="stocks/health" element={lazyRoute(StockHealth)} />
            <Route path="stocks/flow" element={lazyRoute(StockFlow)} />
            {/* Retired placeholder tab (was a "coming soon" stub); land stale links on the real AI Trading Desks list. */}
            <Route path="stocks/trader-impact" element={<Navigate replace to="/stocks/traders" />} />
            <Route path="stocks/:symbol" element={lazyRoute(StockDetail)} />
            <Route path="stocks/feed" element={lazyRoute(StockFeed)} />
            <Route path="stocks/traders" element={lazyRoute(StockTraders)} />
            <Route path="stocks/traders/:traderType" element={lazyRoute(StockTraderDetail)} />
          </Route>
          <Route element={<RequireMarketAccess mode="gems" />}>
            <Route path="gems" element={lazyRoute(GemOverview)} />
            <Route path="gems/structure" element={lazyRoute(GemStructure)} />
            <Route path="gems/:gemType" element={lazyRoute(GemDetail)} />
          </Route>
          <Route path="*" element={lazyRoute(NotFound)} />
        </Route>
      </Route>
    </Routes>
  );
}
