import { Navigate, Outlet } from 'react-router-dom';
import { useAuth } from '@/lib/use-auth';

/** Route guard around every data route. Logged-out visitors (including deep
 * links and unknown paths) get sent to `/`, where RootRedirect shows the
 * landing page. The backend enforces the same line independently -- every
 * /api/* call except /api/auth/* 401s without a session (see app.py's
 * _require_login_for_api) -- so this is UX, not the security boundary. */
export function RequireAuth() {
  const { isLoggedIn, isLoading } = useAuth();
  if (isLoading) return null;
  if (!isLoggedIn) return <Navigate replace to="/" />;
  return <Outlet />;
}
