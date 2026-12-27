import type { CandleRow } from '@/lib/candles';
// Mirrors the JSON shapes returned by app.py / db.py. Field names match the
// SQLite columns exactly (snake_case) -- no remapping, so a payload change on
// the backend is easy to diff against this file.

export interface Snapshot {
  at: string;
  phase: string | null;
  elix_price: number | null;
  pool_elix: number | null;
  pool_cash: number | null;
  circulating_elix: number | null;
  swap_volume_cash_today: number | null;
  swap_trades_today: number | null;
  dex_volume_elix_24h: number | null;
  dex_trades_24h: number | null;
  elix_holders: number | null;
  elix_top10_pct: number | null;
  elix_gini: number | null;
  fetched_at?: string;
}

export interface ChartPoint {
  t: string;
  p: number;
}

export interface TopToken {
  snapshot_at: string;
  ticker: string;
  name: string | null;
  price: number | null;
  liquidity_elix: number | null;
  volume_elix: number | null;
  holders: number | null;
}

export interface HeatmapTile {
  ticker: string;
  name: string;
  price: number | null;
  liquidity_elix: number | null;
  pct_change_1h: number | null;
  pct_change_6h: number | null;
  pct_change_12h: number | null;
  pct_change_1d: number | null;
  pct_change_7d: number | null;
  pct_change_30d: number | null;
  pct_change_all: number | null;
  // Optional-on-the-wire: added by the opt-in timeframe windows, so a tile
  // served by an older backend build still type-checks.
  pct_change_10min?: number | null;
  pct_change_30min?: number | null;
  pct_change_3h?: number | null;
  pct_change_60d?: number | null;
  pct_change_3m?: number | null;
  pct_change_6m?: number | null;
  pct_change_1y?: number | null;
}

export interface MarketBreadth {
  advancers_1d: number;
  decliners_1d: number;
  unchanged_1d: number;
  median_move_1d: number | null;
  total: number;
}

export interface MarketHeatmapResponse {
  tokens: HeatmapTile[];
  breadth: MarketBreadth;
}

export interface ElixTier {
  at: string;
  total: number | null;
  t1: number | null;
  t2_10: number | null;
  t11_50: number | null;
  rest: number | null;
}

export interface LiquiditySecurity {
  at: string;
  pooled_elix: number | null;
  secured_elix: number | null;
  live_tokens: number | null;
  vaulted_tokens: number | null;
  timelocked_tokens: number | null;
}

export interface TokenPriceRow {
  ticker: string;
  fetched_at: string;
  price: number | null;
  liquidity_elix: number | null;
  circulating: number | null;
  status: string | null;
}

export interface PartnerPriceHistoryPoint {
  fetched_at: string;
  price: number | null;
  liquidity_elix: number | null;
  circulating: number | null;
}

export interface LeaderboardHistoryPoint {
  snapshot_at: string;
  price: number | null;
  liquidity_elix: number | null;
  volume_elix: number | null;
  holders: number | null;
}

export interface TickerPriceHistoryResponse {
  source: 'dex_feed' | 'top_tokens';
  history: PartnerPriceHistoryPoint[] | LeaderboardHistoryPoint[];
}

export interface PlayerSnapshot {
  username: string;
  fetched_at: string;
  elix_balance: number | null;
  portfolio_elix: number | null;
}

export interface PlayerHolding {
  username: string;
  fetched_at: string;
  ticker: string;
  name: string | null;
  balance: number | null;
  price: number | null;
  value_elix: number | null;
}

export interface TrackedPlayerSnapshot {
  username: string;
  fetched_at: string;
  elix_balance: number | null;
  portfolio_elix: number | null;
}

export interface StockPrice {
  symbol: string;
  fetched_at: string;
  stock_id: string | null;
  name: string | null;
  sector: string | null;
  price: number | null;
  previous_close: number | null;
  day_open: number | null;
  day_high: number | null;
  day_low: number | null;
  change: number | null;
  change_percent: number | null;
  volume: number | null;
  trades: number | null;
  bid: number | null;
  ask: number | null;
  spread: number | null;
  outstanding_shares: number | null;
  market_cap: number | null;
  ownership_cap: number | null;
  liquidity_percent: number | null;
  liquidity_healthy: number;
  liquidity_warning: number;
  liquidity_critical: number;
  token_reserve_percent: number | null;
  token_reserve_healthy: number;
  token_reserve_warning: number;
  token_reserve_critical: number;
  dividend_yield: number | null;
  /** Only on GET /api/admin/stocks: a current stock-index member (the 21
   * original stocks, minus delisted ones). Company stocks are false. */
  in_index?: boolean;
}

export interface StockPriceHistoryPoint {
  timestamp: string;
  price: number | null;
  high: number | null;
  low: number | null;
  volume: number | null;
}

export interface StockDetailResponse {
  latest: StockPrice;
  history: StockPriceHistoryPoint[];
  stats: { price_zscore: ZScore | null };
}

/** Pairwise Pearson correlation of returns across every tracked ticker
 * (idea #4, the internal design notes).
 * `matrix[i][j]` is the correlation between `symbols[i]` and `symbols[j]`
 * (1.0 on the diagonal); null when too few aligned data points exist for
 * that pair. `symbols` is already sector-grouped server-side. */
export interface StockCorrelation {
  symbols: string[];
  sectors: Record<string, string | null>;
  matrix: (number | null)[][];
  /** Idea #304 -- `symbols` re-sorted into dendrogram leaf order from
   * hand-rolled average-linkage clustering on the correlation matrix
   * itself (db._cluster_by_correlation), rather than sector/alpha order.
   * `clusters` maps each symbol to a data-driven cluster id, cut at the
   * same count as the labeled sectors -- directly comparable to
   * `sectors` above. Confirmed only ~15% of same-sector pairs land in
   * the same data cluster, i.e. `sector` mostly doesn't reflect real
   * co-movement. */
  cluster_order: string[];
  clusters: Record<string, number>;
  metadata: StockAnalysisMetadata;
}

export interface StockAnalysisMetadata {
  interval: string;
  sample_count: number;
  expected_intervals: number;
  coverage_pct: number;
  as_of: string | null;
  window_start: string | null;
  window_end: string | null;
  elapsed_span_seconds: number | null;
  readiness: 'ready' | 'insufficient';
  confidence_label: 'insufficient' | 'observational' | 'validated';
  warnings: string[];
  missing_intervals?: number;
  /** Correlation panel only (D3): the regime the pairwise return series
   * was restricted to, or null for all hours. */
  regime?: 'calm' | 'turbulent' | null;
}

/** Rolling volatility regime per ticker (idea #5,
 * the internal design notes) -- `ratio` is
 * recent (24h) stdev of returns over a 30-day baseline stdev; `regime` is
 * null when there's not enough history yet for either window. Pre-sorted
 * most-turbulent-first server-side. */
export interface StockVolatilityPoint {
  symbol: string;
  sector: string | null;
  recent_stdev: number | null;
  baseline_stdev: number | null;
  ratio: number | null;
  regime: 'calm' | 'turbulent' | null;
  metadata: { recent: StockAnalysisMetadata; baseline: StockAnalysisMetadata };
}

/** Real-player buy/sell order flow (idea #8,
 * the internal design notes) -- direction
 * is derived server-side from price_after vs. price, not the trade feed's
 * `side` field (confirmed inverted, recorded from the house's
 * perspective). `imbalance` is (buy-sell)/(buy+sell), bounded -1..1 (a raw
 * ratio hits infinity whenever one side is zero, common at these sample
 * sizes) -- same scale divergingColor (theme.ts) already uses for the
 * correlation matrix. `by_symbol` is pre-sorted by total trade count
 * descending; `since` is the earliest observed player trade, null if
 * there are none yet. */
export interface StockOrderFlow {
  overall: {
    buy_count: number;
    sell_count: number;
    buy_notional: number;
    sell_notional: number;
    imbalance: number | null;
    notional_imbalance: number | null;
  };
  since: string | null;
  by_symbol: {
    symbol: string;
    buy_count: number;
    sell_count: number;
    imbalance: number | null;
    buy_notional: number;
    sell_notional: number;
    notional_imbalance: number | null;
  }[];
  data_quality: StockDataQuality;
}

export interface StockDataQuality {
  as_of: string | null;
  stale_age_seconds: number | null;
  observed_sweeps: number;
  expected_sweeps: number;
  coverage_pct: number;
  observed_rows: number;
  duplicate_count: number;
  gap_warning: boolean;
  truncation_warning: boolean;
  warnings: string[];
  readiness: 'ready' | 'insufficient';
  confidence_label: 'insufficient' | 'observational';
}

/** Trade size distribution / whale detection (idea #10,
 * the internal design notes) -- across
 * every trader_type (AI personas included, unlike StockOrderFlow), scoped
 * to the trailing 24h to keep the query bounded as stock_trade_feed grows
 * without limit. `direction` is derived server-side the same way as
 * StockOrderFlow (from price vs. price_after, not the raw `side` field);
 * `price_impact` is an upstream-supplied magnitude, used as-is. `trades`
 * is the top 20 by notional; `by_trader` aggregates every trader_type
 * (not just the top 20 individual trades), also capped at 20 rows,
 * sorted by that trader's single largest trade. */
export interface WhaleTrade {
  id: number;
  at: string;
  symbol: string;
  trader_name: string | null;
  trader_type: string;
  direction: 'buy' | 'sell' | null;
  quantity: number | null;
  price: number | null;
  price_impact: number | null;
  notional: number | null;
  /** quantity as a % of outstanding shares; null when float is unknown */
  participation_pct: number | null;
  /** price_impact ÷ (quantity/float) -- ~1 means the impact law held,
   * >>1 means the trade punched above its size. null when float is unknown */
  impact_residual: number | null;
}

export interface WhaleTraderSummary {
  trader_name: string | null;
  trader_type: string;
  trade_count: number;
  avg_notional: number | null;
  max_notional: number | null;
  avg_price_impact: number | null;
}

export interface StockWhaleTrades {
  since: string;
  trades: WhaleTrade[];
  by_trader: WhaleTraderSummary[];
  data_quality: StockDataQuality;
}

/** Observed short activity (idea #9,
 * the internal design notes) -- open/close
 * event counts and notional, not a running net-position/open-interest
 * figure (open/close events don't reliably pair up in this data). `side`
 * is NOT inverted for these two trader_types (unlike StockOrderFlow's
 * plain player trades), so `trader_type` itself is read as the event.
 * `event_imbalance` is (close-open)/(open+close), a neutral event-count
 * summary only; it is not a position or direction signal. */
export interface StockShortActivity {
  overall: {
    open_count: number;
    close_count: number;
    open_notional: number;
    close_notional: number;
    event_imbalance: number | null;
  };
  since: string | null;
  by_symbol: {
    symbol: string;
    open_count: number;
    close_count: number;
    event_imbalance: number | null;
  }[];
  data_quality: StockDataQuality;
}
export type StockShortInterest = StockShortActivity;

/** Mean reversion vs. momentum classification (idea #7,
 * the internal design notes) -- repeats
 * that doc's own one-off "Trend analysis" section as a live, repeatable
 * feature. `r_squared` measures how straight-line/persistent a trend is
 * (independent of direction); `autocorr` is lag-1 daily-return
 * autocorrelation, classifying momentum (positive, >= 0.3) vs.
 * mean-reversion (negative, <= -0.3) vs. `'random-walk'` (in between).
 * `trend_class` is null specifically when there isn't enough daily
 * history yet (TREND_MIN_DAYS, db.py) -- distinct from an actual computed
 * "no persistent structure" result. Pre-sorted by |autocorr| descending. */
export interface StockTrendPoint {
  symbol: string;
  sector: string | null;
  days: number;
  slope: number | null;
  r_squared: number | null;
  autocorr: number | null;
  trend_class: 'trending' | 'mean-reverting' | 'random-walk' | null;
  metadata: StockAnalysisMetadata;
}

/** Idea #303 -- most recent day's return z-scored against the preceding
 * (up to 30) days' returns per symbol. `is_anomaly`/`z_score` are null
 * (not false/0) when there isn't yet ANOMALY_MIN_BASELINE_DAYS of
 * baseline history for that symbol. Pre-sorted most-extreme-first
 * server-side. */
export interface StockAnomalyPoint {
  symbol: string;
  sector: string | null;
  date: string | null;
  latest_return: number | null;
  z_score: number | null;
  is_anomaly: boolean | null;
  metadata: StockAnalysisMetadata;
}

export interface StockAnomalyHistoryPoint {
  date: string;
  z_score: number;
  is_anomaly: true;
  latest_return: number;
}

/** Per-ticker effective bid/ask spread `(ask - bid) / price` from the
 * latest stock_prices row, classified against QUOTE_SPREAD_WIDE_PCT
 * (0.05) / _UNTRADEABLE_PCT (0.25). `flag` is null when the row has no
 * usable quote. Pre-sorted worst-first (un-quoted last) server-side. */
export interface StockQuoteHealthPoint {
  symbol: string;
  sector: string | null;
  bid: number | null;
  ask: number | null;
  price: number | null;
  abs_spread: number | null;
  eff_spread: number | null;
  flag: 'ok' | 'wide' | 'untradeable' | null;
}

/** Lag-1 autocorrelation of HOURLY returns per ticker -- distinct from
 * StockTrendPoint.autocorr (daily). Classified against
 * REVERSION_AUTOCORR_THRESHOLD (0.10). `autocorr_hourly`/`regime` are null
 * when there are fewer than REVERSION_MIN_HOURS bars. Pre-sorted
 * most-negative-first (strongest fade candidates lead). */
export interface StockReversionPoint {
  symbol: string;
  sector: string | null;
  autocorr_hourly: number | null;
  n: number;
  regime: 'mean_reverting' | 'momentum' | 'neutral' | null;
  metadata: StockAnalysisMetadata;
}

export interface StockStructureResponse {
  correlation: StockCorrelation;
  volatility: StockVolatilityPoint[];
  trend: StockTrendPoint[];
  reversion: StockReversionPoint[];
  anomalies: StockAnomalyPoint[];
}

/** GET /api/admin/stocks/health -- the Health tab's "is anything broken"
 * panels, split out of the Structure bundle. */
export interface StockHealthResponse {
  quote_health: StockQuoteHealthPoint[];
  baselines: StockBaselinesResponse;
}

/** One row of the stock economy's statistical process control -- the latest
 * daily check of one metric against the baseline that was live when it ran.
 * `bucket` is A (frozen game constant, a breach is an incident), B
 * (statistical baseline, re-estimated weekly with breach-exclusion and
 * hysteresis guards) or C (`mode: 'rolling'` trend signal -- the band is
 * context, so these never escalate past 'ok'). `ratio` is the observation's
 * distance from the baseline in half-bands: 1.0 is exactly the band edge.
 * Null baseline/ratio means the metric hasn't been baselined yet. Pre-sorted
 * worst-first server-side. See
 * the internal design notes. */
export interface StockBaselineRow {
  metric: string;
  scope: string;
  bucket: 'A' | 'B' | 'C';
  mode: 'frozen' | 'rolling';
  observed: number | null;
  baseline: number | null;
  lower: number | null;
  upper: number | null;
  ratio: number | null;
  /** Trailing 30 daily observations for this metric, oldest first, nulls
   *  dropped. Drives the panel's sparkline; may be shorter than 30 or empty
   *  for a newly-tracked metric. */
  history: number[];
  status: 'ok' | 'warn' | 'breach';
  sample_n: number | null;
  checked_at: string;
  computed_at: string | null;
}

/** The `baselines` half of GET /api/admin/stocks/health. */
export interface StockBaselinesResponse {
  as_of: string | null;
  breach_count: number;
  warn_count: number;
  rows: StockBaselineRow[];
}

/** One-screen market-situation summary for the Stock Terminal Overview --
 * breadth, volatility regime, quote alerts, short-interest posture,
 * market-cap trend, concentration, and a rule-based verdict. Backs
 * /api/admin/stocks/situation. Composed server-side from the same helpers
 * that back the individual Structure/Overview panels. */
export interface StockMarketSituation {
  breadth: {
    total: number;
    advancers_30d: number;
    decliners_30d: number;
    advancers_7d: number;
    decliners_7d: number;
    above_30d_mean: number;
  };
  volatility: { turbulent_count: number; calm_count: number; label: 'calm' | 'elevated' | 'turbulent' };
  quote_alerts: { count: number; symbols: string[] };
  short_interest: {
    open_count: number;
    close_count: number;
    event_imbalance: number | null;
    label: 'balanced' | 'net covering' | 'net opening';
  };
  market_cap: { latest: number | null; change_30d_pct: number | null; as_of: string | null };
  concentration: { top3_pct: number | null; top3_symbols: string[] };
  verdict: { stance: 'Bullish' | 'Neutral' | 'Cautious' | 'Bearish'; rationale: string; score: number };
}

export interface StockIndexPoint {
  fetched_at: string;
  total_market_cap: number | null;
  avg_change_percent: number | null;
  market_cap_source?: 'upstream' | 'reconstructed_price_x_latest_shares';
}

export interface EarningsUpcoming {
  symbol: string;
  period_label: string | null;
  report_date: string | null;
  fetched_at: string | null;
}

export interface EarningsKeyDriver {
  label: string;
  value: number;
  change: number;
  metric: string;
}

export interface EarningsReport {
  symbol: string;
  id: number;
  period_label: string | null;
  period_start: string | null;
  period_end: string | null;
  report_date: string | null;
  revenue: number | null;
  earnings: number | null;
  eps: number | null;
  revenue_previous: number | null;
  earnings_previous: number | null;
  eps_previous: number | null;
  key_drivers: string; // raw JSON text -- parse with JSON.parse() as EarningsKeyDriver[]
  status: string | null;
  released_at: string | null;
  dividend_action: string | null;
  dividend_yield_before: number | null;
  dividend_yield_after: number | null;
  revenue_surprise: number | null;
  earnings_surprise: number | null;
  reaction: {
    r_15m: number | null;
    r_1h: number | null;
    r_4h: number | null;
    r_24h: number | null;
    r_72h: number | null;
    vol_ratio_1h: number | null;
  } | null;
}

/** Aggregate earnings event study -- backs /api/admin/stocks/earnings/study
 * and the Structure tab's Earnings Reaction panel. `n` is one ~21-day
 * rotation cycle so far; correlations are null below 3 complete pairs. */
export interface StockEarningsStudy {
  n: number;
  correlations: { r_1h: number | null; r_24h: number | null; r_72h: number | null };
  by_sign: {
    negative: { n: number; r_1h: number | null; r_24h: number | null; r_72h: number | null };
    positive: { n: number; r_1h: number | null; r_24h: number | null; r_72h: number | null };
  };
  vol_ratio_1h_mean: number | null;
  points: {
    symbol: string;
    report_date: string | null;
    surprise: number;
    r_1h: number | null;
    r_24h: number | null;
    r_72h: number | null;
    vol_ratio_1h: number | null;
  }[];
}

export interface GemPrice {
  gem_type: string;
  fetched_at: string;
  current_price: number | null;
  base_price: number | null;
  fair_value: number | null;
  price_ratio: number | null;
  premium_percent: number | null;
  change: number | null;
  condition: string | null;
  description: string | null;
  sell_bonus_percent: number | null;
  effective_sell_price: number | null;
  reserve_cash: number | null;
  reserve_gems: number | null;
  volume_today: number | null;
  trades_today: number | null;
  processing_time: number | null;
}

export type GemEvent =
  | { kind: 'condition'; fetched_at: string; from: string; to: string }
  | { kind: 'gem-premium'; fetched_at: string; from: number; to: number }
  | { kind: 'gem-exit-cost'; fetched_at: string; from: number; to: number }
  | { kind: 'gem-reserve'; fetched_at: string; field: 'reserve_cash' | 'reserve_gems'; from: number; to: number };

export interface GemPriceHistoryPoint {
  timestamp: string;
  price: number | null;
  high: number | null;
  low: number | null;
  volume: number | null;
}

export interface GemDetailResponse {
  latest: GemPrice;
  history: GemPriceHistoryPoint[];
  stats: { price_zscore: ZScore | null };
}

export interface GemIndexPoint {
  fetched_at: string;
  total_reserve_cash: number | null;
  total_volume_today: number | null;
  price_index: number | null;
}

export interface GemStructurePremium {
  current_pct: number | null;
  mean_pct: number | null;
  persistence: number | null;
  half_life_hours: number | null;
  observations: number;
  ready: boolean;
}

export interface GemStructurePremiumVolatility {
  one_hour_std_pct: number | null;
  observations: number;
  ready: boolean;
}

export interface GemStructureExitCost {
  current_pct: number | null;
  mean_pct: number | null;
  p95_pct: number | null;
  observations: number;
  ready: boolean;
}

export interface GemStructureDrift {
  fair_value_per_day: number | null;
  current_price_per_day: number | null;
  deviation_rmse_pct: number | null;
  observations: number;
  ready: boolean;
}

export interface GemStructureConditionTransition {
  from: string;
  to: string;
  count: number;
  last_at: string;
}

export interface GemStructureCondition {
  current: string | null;
  transitions: GemStructureConditionTransition[];
  observations: number;
  ready: boolean;
  variation_observed: boolean;
}

export interface GemStructureWeekday {
  weekday_num: number;
  weekday: string;
  observations: number;
  mean_return_pct: number | null;
  median_return_pct: number | null;
  return_std_pct: number | null;
}

export interface GemStructureGem {
  gem_type: string;
  premium: GemStructurePremium;
  premium_volatility: GemStructurePremiumVolatility;
  exit_cost: GemStructureExitCost;
  drift: GemStructureDrift;
  condition: GemStructureCondition;
  weekday: GemStructureWeekday[];
  weekday_ready: boolean;
}

export interface GemStructureCorrelationPair {
  left: string;
  right: string;
  value: number | null;
  observations: number;
}

export interface GemStructureCorrelation {
  observations: number;
  ready: boolean;
  pairs: GemStructureCorrelationPair[];
}

export interface GemStructureResponse {
  gems: GemStructureGem[];
  correlation: GemStructureCorrelation;
}

export interface GemReserveIdentityGem {
  gem_type: string;
  residual_mean_pct: number | null;
  residual_std_pct: number | null;
  residual_max_abs_pct: number | null;
  observations: number;
  span_days: number | null;
  ready: boolean;
}

export interface GemReserveIdentityResponse {
  gems: GemReserveIdentityGem[];
}

export interface GemStockSectorCorrelationGem {
  gem_type: string;
  lag0_correlation: number | null;
  best_lag_buckets: number;
  best_lag_correlation: number | null;
  bucket_minutes: number;
  observations: number;
  ready: boolean;
}

export interface GemStockSectorCorrelationResponse {
  gems: GemStockSectorCorrelationGem[];
}

export interface GemCommoditiesSnapshot {
  gem_type: string;
  fetched_at: string;
  change_24h: number | null;
  change_7d: number | null;
  change_30d: number | null;
  market_condition: string | null;
  pool_health: number | null;
  pool_gems: number | null;
  pool_cash: number | null;
  volume_24h_marketplace: number | null;
  volume_24h_pawn: number | null;
  volume_24h_pool: number | null;
  volume_today: number | null;
  trades_today: number | null;
  period_volume_current_30d: number | null;
  period_volume_previous_30d: number | null;
  period_volume_avg_3mo: number | null;
  period_volume_change: number | null;
  period_volume_vs_avg: number | null;
  /** Always null since 2026-11-27 (no longer stored). */
  sparkline: string | null;
  price: number | null;
  fair_value: number | null;
  price_ratio: number | null;
}

export interface PawnRateSnapshot {
  fetched_at: string;
  pawn_rate: number | null;
  pawn_rate_percent: number | null;
  max_rate: number | null;
  market_condition: string | null;
  pool_balance: number | null;
  target_balance: number | null;
  pool_health: number | null;
  max_withdraw_ratio: number | null;
  total_deposited: number | null;
  total_withdrawn: number | null;
}

export interface GemSupplySnapshot {
  fetched_at: string;
  snapshot_time: string | null;
  total_raw: number | null;
  total_revealed: number | null;
  currently_processing: number | null;
  mined_24h: number | null;
  processed_24h: number | null;
}

export interface EconomyPawnPoolPoint {
  fetched_at: string;
  pawn_pool_rate: number | null;
  pawn_pool_condition: string | null;
  pawn_pool_price_ratio: number | null;
  pawn_pool_balance: number | null;
}

export interface PawnHistory {
  pawnRate: PawnRateSnapshot[];
  supply: GemSupplySnapshot[];
  economyPawnPool: EconomyPawnPoolPoint[];
}

export interface EconomySnapshot {
  fetched_at: string;
  money_supply_current: number | null;
  money_supply_change: number | null;
  total_assets: number | null;
  notional_assets: number | null;
  asset_ratio: number | null;
  paper_premium: number | null;
  active_players_24h: number | null;
  active_players_7d: number | null;
  volume_marketplace: number | null;
  volume_pawn: number | null;
  volume_transfers: number | null;
  volume_total: number | null;
  shorts_total_interest: number | null;
  dividend_pools_balance: number | null;
  dividend_pools_deposited: number | null;
  dividend_pools_distributed: number | null;
  pawn_pool_balance: number | null;
  pawn_pool_target_balance: number | null;
  pawn_pool_rate: number | null;
  pawn_pool_condition: string | null;
  pawn_pool_price_ratio: number | null;
  pawn_pool_deposited: number | null;
  pawn_pool_withdrawn: number | null;
  mining_total_output: number | null;
  mining_change: number | null;
  processing_throughput_24h: number | null;
  processing_change: number | null;
  labor_open_jobs: number | null;
  labor_employed_workers: number | null;
  labor_change: number | null;
  snapshot_date: string | null;
}

export interface AdminTrackingResponse {
  players: TrackedPlayerSnapshot[];
  tokens: TokenDetail[];
}

export interface TokenDetail {
  ticker: string;
  fetched_at: string;
  price: number | null;
  pool_elix: number | null;
  supply: number | null;
  burned: number | null;
  cloak: number;
  status: string | null;
  created_at: string | null;
  lock: string | null;
  locked_until: string | null;
  withdrawable_elix: number | null;
  secured_elix: number | null;
}

export interface DexTrade {
  at: string;
  trader: string | null;
  anonymous: number;
  buyback: number;
  side: 'buy' | 'sell';
  ticker: string;
  token_amount: number | null;
  elix_amount: number | null;
  price: number | null;
}

export interface TokenOwnerTrade extends DexTrade {
  attribution: 'named' | 'buyback_mechanic';
  est_tax_elix: number | null;
  est_burn_elix: number | null;
  est_basis: 'current_rate' | 'unavailable';
}

export type TokenOwnerActivity =
  | {
      available: false;
      reason: 'cloaked' | 'unknown' | 'fetch_failed';
    }
  | {
      available: true;
      owner: string;
      coverage: { since: string | null; trade_count: number };
      trades: TokenOwnerTrade[];
      buyback_spend_elix: number;
      vested_allocation: {
        total: number | null;
        claimed: number | null;
        claimable: number | null;
        vest_start: string | null;
        vest_days: number | null;
        vested_now: number | null;
      };
      creator_stats: {
        creator_pct: number | null;
        creator_burned: number | null;
        buyback_count: number | null;
        last_buyback_at: string | null;
      };
      cost_basis?: {
        positions: {
          symbol: string;
          quantity: number;
          avg_cost: number;
          current_price: number | null;
          unrealized_pnl: number | null;
        }[];
        totals: {
          realized_pnl: number;
          unrealized_pnl: number | null;
          trade_count: number;
        };
      };
      pnl_unavailable_reason?: 'predates_collection';
      buybacks_since_last_view?: {
        recent_buybacks: TokenOwnerTrade[];
        unaccounted: { count: number; burned: number };
        since: string;
      };
      fees: {
        est_tax_generated_elix: number | null;
        est_burn_generated_elix: number | null;
        basis: 'current_rate' | 'unavailable';
        swap_tax_bps: number | null;
        burn_bps: number | null;
      };
    };

export interface ElixTrade {
  at: string;
  trader: string | null;
  side: 'buy' | 'sell';
  elix: number | null;
  cash: number | null;
}

export interface FeedApiRow {
  kind: 'dex' | 'elix' | 'creation';
  at: string;
  trader: string | null;
  side: 'buy' | 'sell' | null;
  ticker: string;
  anonymous: number;
  buyback: number;
  token_amount: number | null;
  elix_amount: number | null;
  price: number | null;
  elix: number | null;
  cash: number | null;
}

export interface CreationEvent {
  ticker: string;
  created_at: string;
  detected_at: string;
}

export interface FeedPageResponse {
  rows: FeedApiRow[];
  total: number;
  page: number;
  limit: number;
  /** True for a non-Pro viewer -- `rows` is capped to a short free preview
   * regardless of the requested page/limit (see app.py's feed()). */
  locked: boolean;
}

export interface AnonymousTradeCandidate {
  username: string;
  confidence_pct: number;
}

export interface AnonymousTradeRow {
  at: string;
  side: 'buy' | 'sell';
  ticker: string;
  token_amount: number | null;
  elix_amount: number | null;
  price: number | null;
  status: 'matched' | 'ambiguous' | 'no_match';
  candidates: AnonymousTradeCandidate[];
}

export interface AnonymousTradesResponse {
  rows: AnonymousTradeRow[];
  total: number;
  page: number;
  limit: number;
}

export interface PaymentTransaction {
  id: number;
  direction: 'in' | 'out';
  purpose: string;
  kind: string;
  amount: number;
  ticker: string | null;
  transfer_request_id: string | null;
  external_ref: string | null;
  playfab_id: string | null;
  display_name: string | null;
  memo: string | null;
  status: string;
  created_at: string;
  settled_at: string | null;
}

export interface AdminPayoutRequest {
  kind: 'elix' | 'token';
  ticker?: string;
  playfab_id: string;
  amount: number;
  idempotency_key: string;
  memo?: string;
}

export interface PaymentTransactionsResponse {
  rows: PaymentTransaction[];
  total: number;
  page: number;
  limit: number;
}

export interface BasicStats {
  min: number;
  max: number;
  avg: number;
  stdev: number;
}

export interface ZScore {
  zscore: number;
  mean: number;
  stdev: number;
}

export interface LinearProjection {
  slope: number;
  projected_next: number;
}

export interface TraderVolume {
  trader: string;
  trades: number;
  elix_volume: number;
}

export interface ElixHolderRow {
  username: string;
  elix_balance: number | null;
  portfolio_elix: number | null;
  fetched_at: string;
}

/** /api/elix-holders: top 10 by raw ELIX and by total portfolio value. */
export interface ElixHoldersResponse {
  elix: ElixHolderRow[];
  portfolio: ElixHolderRow[];
}

export interface HolderRow {
  username: string;
  balance: number;
  price: number | null;
  value_elix: number;
  pct_supply: number | null;
}

export interface TokenChartEvent {
  timestamp: string;
  kind: 'token-creation' | 'buyback' | 'vest-claim';
  label: string;
  detail: string;
}

export interface TokenFullResponse {
  ticker: string;
  price_source: 'dex_feed' | 'top_tokens';
  /** True for a non-Pro viewer -- everything below `current_price` is a Pro
   * teaser: zeroed/empty rather than real data (see app.py's token_full). */
  locked: boolean;
  /** Latest known price, always present regardless of lock -- the hero
   * renders this even when partner_price_history/leaderboard_history are
   * stripped for a non-Pro viewer. */
  current_price: number | null;
  partner_price_history: PartnerPriceHistoryPoint[];
  leaderboard_history: LeaderboardHistoryPoint[];
  latest_detail: TokenDetail | null;
  events: TokenChartEvent[];
  recent_trades: DexTrade[];
  holders: HolderRow[];
  stats: {
    price_pct_change: number | null;
    price_stats: BasicStats | null;
    price_zscore: ZScore | null;
    price_projection: LinearProjection | null;
    trade_counts: { buys: number; sells: number; total: number };
    avg_trade_size_elix: number | null;
    /** Per-timeframe Buys/Sells/Avg trade size, keyed by TimeframeKey (see
     * lib/timeframe.ts) -- backs the Trade Stats card's pill selector.
     * "ALL" always equals trade_counts/avg_trade_size_elix above. */
    trade_stats_by_window: Record<string, { trade_counts: { buys: number; sells: number; total: number }; avg_trade_size_elix: number | null }>;
    top_traders: TraderVolume[];
  };
}

export interface TickerVolume {
  ticker: string;
  trades: number;
  elix_volume: number;
}

export interface PlayerRenameCandidate {
  old_username: string;
  canonical_username: string;
  status: 'pending' | 'approved' | 'rejected';
  confidence_pct: number;
  balance_match_pct: number | null;
  name_similarity_pct: number | null;
  detected_at: string;
  reviewed_at: string | null;
  reviewed_by: string | null;
  /** Verdict from PlayFab-id sightings only; null until first computed. */
  id_verdict: RenameIdVerdict | null;
  /** Plain-language reason for the verdict (never contains an id). */
  id_evidence: string | null;
  id_checked_at: string | null;
  /** Applied cut-over, YYYY-MM-DDTHH:MM:SS UTC: the old name belongs to its new holder from then on. */
  valid_until: string | null;
  proposed_valid_until: string | null;
}

export type RenameIdVerdict = 'same_account' | 'different_accounts' | 'unknown';

/** GET /api/admin/player-ids (owner-only): one PlayFab id with its current and past names. */
export interface PlayerIdEntry {
  playfab_id: string;
  current_name: string;
  current_on_obsidian: boolean;
  first_seen: string;
  last_seen: string;
  sources: string[];
  past_names: { name: string; first_seen: string; last_seen: string; on_obsidian: boolean }[];
}

export interface PlayerRenameCheckResult {
  confidence_pct: number;
  balance_match_pct: number | null;
  name_similarity_pct: number | null;
  existing_link: PlayerRenameCandidate | null;
  inserted: boolean;
  id_verdict: RenameIdVerdict;
  id_evidence: string;
}

export interface PlayerFullResponse {
  username: string;
  live: boolean;
  /** Approved former in-game names merged into this player (Task 4). Empty
   * when the player has never been renamed. */
  past_usernames?: string[];
  /** True for a non-Pro viewer -- everything below `current` is a Pro
   * teaser: zeroed/empty rather than real data (see app.py's player_full). */
  locked: boolean;
  current: {
    elix_balance: number | null;
    portfolio_elix: number | null;
    fetched_at: string;
  };
  portfolio_history: PlayerSnapshot[];
  holdings: PlayerHolding[];
  recent_dex_trades: DexTrade[];
  recent_elix_trades: ElixTrade[];
  /** Null when the player has no non-anonymous dex trades, or for a locked (non-Pro) view. */
  realized_pnl?: RealizedPnlSummary | null;
  stats: {
    portfolio_pct_change: number | null;
    portfolio_stats: BasicStats | null;
    portfolio_zscore: ZScore | null;
    portfolio_projection: LinearProjection | null;
    balance_pct_change: number | null;
    trade_counts: { dex: number; elix: number };
    elix_in: number;
    elix_out: number;
    net_elix_flow: number;
    favorite_tokens: TickerVolume[];
  };
}

/** /api/public/landing-stats -- the one curated payload the logged-out
 * landing page is allowed to read. Deliberately a small hand-picked subset,
 * NOT StatusResponse (which carries payments-ops fields). */
export interface LandingStatsResponse {
  /** null on a DB with no snapshots yet (db.data_collection_start). */
  data_since: string | null;
  snapshots_collected: number;
  top_tokens: { ticker: string; price: number | null; pct_change_1d: number | null }[];
}

export interface StatusResponse {
  snapshots_collected: number;
  poll_interval_seconds: number;
  latest: Snapshot | null;
  partner_api_configured: boolean;
  refunds_in_flight: number;
  refunds_failed: number;
}

/** Shared shape for the Footer's mode-aware "N snapshots" readout
 * (issue #309) -- /api/admin/stocks/status and /api/admin/gems/status
 * both return this trimmed-down subset of StatusResponse. */
export interface ModeStatusResponse {
  snapshots_collected: number;
  poll_interval_seconds: number;
}

/** /api/admin/stocks/coverage -- per-day poll-completeness for the stock
 * trade and price sweeps (see db.stock_poll_coverage). `completeness` is
 * null on days with no recorded runs. */
export interface CoverageDay {
  day: string;
  runs: number;
  ok: number;
  gaps: number;
  truncated: number;
  completeness: number | null;
}

export interface CoverageResponse {
  trades: CoverageDay[];
  prices: CoverageDay[];
  expected_per_day: { trades: number; prices: number };
}

/** /api/search -- only ever finds a coin/player that's been observed
 * trading at least once (see db.py's known_tickers()/known_players()),
 * not every coin/player that exists in the game -- there's no upstream
 * directory endpoint for either. */
export interface SearchResponse {
  tokens: string[];
  players: string[];
}

export interface LoginStartResponse {
  qr_svg_data_uri: string;
  deep_link: string;
  expires_at: string;
}

export interface LoginStatusResponse {
  status: 'pending' | 'confirmed' | 'denied' | 'expired' | 'no_pending_login';
  is_owner: boolean;
}

export interface SettingsResponse {
  default_mode: string | null;
  default_chart_timeframe: string | null;
  show_event_markers: boolean | null;
  /** Always a usable list from the server (it substitutes the default seven
   * when the column is unset or unparseable), typed nullable only so an
   * older backend build still parses. */
  enabled_chart_timeframes: string[] | null;
}

export interface AuthMeResponse {
  logged_in: boolean;
  is_owner?: boolean;
  is_admin?: boolean;
  has_stock_access?: boolean;
  has_gem_access?: boolean;
  has_secret_access?: boolean;
  playfab_id?: string;
  display_name?: string | null;
  is_pro?: boolean;
  pro_expires_at?: string | null;
  viewing_as_demo?: boolean;
  can_demo_view?: boolean;
}

export interface SetDisplayNameResponse {
  display_name: string;
}

export interface LoginEvent {
  playfab_id: string;
  is_owner: boolean;
  method: 'transfer' | 'admin';
  created_at: string;
  display_name: string | null;
  aka: string[];
}

export interface ActionLogEntry {
  playfab_id: string;
  real_playfab_id: string | null;
  is_owner: boolean;
  method: 'POST' | 'PUT' | 'PATCH' | 'DELETE';
  path: string;
  status_code: number;
  created_at: string;
  display_name: string | null;
}

export interface RegisteredAccount {
  playfab_id: string;
  last_login_at: string;
  display_name: string | null;
  aka: string[];
  is_admin: boolean;
  has_stock_access: boolean;
  has_gem_access: boolean;
  has_secret_access: boolean;
  is_owner: boolean;
  pro_expires_at: string | null;
}

export interface AdminLoginResponse {
  logged_in: true;
  is_owner: true;
}

export interface ProCheckoutResponse {
  request_id: string;
  deep_link: string;
  qr_svg_data_uri: string;
  expires_at: string;
  amount_elix: number;
  plan: 'day' | 'week' | 'month';
}

/** One cash-anchored plan from GET /api/pro/plans; `elix` is the site's
 * ELIX price at the live rate (rounded up to 3 significant figures). */
export interface ProPlanQuote {
  plan: 'day' | 'week' | 'month';
  cash: number;
  days: number;
  elix: number;
}

export interface ProPlansResponse {
  plans: ProPlanQuote[];
  elix_price: number;
  as_of: string;
}

export interface ProCheckoutStatusResponse {
  status: 'pending' | 'confirmed' | 'expired';
  expires_at: string | null;
}

export interface DemoViewResponse {
  viewing_as_demo: boolean;
}

export interface ProAdjustResponse {
  pro_expires_at: string | null;
}

export interface Notification {
  id: number;
  type: string;
  message: string;
  created_at: string;
  read_at: string | null;
}

export interface NotificationsResponse {
  items: Notification[];
  unread_count: number;
}

export interface NotificationsPageResponse {
  rows: Notification[];
  total: number;
  page: number;
  limit: number;
}

export interface StockTrade {
  // Unlike every other field here, `id` stays non-nullable -- it's the
  // SQLite PRIMARY KEY (db.py's stock_trade_feed), genuinely never null
  // in practice, unlike the other columns which are all nullable
  // business-data columns store_stock_trades() writes without validation.
  id: number;
  at: string | null;
  stock_id: string | null;
  symbol: string | null;
  trader_name: string | null;
  trader_type: string | null;
  side: 'buy' | 'sell' | null;
  quantity: number | null;
  price: number | null;
  price_impact: number | null;
  price_after: number | null;
}

export interface StockTradeFeedResponse {
  rows: StockTrade[];
  total: number;
  page: number;
  limit: number;
  data_quality: StockDataQuality;
}

/** `avg_price_impact`/`net_flow` (idea #3,
 * the internal design notes, "who's the
 * market maker vs. the noise trader") -- avg_price_impact is a plain mean
 * of the upstream-supplied price_impact magnitude; net_flow is
 * notional-weighted buy-minus-sell as a fraction of total notional
 * (-1..1), direction derived from price vs. price_after (not the trade
 * feed's `side` field, same house-perspective-inversion fix as
 * StockOrderFlow -- this dataset is 99.93% AI trades, so the inversion
 * applies here too). Both null when a persona has no trades with the
 * needed fields. */
export interface StockTraderSummary {
  trader_type: string;
  trader_name: string | null;
  trade_count: number;
  avg_price_impact: number | null;
  net_flow: number | null;
  /** Price-impact decay (idea #298): fraction of a big trade's initial
   * price move still held 10 trades later, market-wide, median across
   * this persona's qualifying trades in the trailing window. 1.0 = fully
   * held, 0 = fully reverted, negative = overshoot into reversal, >1 =
   * continuation. Null when this persona had no qualifying (top-1%-
   * notional/symbol) trades in the window. */
  median_frac_retained: number | null;
  impact_event_count: number;
}

export interface StockTraderListResponse {
  traders: StockTraderSummary[];
  since: string | null;
  impact_persistence_since: string | null;
  data_quality: StockDataQuality;
}

// Persona drift monitor (B1): each persona's latest complete day for a
// metric vs. its own trailing mean ±2σ. `z` can be null when the trailing
// std is zero/undefined upstream -- keep it nullable.
export interface PersonaDriftMetric {
  latest: number | null;
  trail_mean: number | null;
  trail_std: number | null;
  z: number | null;
  out_of_band: boolean;
}

export type PersonaDriftFlag = 'ok' | 'watch' | 'drift' | 'insufficient';

export interface PersonaDriftSummaryRow {
  trader_type: string;
  trader_name: string;
  fade: boolean | null;
  flag: PersonaDriftFlag;
  metrics: Record<'buy_share' | 'mean_impact_bps' | 'iat_cv' | 'symbols', PersonaDriftMetric>;
}

export interface PersonaDriftDay {
  trader_type: string;
  day: string;
  n: number;
  buy_share: number | null;
  mean_impact_bps: number | null;
  iat_cv: number | null;
  symbols: number;
}

export interface PersonaDriftResponse {
  personas: PersonaDriftSummaryRow[];
  since: string | null;
  incomplete_days: string[];
}

/** Net signed order flow by AI persona over a rolling window, in percent
 * of outstanding shares (buy +, sell −). `by_persona` is summed across
 * symbols and sorted most-negative-first; `by_symbol` is the same figure
 * split per ticker. Backs /api/admin/stocks/persona-flow. */
export interface StockPersonaNetFlow {
  window_hours: number;
  since: string;
  by_persona: { trader_type: string; net_flow_pct: number; buy_share: number | null; n: number }[];
  by_symbol: Record<string, { trader_type: string; net_flow_pct: number }[]>;
}

export interface StockTraderDetailResponse {
  trader_type: string;
  trader_name: string | null;
  trade_count: number;
  avg_price_impact: number | null;
  net_flow: number | null;
  median_frac_retained: number | null;
  impact_event_count: number;
  impact_persistence_since: string | null;
  recent_trades: StockTrade[];
  since: string | null;
  data_quality: StockDataQuality;
  drift_history: PersonaDriftDay[];
  drift: PersonaDriftSummaryRow | null;
}

export interface StarredResponse {
  tokens: string[];
  players: string[];
}

export interface StarredRecentTrade {
  at: string;
  trader: string;
  side: string | null;
  token_amount: number | null;
  price: number | null;
}

export interface TokenStarredRow {
  ticker: string;
  name: string;
  price: number | null;
  pct_change_1h: number | null;
  pct_change_1d: number | null;
  pct_change_7d: number | null;
  pct_change_30d: number | null;
  liquidity_elix: number | null;
  price_history: { at: string; price: number | null }[];
  recent_trades: StarredRecentTrade[];
}

export interface StarredHolding {
  ticker: string;
  name: string;
  value_elix: number | null;
  pct_change_1d: number | null;
  pct_of_portfolio: number | null;
}

export interface PlayerStarredRow {
  username: string;
  portfolio_elix: number | null;
  portfolio_pct_change_1h: number | null;
  portfolio_pct_change: number | null;
  portfolio_pct_change_7d: number | null;
  top_holdings: StarredHolding[];
  portfolio_history: { at: string; portfolio_elix: number | null }[];
}

export interface StarredDashboardResponse {
  tokens: TokenStarredRow[];
  players: PlayerStarredRow[];
  as_of: string;
}


// --- #472 SLICE: structure types ---
/** GET /api/obsidian/structure (#472) -- daily-bar analytics built from
 * dex_feed. Ranked lists are teaser+Pro: non-Pro get the first 5 `rows`
 * (the rest withheld server-side), `total` is always the full count. */
export interface ObsidianTeaser<T> {
  rows: T[];
  total: number;
  locked: boolean;
}

/** Same shape as the stock rows so the stock chart components render it;
 * `realized_vol` is the stdev of gap-scaled daily log returns. */
export interface ObsidianVolatilityPoint extends StockVolatilityPoint {
  realized_vol: number;
}

export interface ObsidianStructureResponse {
  /** Non-Pro get the top-5-volume eligible tickers' 5x5; Pro the full set
   * (capped at `metadata.max_matrix_tickers`). `total` is the Pro size. */
  correlation: StockCorrelation & { total: number; locked: boolean };
  anomalies: ObsidianTeaser<StockAnomalyPoint>;
  volatility: ObsidianTeaser<ObsidianVolatilityPoint>;
  metadata: {
    tickers_total: number;
    tickers_eligible: number;
    tickers_matrix_eligible: number;
    min_trades: number;
    min_traded_days: number;
    max_matrix_tickers: number;
    min_vol_returns: number;
    vol_recent_days: number;
    vol_baseline_days: number;
    days: number;
    window_start: string | null;
    window_end: string | null;
  };
}
// --- END SLICE: structure types ---


// --- #472 SLICE: health types ---
export type HealthStage = 'launching' | 'active' | 'fading' | 'dead' | 'rugged';
export type HealthTier = 'low' | 'elevated' | 'high';

/** One fired rule; negative weight = mitigating. */
export interface HealthFactor {
  id: string;
  label: string;
  weight: number;
}

/** One token on the /obsidian/health board -- heuristic risk flags, not predictions. */
export interface HealthToken {
  ticker: string;
  risk_score: number;
  tier: HealthTier;
  stage: HealthStage;
  factors: HealthFactor[];
  missing_inputs: string[];
  status: string | null;
  lock: string | null;
  pool_elix: number | null;
  pool_change_1h: number | null;
  pool_change_6h: number | null;
  pool_change_24h: number | null;
  pool_change_7d: number | null;
  created_at: string | null;
  age_days: number | null;
  last_trade_at: string | null;
  days_since_trade: number | null;
  trades_7d: number;
  trades_prior_7d: number;
  health_score: number | null;
  health_tier: string | null;
  flags: unknown[];
  holder_count: number | null;
  effective_holders: number | null;
  active_traders_24h: number | null;
  creator_pct: number | null;
  swap_tax_bps: number | null;
  creator_burned: number | null;
  claimable: number | null;
  vest_unclaimed_frac: number | null;
}

/** GET /api/obsidian/health -- summary/rules are free; `board` is a Pro teaser. */
export interface ObsidianHealthResponse {
  generated_at: string;
  summary: {
    total: number;
    by_stage: Record<HealthStage, number>;
    by_tier: Record<HealthTier, number>;
  };
  rules: HealthFactor[];
  board: { rows: HealthToken[]; total: number; locked: boolean };
}
// --- END SLICE: health types ---


// --- #472 SLICE: traders types ---
/** One player's average-cost realized P&L over dex_feed since collection
 * began (obsidian_traders.py). Only basis-covered sells realize P&L;
 * `unmatched_sell_elix` is sell volume with no tracked cost basis. */
export interface RealizedPnlSummary {
  trader: string;
  realized_pnl_elix: number;
  buy_volume_elix: number;
  sell_volume_elix: number;
  trades: number;
  tokens_traded: number;
  closing_sells: number;
  win_rate_pct: number | null;
  best_token: { ticker: string; realized_pnl_elix: number } | null;
  worst_token: { ticker: string; realized_pnl_elix: number } | null;
  unmatched_sell_elix: number;
  basis_coverage_pct: number | null;
}

/** app.py's _pro_teaser shape: non-Pro get the first rows, `total` is the full count. */
export interface ObsidianTradersList {
  rows: RealizedPnlSummary[];
  total: number;
  locked: boolean;
}

/** /api/obsidian/traders */
export interface ObsidianTradersResponse {
  since: string | null;
  gainers: ObsidianTradersList;
  losers: ObsidianTradersList;
}
// --- END SLICE: traders types ---

/** /api/obsidian/{smart-money,flow,launches,whales} (obsidian_reports.py):
 * one _pro_teaser list plus when it was built. */
export interface ObsidianReport<T> extends ObsidianTeaser<T> {
  generated_at: string;
}

/** A dex trade in the last 24h by one of the top-10 realized-P&L traders. */
export interface SmartMoneyRow {
  trader: string;
  rank: number;
  realized_pnl_elix: number;
  ticker: string;
  side: 'buy' | 'sell';
  elix_amount: number;
  at: string;
}

/** Last-24h buy/sell ELIX per token, buybacks excluded. */
export interface FlowRow {
  ticker: string;
  buys_elix: number;
  sells_elix: number;
  net_elix: number;
  trades: number;
}

/** A token created in the window, with obsidian_health's metrics. */
export interface LaunchRow {
  ticker: string;
  created_at: string;
  holders: number | null;
  pool_elix: number | null;
  /** null = no liquidity snapshot yet */
  locked: boolean | null;
  /** 0..1 fraction */
  creator_pct: number | null;
  swap_tax_bps: number | null;
  risk_score: number;
  tier: HealthTier;
}

/** A named dex trade at or above the ELIX threshold in the last 24h. */
export interface WhaleRow {
  at: string;
  trader: string;
  ticker: string;
  side: 'buy' | 'sell';
  elix_amount: number;
}

/** One game-reported hourly bar (GET /terminal/history, stock_hourly_bars).
 * `player_net` / `institutional_net` are the game's own signed net cash flow
 * for that hour; `period_start` is ISO UTC. */
export interface StockHourlyBar {
  period_start: string;
  close: number | null;
  trades: number | null;
  volume: number | null;
  buy_volume: number | null;
  sell_volume: number | null;
  institutional_net: number | null;
  player_net: number | null;
}

/** Stock, token and ELIX candles -- hourly, oldest first. */
export interface CandlesResponse {
  candles: CandleRow[];
}

/** /api/admin/stocks/<symbol>/hourly-flow -- non-Pro get the last 24 bars. */
export interface StockHourlyFlowResponse {
  bars: StockHourlyBar[];
  locked: boolean;
}

/** /api/admin/stocks/flow-split. Non-Pro: index_hourly trimmed to 24h, the
 * 7d columns null, comparison.rows empty, locked true. */
export interface StockFlowSplit {
  symbols: string[];
  index_hourly: { period_start: string; player_net: number | null; institutional_net: number | null }[];
  by_symbol: {
    symbol: string;
    player_net_24h: number | null;
    institutional_net_24h: number | null;
    player_net_7d: number | null;
    institutional_net_7d: number | null;
  }[];
  /** Game player net vs our sampled tape's player net over the same span
   * (since..until) -- tape uses the Price-Associated Player Activity method. */
  comparison: {
    since: string | null;
    until: string | null;
    rows: { symbol: string; game_player_net: number | null; tape_player_net: number; tape_trades: number }[];
  };
  locked: boolean;
}

export interface ObsidianMacroSnapshot {
  fetched_at: string;
  upstream_at: string | null;
  phase: string | null;
  elix_price: number | null;
  elix_change_24h: number | null;
  elix_market_cap: number | null;
  elix_volume_cash_today: number | null;
  elix_trades_today: number | null;
  elix_low_24h: number | null;
  elix_high_24h: number | null;
  entry_fee: number | null;
  exit_fee: number | null;
  supply_genesis: number | null;
  held_by_players: number | null;
  in_pool: number | null;
  in_token_pools: number | null;
  undistributed_airdrop: number | null;
  burned: number | null;
  circulating: number | null;
  bridge_reserve_cash: number | null;
  bridge_reserve_elix: number | null;
  bridge_total_cash_burned: number | null;
  fee_revenue_today: number | null;
  fee_revenue_7d: number | null;
  fee_revenue_30d: number | null;
  live_tokens: number | null;
  total_launched: number | null;
  tvl_elix: number | null;
  volume_elix_24h: number | null;
  launches_7d: number | null;
  holders: number | null;
  active_tokens_24h: number | null;
  airdrop_reserve_elix: number | null;
  airdrop_distributed_elix: number | null;
}

export interface VitrineTreasury {
  at: string;
  elix: number | null;
  from_mint_elix: number | null;
  from_fees_elix: number | null;
  secondary_volume_elix: number | null;
  minted: number | null;
}

/** /api/obsidian/protocol -- latest + vitrine free; history (first snapshot
 * of each hour) is Pro, empty with locked=true otherwise. */
export interface ObsidianProtocolResponse {
  latest: ObsidianMacroSnapshot | null;
  vitrine: VitrineTreasury | null;
  history: Pick<ObsidianMacroSnapshot,
    'fetched_at' | 'elix_price' | 'bridge_reserve_cash' | 'bridge_reserve_elix' | 'fee_revenue_today'
    | 'fee_revenue_30d' | 'held_by_players' | 'in_pool' | 'in_token_pools' | 'burned' | 'holders'
    | 'active_tokens_24h'>[];
  locked: boolean;
}

// --- Obsidian Network boards (relay.elix / names.elix; obsidian_network.py) ---
// Identity fields (`player`, `player_as_of`, `owner_paid_elix`, `earned_since_elix`) are absent for non-Pro.
export interface RelayTopEarner {
  plot: number;
  hub: string | null;
  ring: number | null;
  owner: string;
  player?: string | null;
  paid_elix: number | null;
  est_week_elix: number | null;
  vs_est: number | null;
  owner_paid_elix?: number | null;
  earned_since_elix?: number | null;
}

export interface RelayBestBuy {
  plot: number;
  hub: string | null;
  ring: number | null;
  price_elix: number;
  paid_elix: number | null;
  days_to_repay: number | null;
  seller: string;
}

export interface NetworkRelays {
  generated_at: string;
  collecting_since: string | null;
  closed: boolean;
  headline: {
    paid_last_payout_elix: number | null;
    to_treasury_elix: number | null;
    payout_day: string | null;
    pool_elix: number | null;
    owned: number;
    total: number;
    listed: number;
    cheapest_unsold: { plot: number; price: number; hub: string | null; ring: number | null } | null;
    elix_price_cash: number | null;
  };
  by_hub: { hub: string | null; paid_elix: number; owners_elix: number; treasury_elix: number }[];
  estimate_week_elix: number | null;
  days: { day: string; paid_elix: number | null }[];
  top_earners: ObsidianTeaser<RelayTopEarner>;
  best_buys: ObsidianTeaser<RelayBestBuy>;
}

export interface NameHolder {
  owner: string;
  player?: string | null;
  player_as_of?: string | null;
  names: number;
  spent_elix: number;
}

export interface NameSale {
  name: string;
  seller: string | null;
  buyer: string | null;
  price_elix: number;
  at: string;
  markup: number | null;
}

export interface NameAsk {
  name: string;
  seller: string | null;
  price_elix: number;
  markup: number | null;
}

export interface NetworkNames {
  generated_at: string;
  closed: boolean;
  headline: {
    held_upstream: number | null;
    seen: number;
    owners: number | null;
    listed: number | null;
    cheapest_ask_elix: number | null;
    resales: number;
    resale_volume_elix: number;
    to_treasury_elix: number | null;
    elix_price_cash: number | null;
    linked_owners: number;
    known_held: number;
    known_owners: number;
  };
  prices: Record<string, number> | null;
  head_start_ends_at: string | null;
  coming_free: ObsidianTeaser<{ name: string; held_until: string | null; price_elix: number | null }>;
  holders: ObsidianTeaser<NameHolder>;
  sales: ObsidianTeaser<NameSale>;
  asks: ObsidianTeaser<NameAsk>;
}
// --- END: Obsidian Network boards ---

export interface PlayerElixNames {
  locked: boolean;
  primary_name: string | null;
  as_of: string | null;
  names: { name: string; registered_at: string | null; expires_at: string | null; listing_price_elix: number | null; checked_at: string | null }[];
}
