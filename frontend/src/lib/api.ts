import type {
  AdminLoginResponse,
  AdminTrackingResponse,
  AnonymousTradesResponse,
  AuthMeResponse,
  AdminPayoutRequest,
  PaymentTransactionsResponse,
  ChartPoint,
  CreationEvent,
  DemoViewResponse,
  DexTrade,
  EarningsReport,
  EarningsUpcoming,
  EconomySnapshot,
  ElixHoldersResponse,
  GemEvent,
  ElixTier,
  ElixTrade,
  FeedPageResponse,
  GemCommoditiesSnapshot,
  PawnHistory,
  GemDetailResponse,
  GemIndexPoint,
  GemPrice,
  GemReserveIdentityResponse,
  GemStockSectorCorrelationResponse,
  GemStructureResponse,
  HeatmapTile,
  MarketHeatmapResponse,
  LandingStatsResponse,
  LiquiditySecurity,
  LoginEvent,
  ActionLogEntry,
  LoginStartResponse,
  LoginStatusResponse,
  ModeStatusResponse,
  CoverageResponse,
  NotificationsPageResponse,
  NotificationsResponse,
  PlayerFullResponse,
  PlayerElixNames,
  PlayerIdEntry,
  PlayerRenameCandidate,
  PlayerRenameCheckResult,
  ProAdjustResponse,
  ProCheckoutResponse,
  ProCheckoutStatusResponse,
  ProPlansResponse,
  RegisteredAccount,
  SearchResponse,
  SettingsResponse,
  SetDisplayNameResponse,
  StarredDashboardResponse,
  StarredResponse,
  StatusResponse,
  StockCorrelation,
  StockDetailResponse,
  StockIndexPoint,
  StockOrderFlow,
  StockPrice,
  StockShortInterest,
  StockStructureResponse,
  StockHealthResponse,
  StockMarketSituation,
  StockEarningsStudy,
  PersonaDriftResponse,
  StockPersonaNetFlow,
  StockTraderDetailResponse,
  StockTraderListResponse,
  StockTradeFeedResponse,
  StockTrendPoint,
  StockAnomalyPoint,
  StockAnomalyHistoryPoint,
  StockVolatilityPoint,
  StockWhaleTrades,
  WhaleTrade,
  TickerPriceHistoryResponse,
  TokenFullResponse,
  TokenOwnerActivity,
  TokenPriceRow,
  TopToken,
} from '@/types/api';
// --- #472 SLICE: structure imports ---
import type { ObsidianStructureResponse } from '@/types/api';
// --- END SLICE: structure imports ---
// --- #472 SLICE: health imports ---
import type { ObsidianHealthResponse } from '@/types/api';
import type { CandlesResponse, ObsidianProtocolResponse, StockFlowSplit, StockHourlyFlowResponse } from '@/types/api';
// --- END SLICE: health imports ---
// --- #472 SLICE: traders imports ---
import type { FlowRow, LaunchRow, ObsidianReport, ObsidianTradersResponse, SmartMoneyRow, WhaleRow } from '@/types/api';
// --- END SLICE: traders imports ---
import type { NetworkNames, NetworkRelays } from '@/types/api';

export type ApiError = Error & { status: number; body?: unknown };

async function throwApiError(url: string, r: Response): Promise<never> {
  const err = new Error(`${url} -> ${r.status}`) as ApiError;
  err.status = r.status;
  try {
    err.body = await r.json();
  } catch {
    // no JSON body on this error response -- leave err.body undefined
  }
  throw err;
}

async function get<T>(url: string): Promise<T> {
  const r = await fetch(url, { credentials: 'same-origin' });
  if (!r.ok) return throwApiError(url, r);
  return r.json() as Promise<T>;
}

async function post<T>(url: string): Promise<T> {
  const r = await fetch(url, { method: 'POST', credentials: 'same-origin' });
  if (!r.ok) return throwApiError(url, r);
  return r.json() as Promise<T>;
}

async function postJson<T>(url: string, body: unknown): Promise<T> {
  const r = await fetch(url, {
    method: 'POST',
    credentials: 'same-origin',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  });
  if (!r.ok) return throwApiError(url, r);
  return r.json() as Promise<T>;
}

async function put<T>(url: string): Promise<T> {
  const r = await fetch(url, { method: 'PUT', credentials: 'same-origin' });
  if (!r.ok) return throwApiError(url, r);
  return r.json() as Promise<T>;
}

async function del<T>(url: string): Promise<T> {
  const r = await fetch(url, { method: 'DELETE', credentials: 'same-origin' });
  if (!r.ok) return throwApiError(url, r);
  return r.json() as Promise<T>;
}

export const api = {
  status: () => get<StatusResponse>('/api/status'),
  elixCandles: () => get<CandlesResponse>('/api/history/elix-candles'),
  historyPrice: () => get<ChartPoint[]>('/api/history/price'),
  tokensLatest: () => get<TopToken[]>('/api/tokens/latest'),
  marketHeatmap: () => get<MarketHeatmapResponse>('/api/market/heatmap'),
  historyElixTiers: () => get<ElixTier[]>('/api/history/elix-tiers'),
  elixHolders: () => get<ElixHoldersResponse>('/api/elix-holders'),
  // --- #472 SLICE: structure api ---
  obsidianStructure: () => get<ObsidianStructureResponse>('/api/obsidian/structure'),
  // --- END SLICE: structure api ---
  // --- #472 SLICE: health api ---
  obsidianHealth: () => get<ObsidianHealthResponse>('/api/obsidian/health'),
  obsidianProtocol: () => get<ObsidianProtocolResponse>('/api/obsidian/protocol'),
  // --- END SLICE: health api ---
  // --- #472 SLICE: traders api ---
  obsidianTraders: () => get<ObsidianTradersResponse>('/api/obsidian/traders'),
  obsidianSmartMoney: () => get<ObsidianReport<SmartMoneyRow>>('/api/obsidian/smart-money'),
  obsidianFlow: () => get<ObsidianReport<FlowRow>>('/api/obsidian/flow'),
  obsidianLaunches: (days: 1 | 3 | 7) => get<ObsidianReport<LaunchRow>>(`/api/obsidian/launches?days=${days}`),
  obsidianWhales: (min: number) => get<ObsidianReport<WhaleRow>>(`/api/obsidian/whales?min=${min}`),
  // --- END SLICE: traders api ---
  networkRelays: () => get<NetworkRelays>('/api/obsidian/network/relays'),
  networkNames: () => get<NetworkNames>('/api/obsidian/network/names'),
  historyLiquiditySecurity: () => get<LiquiditySecurity[]>('/api/history/liquidity-security'),
  tokenPriceHistory: (ticker: string) =>
    get<TickerPriceHistoryResponse>(`/api/tokens/${encodeURIComponent(ticker)}/price-history`),
  tokensAll: () => get<TokenPriceRow[]>('/api/tokens/all'),
  tokenFull: (ticker: string) => get<TokenFullResponse>(`/api/token/${encodeURIComponent(ticker)}/full`),
  tokenCandles: (ticker: string) => get<CandlesResponse>(`/api/token/${encodeURIComponent(ticker)}/candles`),
  tokenOwner: (ticker: string) => get<TokenOwnerActivity>(`/api/token/${encodeURIComponent(ticker)}/owner`),
  playerNames: (username: string) => get<PlayerElixNames>(`/api/player/${encodeURIComponent(username)}/names`),
  playerFull: (username: string) => get<PlayerFullResponse>(`/api/player/${encodeURIComponent(username)}/full`),
  feedDex: () => get<DexTrade[]>('/api/feed/dex'),
  feedElix: () => get<ElixTrade[]>('/api/feed/elix'),
  feedCreations: () => get<CreationEvent[]>('/api/feed/creations'),
  feedPage: (params: URLSearchParams) => get<FeedPageResponse>(`/api/feed?${params}`),
  meta: () => get<{ data_since: string | null }>('/api/meta'),
  landingStats: () => get<LandingStatsResponse>('/api/public/landing-stats'),
  search: (q: string) => get<SearchResponse>(`/api/search?q=${encodeURIComponent(q)}`),
  authLoginStart: () => post<LoginStartResponse>('/api/auth/login/start'),
  authLoginStatus: () => get<LoginStatusResponse>('/api/auth/login/status'),
  authLogout: () => post<{ ok: boolean }>('/api/auth/logout'),
  authMe: () => get<AuthMeResponse>('/api/auth/me'),
  authAdminLogin: (password: string, code: string) =>
    postJson<AdminLoginResponse>('/api/auth/admin-login', { password, code }),
  authSetDisplayName: (name: string) => postJson<SetDisplayNameResponse>('/api/auth/display-name', { name }),
  getSettings: () => get<SettingsResponse>('/api/settings'),
  updateSettings: (body: {
    default_mode?: string;
    default_chart_timeframe?: string;
    show_event_markers?: boolean;
    enabled_chart_timeframes?: string[];
  }) => postJson<SettingsResponse>('/api/settings', body),
  adminLogins: () => get<LoginEvent[]>('/api/admin/logins'),
  adminActionLog: () => get<ActionLogEntry[]>('/api/admin/action-log'),
  adminTracking: () => get<AdminTrackingResponse>('/api/admin/tracking'),
  adminStocks: () => get<StockPrice[]>('/api/admin/stocks'),
  adminStockDetail: (symbol: string) => get<StockDetailResponse>(`/api/admin/stocks/${encodeURIComponent(symbol)}`),
  adminStocksIndex: () => get<StockIndexPoint[]>('/api/admin/stocks/index'),
  adminStocksHeatmap: () => get<HeatmapTile[]>('/api/admin/stocks/heatmap'),
  adminStocksStructure: () => get<StockStructureResponse>('/api/admin/stocks/structure'),
  adminStocksSituation: () => get<StockMarketSituation>('/api/admin/stocks/situation'),
  adminStocksCorrelation: (days?: number, regime?: 'calm' | 'turbulent') => {
    const q = new URLSearchParams();
    if (days) q.set('days', String(days));
    if (regime) q.set('regime', regime);
    const s = q.toString();
    return get<StockCorrelation>(`/api/admin/stocks/correlation${s ? `?${s}` : ''}`);
  },
  adminStocksVolatility: () => get<StockVolatilityPoint[]>('/api/admin/stocks/volatility'),
  adminStocksStatus: () => get<ModeStatusResponse>('/api/admin/stocks/status'),
  adminStocksCoverage: (days?: number) =>
    get<CoverageResponse>(`/api/admin/stocks/coverage${days ? `?days=${days}` : ''}`),
  adminStocksOrderFlow: () => get<StockOrderFlow>('/api/admin/stocks/order-flow'),
  adminStocksFlowSplit: () => get<StockFlowSplit>('/api/admin/stocks/flow-split'),
  adminStockHourlyFlow: (symbol: string) =>
    get<StockHourlyFlowResponse>(`/api/admin/stocks/${encodeURIComponent(symbol)}/hourly-flow`),
  adminStockCandles: (symbol: string) =>
    get<CandlesResponse>(`/api/admin/stocks/${encodeURIComponent(symbol)}/candles`),
  adminStocksWhaleTrades: () => get<StockWhaleTrades>('/api/admin/stocks/whale-trades'),
  adminStockWhaleTradesHistory: (symbol: string) => get<WhaleTrade[]>(`/api/admin/stocks/${encodeURIComponent(symbol)}/whale-trades-history`),
  adminStocksShortInterest: () => get<StockShortInterest>('/api/admin/stocks/short-interest'),
  adminStocksTrend: () => get<StockTrendPoint[]>('/api/admin/stocks/trend'),
  adminStocksAnomalies: () => get<StockAnomalyPoint[]>('/api/admin/stocks/anomalies'),
  adminStockAnomalyHistory: (symbol: string) => get<StockAnomalyHistoryPoint[]>(`/api/admin/stocks/${encodeURIComponent(symbol)}/anomalies`),
  adminStocksTrades: (params: URLSearchParams) => get<StockTradeFeedResponse>(`/api/admin/stocks/trades?${params}`),
  adminStocksTraders: () => get<StockTraderListResponse>('/api/admin/stocks/traders'),
  adminStockTraderDetail: (traderType: string) => get<StockTraderDetailResponse>(`/api/admin/stocks/traders/${encodeURIComponent(traderType)}`),
  adminStocksPersonaDrift: () => get<PersonaDriftResponse>('/api/admin/stocks/traders/drift'),
  adminStocksPersonaFlow: () => get<StockPersonaNetFlow>('/api/admin/stocks/persona-flow'),
  adminStocksEarningsUpcoming: () => get<EarningsUpcoming[]>('/api/admin/stocks/earnings/upcoming'),
  adminStockEarningsHistory: (symbol: string) => get<EarningsReport[]>(`/api/admin/stocks/${encodeURIComponent(symbol)}/earnings`),
  adminStocksEarningsHistoryAll: () => get<EarningsReport[]>('/api/admin/stocks/earnings/history'),
  adminStocksHealth: () => get<StockHealthResponse>('/api/admin/stocks/health'),
  adminStocksEarningsStudy: () => get<StockEarningsStudy>('/api/admin/stocks/earnings/study'),
  adminGems: () => get<GemPrice[]>('/api/admin/gems'),
  adminGemDetail: (gemType: string) => get<GemDetailResponse>(`/api/admin/gems/${encodeURIComponent(gemType)}`),
  adminGemEvents: (gemType: string) => get<GemEvent[]>(`/api/admin/gems/${encodeURIComponent(gemType)}/events`),
  adminGemsIndex: () => get<GemIndexPoint[]>('/api/admin/gems/index'),
  adminGemsStructure: () => get<GemStructureResponse>('/api/admin/gems/structure'),
  adminGemsStatus: () => get<ModeStatusResponse>('/api/admin/gems/status'),
  adminGemsCommodities: () => get<GemCommoditiesSnapshot[]>('/api/admin/gems/commodities'),
  adminGemsPawnHistory: (hours = 168) => get<PawnHistory>(`/api/admin/gems/pawn-history?hours=${hours}`),
  adminGemsEconomy: () => get<EconomySnapshot | null>('/api/admin/gems/economy'),
  adminGemsReserveIdentity: () => get<GemReserveIdentityResponse>('/api/admin/gems/reserve-identity'),
  adminGemsStockSectorCorrelation: () => get<GemStockSectorCorrelationResponse>('/api/admin/gems/stock-sector-correlation'),
  adminUsers: () => get<RegisteredAccount[]>('/api/admin/users'),
  grantAdmin: (playfabId: string) =>
    put<{ ok: boolean }>(`/api/admin/users/${encodeURIComponent(playfabId)}/admin`),
  revokeAdmin: (playfabId: string) =>
    del<{ ok: boolean }>(`/api/admin/users/${encodeURIComponent(playfabId)}/admin`),
  grantStockAccess: (playfabId: string) =>
    put<{ ok: boolean }>(`/api/admin/users/${encodeURIComponent(playfabId)}/stock-access`),
  revokeStockAccess: (playfabId: string) =>
    del<{ ok: boolean }>(`/api/admin/users/${encodeURIComponent(playfabId)}/stock-access`),
  grantGemAccess: (playfabId: string) =>
    put<{ ok: boolean }>(`/api/admin/users/${encodeURIComponent(playfabId)}/gem-access`),
  revokeGemAccess: (playfabId: string) =>
    del<{ ok: boolean }>(`/api/admin/users/${encodeURIComponent(playfabId)}/gem-access`),
  grantSecretAccess: (playfabId: string) =>
    put<{ ok: boolean }>(`/api/admin/users/${encodeURIComponent(playfabId)}/secret-access`),
  revokeSecretAccess: (playfabId: string) =>
    del<{ ok: boolean }>(`/api/admin/users/${encodeURIComponent(playfabId)}/secret-access`),
  listNotifications: () => get<NotificationsResponse>('/api/notifications'),
  markNotificationRead: (id: number) =>
    post<{ ok: boolean }>(`/api/notifications/${id}/read`),
  markAllNotificationsRead: () => post<{ ok: boolean }>('/api/notifications/read-all'),
  notificationsAll: (page: number, limit: number) =>
    get<NotificationsPageResponse>(`/api/notifications/all?page=${page}&limit=${limit}`),
  starred: () => get<StarredResponse>('/api/starred'),
  starEntity: (kind: 'token' | 'player', ref: string) =>
    put<{ ok: boolean; starred: boolean }>(`/api/starred/${kind}/${encodeURIComponent(ref)}`),
  unstarEntity: (kind: 'token' | 'player', ref: string) =>
    del<{ ok: boolean; starred: boolean }>(`/api/starred/${kind}/${encodeURIComponent(ref)}`),
  starredDashboard: () => get<StarredDashboardResponse>('/api/starred/dashboard'),
  proPlans: () => get<ProPlansResponse>('/api/pro/plans'),
  proCheckout: (plan: 'day' | 'week' | 'month') =>
    postJson<ProCheckoutResponse>('/api/pro/checkout', { plan }),
  proCheckoutStatus: (requestId: string) =>
    get<ProCheckoutStatusResponse>(`/api/pro/checkout/status?request_id=${encodeURIComponent(requestId)}`),
  enterDemoView: () => post<DemoViewResponse>('/api/auth/demo-view'),
  exitDemoView: () => del<DemoViewResponse>('/api/auth/demo-view'),
  proCheckoutDemo: (plan: 'day' | 'week' | 'month') =>
    postJson<ProCheckoutStatusResponse>('/api/pro/checkout/demo', { plan }),
  adminAdjustPro: (playfabId: string, days: number, note?: string) =>
    postJson<ProAdjustResponse>(`/api/admin/users/${encodeURIComponent(playfabId)}/pro/adjust`, { days, note }),
  adminRevokePro: (playfabId: string) =>
    del<ProAdjustResponse>(`/api/admin/users/${encodeURIComponent(playfabId)}/pro`),
  adminPlayerIds: () => get<{ players: PlayerIdEntry[] }>(`/api/admin/player-ids`),
  adminPlayerRenames: (status: 'pending' | 'approved' | 'rejected' = 'pending') =>
    get<{ candidates: PlayerRenameCandidate[] }>(`/api/admin/player-renames?status=${status}`),
  adminPlayerRenameApprove: (oldUsername: string) =>
    post<{ canonical_username: string }>(`/api/admin/player-renames/${encodeURIComponent(oldUsername)}/approve`),
  adminPlayerRenameReject: (oldUsername: string) =>
    post<{ ok: true }>(`/api/admin/player-renames/${encodeURIComponent(oldUsername)}/reject`),
  adminPlayerRenameCutover: (oldUsername: string, validUntil: string | null) =>
    postJson<{ ok: true }>('/api/admin/player-renames/cutover', { old_username: oldUsername, valid_until: validUntil }),
  adminPlayerRenameGroupCurrent: (group: string, name: string) =>
    postJson<{ canonical_username: string }>('/api/admin/player-renames/group/current', { group, name }),
  adminPlayerRenameGroupAdd: (group: string, name: string) =>
    postJson<{ canonical_username: string }>('/api/admin/player-renames/group/add', { group, name }),
  adminPlayerRenameCheck: (oldUsername: string, canonicalUsername: string) =>
    postJson<PlayerRenameCheckResult>('/api/admin/player-renames/check', {
      old_username: oldUsername,
      canonical_username: canonicalUsername,
    }),
  adminAnonymousTrades: (page: number, limit: number) =>
    get<AnonymousTradesResponse>(`/api/admin/anonymous-trades?page=${page}&limit=${limit}`),
  adminPayments: (params: URLSearchParams) =>
    get<PaymentTransactionsResponse>(`/api/admin/payments?${params}`),
  adminPayout: (body: AdminPayoutRequest) =>
    postJson<{ ok: true; result: unknown }>('/api/admin/payouts', body),
};

// Live-feed and headline data refresh on the same 20s cadence the original
// vanilla-JS dashboard used (see static/js/dashboard.js history).
export const LIVE_REFETCH_MS = 20_000;
export const HEATMAP_REFETCH_MS = 30_000;
export const TOKEN_LIST_REFETCH_MS = 60_000;
// Top Tokens sparklines fire one price-history request per visible row
// (5, the top-5 leaderboard) -- much slower than the main table's own
// refresh so a dashboard left open doesn't hammer /price-history every
// poll cycle.
export const SPARKLINE_REFETCH_MS = 180_000;
