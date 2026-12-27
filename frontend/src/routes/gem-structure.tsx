import { useQuery } from '@tanstack/react-query';
import { GemStructurePanels } from '@/components/charts/gem-structure-panels';
import { PageIntro } from '@/components/panels/page-intro';
import { api } from '@/lib/api';
import { useAuth } from '@/lib/use-auth';
import { useDocumentTitle } from '@/lib/use-document-title';

/** Structure tab for the Gem Market: server-aggregated premium, exit-cost,
 * co-movement, condition, drift, and weekday metrics with a slow refresh
 * cadence because the underlying windows need time to mature. */
export function GemStructure() {
  useDocumentTitle('Gem Market · Structure');
  const { hasGemAccess, isLoading: authLoading } = useAuth();
  const structure = useQuery({
    queryKey: ['admin-gems-structure'],
    queryFn: api.adminGemsStructure,
    enabled: hasGemAccess,
    refetchInterval: 60_000,
  });
  const reserveIdentity = useQuery({
    queryKey: ['admin-gems-reserve-identity'],
    queryFn: api.adminGemsReserveIdentity,
    enabled: hasGemAccess,
    refetchInterval: 60_000,
  });
  const stockSectorCorrelation = useQuery({
    queryKey: ['admin-gems-stock-sector-correlation'],
    queryFn: api.adminGemsStockSectorCorrelation,
    enabled: hasGemAccess,
    refetchInterval: 60_000,
  });
  const commodities = useQuery({
    queryKey: ['admin-gems-commodities'],
    queryFn: api.adminGemsCommodities,
    enabled: hasGemAccess,
    refetchInterval: 60_000,
  });
  const economy = useQuery({
    queryKey: ['admin-gems-economy'],
    queryFn: api.adminGemsEconomy,
    enabled: hasGemAccess,
    refetchInterval: 60_000,
  });

  if (authLoading) return null;

  return (
    <div>
      <PageIntro eyebrow="Gem Market" title="Structure" />
      {structure.isError ? (
        <div className="py-16 text-center text-[13px] text-haze-400">Couldn't load gem structure. Try refreshing.</div>
      ) : structure.isLoading || !structure.data ? (
        <div className="py-16 text-center text-[13px] text-muted-foreground">loading…</div>
      ) : (
        <GemStructurePanels
          commodities={commodities.data ?? []}
          data={structure.data}
          economy={economy.data ?? null}
          reserveIdentity={reserveIdentity.data?.gems ?? []}
          stockSectorCorrelation={stockSectorCorrelation.data?.gems ?? []}
        />
      )}
    </div>
  );
}
