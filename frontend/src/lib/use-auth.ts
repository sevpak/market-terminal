import { useQuery, useQueryClient } from '@tanstack/react-query';
import { api } from '@/lib/api';

/** Thin React Query wrapper around /api/auth/me -- matches this app's
 * existing pattern of using the query cache itself as shared state rather
 * than a bespoke React Context (see dashboard.tsx/header.tsx for the same
 * useQuery-everywhere convention). refresh() invalidates the cached
 * ['auth-me'] query so every component reading useAuth() re-renders with
 * the new session state, e.g. right after a login modal confirms. */
export function useAuth() {
  const queryClient = useQueryClient();
  const { data, isLoading } = useQuery({ queryKey: ['auth-me'], queryFn: api.authMe });

  return {
    isLoggedIn: data?.logged_in ?? false,
    isOwner: data?.is_owner ?? false,
    isAdmin: data?.is_admin ?? false,
    hasStockAccess: data?.has_stock_access ?? false,
    hasGemAccess: data?.has_gem_access ?? false,
    hasSecretAccess: data?.has_secret_access ?? false,
    playFabId: data?.playfab_id ?? null,
    displayName: data?.display_name ?? null,
    isPro: data?.is_pro ?? false,
    proExpiresAt: data?.pro_expires_at ?? null,
    viewingAsDemo: data?.viewing_as_demo ?? false,
    canDemoView: data?.can_demo_view ?? false,
    isLoading,
    refresh: () => queryClient.invalidateQueries({ queryKey: ['auth-me'] }),
  };
}
