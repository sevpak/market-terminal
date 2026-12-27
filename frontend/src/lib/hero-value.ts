import type { GemPrice, StockPrice } from '@/types/api';

/** Total market cap across the stock-index members (`in_index`), matching
 * the index chart -- the Stock Terminal dashboard's own hero number
 * (stock-overview.tsx), extracted here so LoadingIntro can show the same
 * figure when Stocks is the user's default mode. */
export function stockMarketCapHeroValue(stocks: StockPrice[]): number | null {
  const members = stocks.filter((s) => s.in_index);
  return members.length ? members.reduce((sum, s) => sum + (s.market_cap ?? 0), 0) : null;
}

/** Total reserve cash across every tracked gem -- the Gem Market
 * dashboard's own hero number (gem-overview.tsx), extracted here for the
 * same reason as stockMarketCapHeroValue above. */
export function gemReserveCashHeroValue(gems: GemPrice[]): number | null {
  return gems.length ? gems.reduce((sum, g) => sum + (g.reserve_cash ?? 0), 0) : null;
}
