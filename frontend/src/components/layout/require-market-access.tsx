import { Navigate, Outlet } from 'react-router-dom';
import { useAuth } from '@/lib/use-auth';
import { UpgradePage } from '@/routes/upgrade';

/** Gates the Stocks/Gems route groups on the per-mode access flag, not
 * `isPro` -- a legacy-comped account has grant-table access without an
 * active Pro subscription. Renders UpgradePage in place (same URL) rather
 * than redirecting. */
export function RequireMarketAccess({ mode }: { mode: 'stocks' | 'gems' }) {
  const { isLoggedIn, hasStockAccess, hasGemAccess, isLoading } = useAuth();
  const allowed = mode === 'stocks' ? hasStockAccess : hasGemAccess;
  if (isLoading) return null;
  if (!isLoggedIn) return <Navigate replace to="/" />;
  if (!allowed) return <UpgradePage />;
  return <Outlet />;
}
