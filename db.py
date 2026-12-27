import bisect
import difflib
import json
import logging
import math
import re
import sqlite3
import statistics
from contextlib import contextmanager, nullcontext
from datetime import datetime, timedelta, timezone
from typing import NamedTuple

import config
import stats

DB_PATH = config.DB_PATH

logger = logging.getLogger("db")

SCHEMA = """
CREATE TABLE IF NOT EXISTS snapshots (
    at TEXT PRIMARY KEY,
    phase TEXT,
    elix_price REAL,
    pool_elix REAL,
    pool_cash REAL,
    circulating_elix REAL,
    swap_volume_cash_today REAL,
    swap_trades_today INTEGER,
    dex_volume_elix_24h REAL,
    dex_trades_24h INTEGER,
    elix_holders INTEGER,
    elix_top10_pct REAL,
    elix_gini REAL,
    fetched_at TEXT DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS chart_points (
    t TEXT PRIMARY KEY,
    p REAL
);

CREATE TABLE IF NOT EXISTS top_tokens (
    snapshot_at TEXT,
    ticker TEXT,
    name TEXT,
    price REAL,
    liquidity_elix REAL,
    volume_elix REAL,
    holders INTEGER,
    PRIMARY KEY (snapshot_at, ticker)
);

-- `trader` is NOT part of the primary key (see issue #110 /
-- _migrate_dex_feed_trader_key): upstream re-reports a player's *historical*
-- trades under their current username after they rename, so keying on
-- trader made every renamed player's whole trade history duplicate under
-- the new name too. A trade's real identity is at+ticker+side+amounts;
-- `trader` is stored as whichever username was most recently seen for it
-- (see _store_dex_trades' upsert).
CREATE TABLE IF NOT EXISTS dex_feed (
    at TEXT,
    trader TEXT,
    anonymous INTEGER,
    buyback INTEGER,
    side TEXT,
    ticker TEXT,
    token_amount REAL,
    elix_amount REAL,
    price REAL,
    PRIMARY KEY (at, ticker, side, token_amount, elix_amount)
);

-- Same rationale as dex_feed above -- see issue #110.
CREATE TABLE IF NOT EXISTS elix_feed (
    at TEXT,
    trader TEXT,
    side TEXT,
    elix REAL,
    cash REAL,
    PRIMARY KEY (at, side, elix, cash)
);

CREATE TABLE IF NOT EXISTS token_prices (
    ticker TEXT,
    fetched_at TEXT,
    price REAL,
    liquidity_elix REAL,
    circulating REAL,
    status TEXT,
    PRIMARY KEY (ticker, fetched_at)
);

CREATE TABLE IF NOT EXISTS player_snapshots (
    username TEXT,
    fetched_at TEXT,
    elix_balance REAL,
    portfolio_elix REAL,
    PRIMARY KEY (username, fetched_at)
);

CREATE TABLE IF NOT EXISTS player_holdings (
    username TEXT,
    fetched_at TEXT,
    ticker TEXT,
    name TEXT,
    balance REAL,
    price REAL,
    value_elix REAL,
    PRIMARY KEY (username, fetched_at, ticker)
);

CREATE TABLE IF NOT EXISTS player_identity_links (
    old_username TEXT PRIMARY KEY,
    canonical_username TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending',
    confidence_pct REAL NOT NULL,
    balance_match_pct REAL,
    name_similarity_pct REAL,
    detected_at TEXT NOT NULL,
    reviewed_at TEXT,
    reviewed_by TEXT,
    id_verdict TEXT,               -- same_account | different_accounts | unknown (from player_ids only)
    id_evidence TEXT,              -- plain-language sentence; never contains an id
    id_checked_at TEXT,
    valid_until TEXT,              -- owner-applied cut-over, YYYY-MM-DDTHH:MM:SS UTC
    proposed_valid_until TEXT
);
CREATE INDEX IF NOT EXISTS idx_player_identity_links_canonical
    ON player_identity_links(canonical_username, status);

CREATE TABLE IF NOT EXISTS token_detail (
    ticker TEXT,
    fetched_at TEXT,
    price REAL,
    pool_elix REAL,
    supply REAL,
    burned REAL,
    cloak INTEGER,
    status TEXT,
    created_at TEXT,
    lock TEXT,
    locked_until TEXT,
    withdrawable_elix REAL,
    secured_elix REAL,
    PRIMARY KEY (ticker, fetched_at)
);

CREATE TABLE IF NOT EXISTS token_owner_snapshot (
    ticker TEXT,
    fetched_at TEXT,
    deployed_by TEXT,
    cloak INTEGER,
    creator_pct REAL,
    creator_allocation_bps INTEGER,
    creator_burned REAL,
    buyback_count INTEGER,
    last_buyback_at TEXT,
    swap_tax_bps INTEGER,
    burn_bps INTEGER,
    vest_total REAL,
    vest_claimed REAL,
    vest_start TEXT,
    vest_days INTEGER,
    vested_now REAL,
    claimable REAL,
    PRIMARY KEY (ticker, fetched_at)
);

CREATE TABLE IF NOT EXISTS token_creation_events (
    ticker TEXT PRIMARY KEY,
    created_at TEXT,
    detected_at TEXT
);

CREATE TABLE IF NOT EXISTS token_universe (
    ticker TEXT,
    fetched_at TEXT,
    holder_count INTEGER,
    effective_holders INTEGER,
    active_traders_24h INTEGER,
    momentum REAL,
    market_cap_elix REAL,
    real_mcap_elix REAL,
    volume_elix_today REAL,
    trades_total INTEGER,
    change_24h REAL,
    health_tier TEXT,
    health_score REAL,
    health_json TEXT,
    flags_json TEXT,
    features_json TEXT,
    badges_json TEXT,
    PRIMARY KEY (ticker, fetched_at)
);

CREATE TABLE IF NOT EXISTS stock_prices (
    symbol TEXT,
    fetched_at TEXT,
    stock_id TEXT,
    name TEXT,
    sector TEXT,
    price REAL,
    previous_close REAL,
    day_open REAL,
    day_high REAL,
    day_low REAL,
    change REAL,
    change_percent REAL,
    volume REAL,
    trades INTEGER,
    bid REAL,
    ask REAL,
    spread REAL,
    outstanding_shares REAL,
    market_cap REAL,
    ownership_cap REAL,
    liquidity_percent REAL,
    liquidity_healthy INTEGER,
    liquidity_warning INTEGER,
    liquidity_critical INTEGER,
    token_reserve_percent REAL,
    token_reserve_healthy INTEGER,
    token_reserve_warning INTEGER,
    token_reserve_critical INTEGER,
    dividend_yield REAL,
    PRIMARY KEY (symbol, fetched_at)
);

CREATE TABLE IF NOT EXISTS stock_price_history (
    symbol TEXT,
    timestamp TEXT,
    price REAL,
    high REAL,
    low REAL,
    volume REAL,
    PRIMARY KEY (symbol, timestamp)
);

CREATE TABLE IF NOT EXISTS gem_prices (
    gem_type TEXT,
    fetched_at TEXT,
    current_price REAL,
    base_price REAL,
    fair_value REAL,
    price_ratio REAL,
    premium_percent REAL,
    change REAL,
    condition TEXT,
    description TEXT,
    sell_bonus_percent REAL,
    effective_sell_price REAL,
    reserve_cash REAL,
    reserve_gems REAL,
    volume_today REAL,
    trades_today INTEGER,
    processing_time REAL,
    PRIMARY KEY (gem_type, fetched_at)
);

CREATE TABLE IF NOT EXISTS gem_price_history (
    gem_type TEXT,
    timestamp TEXT,
    price REAL,
    high REAL,
    low REAL,
    reserve_cash REAL,
    reserve_gems REAL,
    volume REAL,
    PRIMARY KEY (gem_type, timestamp)
);

CREATE TABLE IF NOT EXISTS stock_trade_feed (
    id INTEGER,
    at TEXT,
    stock_id TEXT,
    symbol TEXT,
    trader_name TEXT,
    trader_type TEXT,
    side TEXT,
    quantity REAL,
    price REAL,
    price_impact REAL,
    price_after REAL,
    PRIMARY KEY (id)
);

CREATE TABLE IF NOT EXISTS stock_poll_runs (
    feed TEXT,
    fetched_at TEXT,
    success INTEGER NOT NULL,
    response_rows INTEGER NOT NULL DEFAULT 0,
    inserted_rows INTEGER NOT NULL DEFAULT 0,
    oldest_id INTEGER,
    newest_id INTEGER,
    id_gap INTEGER NOT NULL DEFAULT 0,
    truncated INTEGER NOT NULL DEFAULT 0,
    error TEXT,
    PRIMARY KEY (feed, fetched_at)
);

-- Statistical process control for the stock economy -- see
-- the internal design notes.
-- APPEND-ONLY: a recompute inserts a new row with a fresh computed_at, it
-- never updates an existing one, so "the baseline as of date X" stays
-- recoverable and every past check is reproducible against the band that
-- was live when it ran.
CREATE TABLE IF NOT EXISTS stock_baselines (
    metric TEXT NOT NULL,
    scope TEXT NOT NULL,
    computed_at TEXT NOT NULL,
    baseline_value REAL,
    lower REAL,
    upper REAL,
    window_start TEXT,
    window_end TEXT,
    mode TEXT NOT NULL,
    sample_n INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (metric, scope, computed_at)
);

CREATE TABLE IF NOT EXISTS baseline_checks (
    metric TEXT NOT NULL,
    scope TEXT NOT NULL,
    checked_at TEXT NOT NULL,
    observed REAL,
    baseline REAL,
    z_or_ratio REAL,
    status TEXT NOT NULL,
    PRIMARY KEY (metric, scope, checked_at)
);

CREATE TABLE IF NOT EXISTS earnings_reports (
    symbol TEXT,
    id INTEGER,
    period_label TEXT,
    period_start TEXT,
    period_end TEXT,
    report_date TEXT,
    revenue REAL,
    earnings REAL,
    eps REAL,
    revenue_previous REAL,
    earnings_previous REAL,
    eps_previous REAL,
    key_drivers TEXT,
    status TEXT,
    released_at TEXT,
    dividend_action TEXT,
    dividend_yield_before REAL,
    dividend_yield_after REAL,
    PRIMARY KEY (symbol, id)
);

CREATE TABLE IF NOT EXISTS earnings_upcoming (
    symbol TEXT PRIMARY KEY,
    period_label TEXT,
    report_date TEXT,
    fetched_at TEXT
);

CREATE TABLE IF NOT EXISTS elix_tiers (
    at TEXT PRIMARY KEY,
    total REAL,
    t1 REAL,
    t2_10 REAL,
    t11_50 REAL,
    rest REAL
);

CREATE TABLE IF NOT EXISTS liquidity_security (
    at TEXT PRIMARY KEY,
    pooled_elix REAL,
    secured_elix REAL,
    live_tokens INTEGER,
    vaulted_tokens INTEGER,
    timelocked_tokens INTEGER
);

CREATE TABLE IF NOT EXISTS login_requests (
    transfer_request_id TEXT PRIMARY KEY,
    nonce TEXT NOT NULL UNIQUE,
    status TEXT NOT NULL DEFAULT 'pending',
    playfab_id TEXT,
    refund_status TEXT NOT NULL DEFAULT 'not_applicable',
    refund_attempts INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    resolved_at TEXT
);

CREATE TABLE IF NOT EXISTS pro_subscriptions (
    playfab_id TEXT PRIMARY KEY,
    expires_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS pro_purchases (
    transfer_request_id TEXT PRIMARY KEY,
    playfab_id TEXT NOT NULL,
    plan TEXT NOT NULL,
    amount_elix REAL NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending',
    created_at TEXT NOT NULL,
    confirmed_at TEXT
);

-- `status` field: 'in' (transfer request) rows: created → confirmed | denied | expired;
-- 'out' (payout) rows: paid | error (never 'failed'; 'error' = no success response, outcome indeterminate).
CREATE TABLE IF NOT EXISTS payment_transactions (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    direction      TEXT NOT NULL,
    purpose        TEXT NOT NULL,
    kind           TEXT NOT NULL,
    amount         REAL NOT NULL,
    ticker         TEXT,
    transfer_request_id TEXT,
    external_ref   TEXT,
    playfab_id     TEXT,
    memo           TEXT,
    status         TEXT NOT NULL,
    raw_response   TEXT,
    created_at     TEXT NOT NULL,
    settled_at     TEXT
);

CREATE TABLE IF NOT EXISTS pro_grant_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    playfab_id TEXT NOT NULL,
    delta_days INTEGER NOT NULL,
    actor TEXT NOT NULL,
    at TEXT NOT NULL,
    note TEXT
);


CREATE TABLE IF NOT EXISTS notifications (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    playfab_id TEXT NOT NULL,
    type TEXT NOT NULL,
    message TEXT NOT NULL,
    created_at TEXT NOT NULL,
    read_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_notifications_playfab_id ON notifications(playfab_id, id DESC);

CREATE TABLE IF NOT EXISTS auth_sessions (
    session_id TEXT PRIMARY KEY,
    playfab_id TEXT NOT NULL,
    is_owner INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    expires_at TEXT NOT NULL,
    view_as_demo INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS login_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    playfab_id TEXT NOT NULL,
    is_owner INTEGER NOT NULL,
    method TEXT NOT NULL,
    created_at TEXT NOT NULL
);

-- Owner-only audit trail of mutating (POST/PUT/PATCH/DELETE) /api/* calls,
-- for bug-fixing/error-deciphering -- not a general request log (see
-- login_events for auth events). Fire-and-forget append log, never pruned,
-- same shape as login_events.
CREATE TABLE IF NOT EXISTS action_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    playfab_id TEXT NOT NULL,
    real_playfab_id TEXT,
    is_owner INTEGER NOT NULL,
    method TEXT NOT NULL,
    path TEXT NOT NULL,
    status_code INTEGER NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS player_display_names (
    display_name TEXT COLLATE NOCASE PRIMARY KEY,
    playfab_id TEXT NOT NULL,
    set_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS admin_grants (
    playfab_id TEXT PRIMARY KEY,
    granted_at TEXT NOT NULL,
    granted_by TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS stock_access_grants (
    playfab_id TEXT PRIMARY KEY,
    granted_at TEXT NOT NULL,
    granted_by TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS gem_access_grants (
    playfab_id TEXT PRIMARY KEY,
    granted_at TEXT NOT NULL,
    granted_by TEXT NOT NULL
);


CREATE TABLE IF NOT EXISTS secret_access_grants (
    playfab_id TEXT PRIMARY KEY,
    granted_at TEXT NOT NULL,
    granted_by TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS user_settings (
    playfab_id TEXT PRIMARY KEY,
    default_mode TEXT,
    default_chart_timeframe TEXT,
    show_event_markers INTEGER,
    enabled_chart_timeframes TEXT,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS starred (
    playfab_id TEXT NOT NULL,
    kind       TEXT NOT NULL,
    ref        TEXT NOT NULL,
    added_at   TEXT NOT NULL,
    PRIMARY KEY (playfab_id, kind, ref)
);
CREATE INDEX IF NOT EXISTS idx_starred_owner ON starred(playfab_id, kind);

CREATE TABLE IF NOT EXISTS gem_commodities_snapshots (
    gem_type TEXT,
    fetched_at TEXT,
    change_24h REAL,
    change_7d REAL,
    change_30d REAL,
    market_condition TEXT,
    pool_health REAL,
    pool_gems REAL,
    pool_cash REAL,
    volume_24h_marketplace REAL,
    volume_24h_pawn REAL,
    volume_24h_pool REAL,
    volume_today REAL,
    trades_today INTEGER,
    period_volume_current_30d REAL,
    period_volume_previous_30d REAL,
    period_volume_avg_3mo REAL,
    period_volume_change REAL,
    period_volume_vs_avg REAL,
    sparkline TEXT,
    price REAL,
    fair_value REAL,
    price_ratio REAL,
    PRIMARY KEY (gem_type, fetched_at)
);

CREATE TABLE IF NOT EXISTS gem_supply_snapshots (
    fetched_at TEXT PRIMARY KEY,
    snapshot_time TEXT,
    total_raw REAL,
    total_revealed REAL,
    currently_processing REAL,
    mined_24h REAL,
    processed_24h REAL
);

-- Authed polls of the owner's account (market_poller.py). Global pools as
-- seen by the owner; gem export bucket. Keep forever.
CREATE TABLE IF NOT EXISTS pawn_rate_snapshots (
    fetched_at TEXT PRIMARY KEY,
    pawn_rate REAL, pawn_rate_percent REAL, max_rate REAL, market_condition TEXT,
    pool_balance REAL, target_balance REAL, pool_health REAL, max_withdraw_ratio REAL,
    total_deposited REAL, total_withdrawn REAL
);

CREATE TABLE IF NOT EXISTS commission_pool_snapshots (
    fetched_at TEXT PRIMARY KEY,
    pool_balance REAL, commission_rate REAL, commission_rate_percent REAL, max_rate REAL,
    total_deposited REAL, total_withdrawn REAL,
    active_count INTEGER, fulfilled_count INTEGER, total_paid_out REAL, total_broker_fees REAL
);

-- The owner's own ledger: realised wholesale (pawn) sales, from market_poller's
-- backfill + hourly poll. OWNER-ONLY export bucket. Keep forever.
CREATE TABLE IF NOT EXISTS pawn_sales (
    ledger_id TEXT PRIMARY KEY,
    created_at TEXT NOT NULL,
    subcategory TEXT,
    gem_count INTEGER,
    pawn_value REAL, full_value REAL, cost_basis REAL, realized_pnl REAL,
    implied_rate REAL,
    description TEXT
);
CREATE INDEX IF NOT EXISTS idx_pawn_sales_created_at ON pawn_sales(created_at);

-- Single-row resume state for the one-off ledger backfill. In no export bucket.
CREATE TABLE IF NOT EXISTS ledger_backfill_state (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    cursor TEXT, done INTEGER NOT NULL DEFAULT 0, pages INTEGER NOT NULL DEFAULT 0, updated_at TEXT
);

-- Public daily company list (market_poller.sweep_companies); stock export bucket.
-- ticker/market_price stay NULL until a company IPOs.
CREATE TABLE IF NOT EXISTS company_snapshots (
    company_id TEXT, fetched_at TEXT,
    name TEXT, slug TEXT, color TEXT, founded_at TEXT, members INTEGER, value REAL,
    price_per_share REAL, join_price REAL, total_shares REAL, shares_authorized REAL,
    unsold_shares REAL, return_30d REAL, return_all REAL, paid_30d REAL, ticker TEXT,
    maker_pct REAL, desk_pct REAL, market_price REAL, seal_json TEXT,
    PRIMARY KEY (company_id, fetched_at)
);
CREATE INDEX IF NOT EXISTS idx_company_snapshots_fetched_at ON company_snapshots(fetched_at);
-- /companies/ipos rows as raw JSON (shape unseen: empty when collected). ipo_key is
-- the row's id (the 2.8 client posts to /companies/ipos/{id}/ask), else its index.
CREATE TABLE IF NOT EXISTS company_ipo_snapshots (
    fetched_at TEXT, ipo_key TEXT, ipo_json TEXT,
    PRIMARY KEY (fetched_at, ipo_key)
);

-- Hourly /terminal/flow/{symbol}?period=1h and =1d (market_poller.sweep_stock_flow), plus
-- a one-time 4h + 7d seed; stock export bucket. Rolling-window totals per trader category;
-- `period` is upstream's own echo ("1h", "24h", "4h", "168h"). Totals + sentiment:
-- stock_flow_totals.
CREATE TABLE IF NOT EXISTS stock_flow_snapshots (
    symbol TEXT, period TEXT, fetched_at TEXT, category TEXT,
    buy REAL, sell REAL, net REAL,
    PRIMARY KEY (symbol, period, fetched_at, category)
);
CREATE TABLE IF NOT EXISTS stock_flow_totals (
    symbol TEXT, period TEXT, fetched_at TEXT,
    total_buy REAL, total_sell REAL, net_flow REAL, sentiment TEXT,
    PRIMARY KEY (symbol, period, fetched_at)
);

-- Daily public /terminal/dividends (market_poller.sweep_dividends_cards_fortune); stock
-- export bucket. Distributions keep their first observation (fetched_at = first seen).
CREATE TABLE IF NOT EXISTS dividend_distributions (
    date TEXT, symbol TEXT,
    dps REAL, total_paid REAL, holders_paid INTEGER, yield_rate REAL, price_at_distribution REAL,
    fetched_at TEXT,
    PRIMARY KEY (date, symbol)
);
CREATE TABLE IF NOT EXISTS dividend_pool_snapshots (
    symbol TEXT, fetched_at TEXT,
    balance REAL, total_deposited REAL, total_distributed REAL, last_deposit_at TEXT,
    last_distribution_at TEXT, total_shares REAL, holder_count INTEGER, current_dps REAL,
    projected_annual_yield REAL, trailing_yield REAL,
    PRIMARY KEY (symbol, fetched_at)
);
CREATE TABLE IF NOT EXISTS dividend_totals_snapshots (
    fetched_at TEXT PRIMARY KEY,
    upstream_timestamp TEXT, total_balance REAL, total_deposited REAL, total_distributed REAL,
    deposits_by_source_json TEXT
);

-- Daily public /cards/market-stats floors; gem (general game economy) export bucket.
CREATE TABLE IF NOT EXISTS card_utility_floors (
    utility_key TEXT, fetched_at TEXT, floor_price REAL, available INTEGER,
    PRIMARY KEY (utility_key, fetched_at)
);
CREATE TABLE IF NOT EXISTS card_floors (
    definition_id TEXT, fetched_at TEXT,
    name TEXT, rarity TEXT, utility_key TEXT, floor_price REAL, available INTEGER,
    PRIMARY KEY (definition_id, fetched_at)
);

-- Daily public /front/snapshot `fortune`: the current richest player's ~91-day daily
-- series. First observation of each (name, date) is kept; fetched_at = first seen.
-- Gem (general game economy) export bucket.
CREATE TABLE IF NOT EXISTS richest_fortune (
    name TEXT, date TEXT, value REAL, fetched_at TEXT,
    PRIMARY KEY (name, date)
);

-- PlayFab id <-> display name, seen passively on authed endpoints (dBay sellers,
-- hall of tape). An account identifier: OWNER-ONLY export bucket, never in an
-- API response or a log line. Keep forever.
CREATE TABLE IF NOT EXISTS player_ids (
    playfab_id TEXT NOT NULL,
    name TEXT NOT NULL,
    first_seen TEXT NOT NULL,
    last_seen TEXT NOT NULL,
    source TEXT NOT NULL,          -- first source that saw this pair (PLAYER_ID_SOURCES)
    reputation REAL,               -- latest value seen with this pair
    PRIMARY KEY (playfab_id, name)
);
CREATE INDEX IF NOT EXISTS idx_player_ids_name ON player_ids(name COLLATE NOCASE);

-- One reputation reading per id per UTC day (OWNER-ONLY export bucket: playfab_id
-- is an account identifier). Keep forever.
CREATE TABLE IF NOT EXISTS player_reputation (
    playfab_id TEXT NOT NULL,
    date TEXT NOT NULL,            -- seen_at[:10], UTC
    reputation REAL NOT NULL,
    PRIMARY KEY (playfab_id, date)
);

-- Latest lounge player-search result per explorer name (OWNER-ONLY export bucket;
-- playfab_id is an account identifier). Keep forever.
CREATE TABLE IF NOT EXISTS player_lookup_state (
    name TEXT PRIMARY KEY COLLATE NOCASE,
    status TEXT NOT NULL,          -- found | not_found | crowded | ambiguous | unsearchable
    playfab_id TEXT,               -- found only
    result_count INTEGER,
    checked_at TEXT NOT NULL,
    next_check TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_player_lookup_state_next ON player_lookup_state(next_check);

-- /terminal/markets, one row per stock per sweep (stock export bucket).
-- The PK serves per-symbol range reads. Keep forever.
CREATE TABLE IF NOT EXISTS stock_fundamentals_snapshots (
    symbol TEXT, fetched_at TEXT, sector TEXT,
    price REAL, change_24h REAL, change_7d REAL, volume_24h REAL, fair_value REAL,
    liquidity_cash REAL, liquidity_tokens REAL,
    short_positions INTEGER, shares_short REAL, short_value REAL,
    PRIMARY KEY (symbol, fetched_at)
);

-- One row per one-off owner bell alert per recipient (notifications.notify_owner_once):
-- the natural key is what makes "never twice, across restarts" hold. Owner-only export.
CREATE TABLE IF NOT EXISTS owner_alerts_sent (
    alert_key TEXT, recipient TEXT, sent_at TEXT,
    PRIMARY KEY (alert_key, recipient)
);

-- A STOCK_INDEX_SYMBOLS member absent from every /prices sweep for 24h straight
-- (stock export bucket). It leaves the index after last_seen_at, its last price;
-- never re-added automatically. detected_at: when the 24h rule fired.
CREATE TABLE IF NOT EXISTS stock_index_delistings (
    symbol TEXT PRIMARY KEY, last_seen_at TEXT, detected_at TEXT
);

-- /terminal/history/{S}?interval=hourly (public; stock export bucket).
-- Upstream keeps a rolling ~30 days, so the first sweep backfills it all;
-- later sweeps re-fetch from (latest bar - BAR_REFRESH_HOURS) and overwrite,
-- because the newest bars appear 2-3h late and may still be revised (owner
-- ruling 2026-12-09). Keep forever (~90 KB/day).
CREATE TABLE IF NOT EXISTS stock_hourly_bars (
    symbol TEXT, period_start TEXT,
    open REAL, high REAL, low REAL, close REAL,
    trades INTEGER, volume REAL, buy_volume REAL, sell_volume REAL,
    institutional_net REAL, player_net REAL,
    fetched_at TEXT,
    PRIMARY KEY (symbol, period_start)
);
-- Flow-tab reads filter on period_start alone (cross-symbol windows).
CREATE INDEX IF NOT EXISTS idx_stock_hourly_bars_period ON stock_hourly_bars(period_start);

-- /terminal/obsidian every 15 min (public; crypto export bucket). Protocol-
-- level ELIX numbers the overview lacks: bridge, fee revenue, supply split,
-- airdrop. Keep forever (~50 KB/day).
CREATE TABLE IF NOT EXISTS obsidian_macro_snapshots (
    fetched_at TEXT PRIMARY KEY, upstream_at TEXT, phase TEXT,
    elix_price REAL, elix_change_24h REAL, elix_market_cap REAL,
    elix_volume_cash_today REAL, elix_trades_today INTEGER,
    elix_low_24h REAL, elix_high_24h REAL, entry_fee REAL, exit_fee REAL,
    supply_genesis REAL, held_by_players REAL, in_pool REAL, in_token_pools REAL,
    undistributed_airdrop REAL, burned REAL, circulating REAL,
    bridge_reserve_cash REAL, bridge_reserve_elix REAL, bridge_total_cash_burned REAL,
    fee_revenue_today REAL, fee_revenue_7d REAL, fee_revenue_30d REAL,
    live_tokens INTEGER, total_launched INTEGER, tvl_elix REAL,
    volume_elix_24h REAL, launches_7d INTEGER,
    holders INTEGER, active_tokens_24h INTEGER,
    airdrop_reserve_elix REAL, airdrop_distributed_elix REAL
);

-- overview.vitrineTreasury, one row only when a value changes (owner ruling
-- 2026-12-09); `at` is the overview's own timestamp. Crypto export bucket.
CREATE TABLE IF NOT EXISTS vitrine_treasury_snapshots (
    at TEXT PRIMARY KEY,
    elix REAL, from_mint_elix REAL, from_fees_elix REAL,
    secondary_volume_elix REAL, minted INTEGER,
    from_names_elix REAL, from_relay_elix REAL
);

-- overview.names / overview.relay headline numbers, change-only, only written
-- when a block is present. Crypto export bucket.
CREATE TABLE IF NOT EXISTS network_overview_snapshots (
    at TEXT PRIMARY KEY,
    names_held INTEGER, names_owners INTEGER, names_listed INTEGER, names_sales_elix_24h REAL,
    relay_paid_yesterday_elix REAL, relay_pool_elix REAL,
    relay_owned INTEGER, relay_unowned INTEGER, relay_total INTEGER
);

-- Player -> .elix name links as observed on player payloads (first/last seen).
CREATE TABLE IF NOT EXISTS player_primary_names (
    username TEXT NOT NULL, primary_name TEXT NOT NULL,
    first_seen_at TEXT NOT NULL, last_seen_at TEXT NOT NULL,
    PRIMARY KEY (username, primary_name)
);

-- names.elix registry/market (network boards). Crypto export bucket only.
CREATE TABLE IF NOT EXISTS names_events (
    name TEXT NOT NULL, kind TEXT NOT NULL, at TEXT NOT NULL,
    price_elix REAL, actor TEXT, counterparty TEXT, first_seen_at TEXT,
    PRIMARY KEY (name, kind, at)
);
CREATE INDEX IF NOT EXISTS idx_names_events_at ON names_events(at);
CREATE TABLE IF NOT EXISTS names_registry (
    name TEXT PRIMARY KEY,
    status TEXT, owner TEXT, held_until TEXT, protected_label TEXT,
    expires_at TEXT, registered_at TEXT, last_sale_elix REAL,
    listing_id TEXT, listing_price_elix REAL, length INTEGER, checked_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_names_registry_owner ON names_registry(owner);
CREATE INDEX IF NOT EXISTS idx_names_registry_status ON names_registry(status);
CREATE TABLE IF NOT EXISTS names_market_snapshots (
    fetched_at TEXT PRIMARY KEY,
    held INTEGER, owners INTEGER, listed INTEGER, floor_elix REAL,
    volume_24h_elix REAL, volume_7d_elix REAL, sales_24h INTEGER, sales_7d INTEGER,
    to_treasury_elix REAL, elix_price_cash REAL,
    prices_json TEXT, head_start_ends_at TEXT
);
CREATE TABLE IF NOT EXISTS names_listings (
    fetched_at TEXT NOT NULL, name TEXT NOT NULL,
    listing_id TEXT, price_elix REAL, seller TEXT,
    PRIMARY KEY (fetched_at, name)
);

-- relay.elix map/plot data (network boards). Crypto export bucket only.
CREATE TABLE IF NOT EXISTS relay_map_snapshots (
    fetched_at TEXT NOT NULL, relay_id INTEGER NOT NULL,
    q INTEGER, r INTEGER, ring INTEGER, near TEXT, state TEXT, owner TEXT,
    price REAL, earn7d REAL, worst REAL, rank INTEGER, estimated INTEGER, listing_id TEXT,
    PRIMARY KEY (fetched_at, relay_id)
);
CREATE INDEX IF NOT EXISTS idx_relay_map_relay ON relay_map_snapshots(relay_id, fetched_at);
CREATE TABLE IF NOT EXISTS relay_hub_snapshots (
    fetched_at TEXT NOT NULL, hub TEXT NOT NULL,
    fees7d REAL, earn7d REAL, estimate_basis TEXT,
    PRIMARY KEY (fetched_at, hub)
);
CREATE TABLE IF NOT EXISTS relay_days (
    relay_id INTEGER NOT NULL, day TEXT NOT NULL, alloc_elix REAL,
    PRIMARY KEY (relay_id, day)
);
CREATE TABLE IF NOT EXISTS relay_sales (
    relay_id INTEGER NOT NULL, at TEXT NOT NULL, kind TEXT NOT NULL,
    price_elix REAL, by_name TEXT,
    PRIMARY KEY (relay_id, at, kind)
);
-- Small key/time flags for network jobs (relay sweep time, names seed done).
CREATE TABLE IF NOT EXISTS network_job_state (job TEXT PRIMARY KEY, at TEXT);

CREATE TABLE IF NOT EXISTS economy_snapshots (
    fetched_at TEXT PRIMARY KEY,
    money_supply_current REAL,
    money_supply_change REAL,
    total_assets REAL,
    notional_assets REAL,
    asset_ratio REAL,
    paper_premium REAL,
    active_players_24h INTEGER,
    active_players_7d INTEGER,
    volume_marketplace REAL,
    volume_pawn REAL,
    volume_transfers REAL,
    volume_total REAL,
    shorts_total_interest REAL,
    dividend_pools_balance REAL,
    dividend_pools_deposited REAL,
    dividend_pools_distributed REAL,
    pawn_pool_balance REAL,
    pawn_pool_target_balance REAL,
    pawn_pool_rate REAL,
    pawn_pool_condition TEXT,
    pawn_pool_price_ratio REAL,
    pawn_pool_deposited REAL,
    pawn_pool_withdrawn REAL,
    mining_total_output REAL,
    mining_change REAL,
    processing_throughput_24h REAL,
    processing_change REAL,
    labor_open_jobs INTEGER,
    labor_employed_workers INTEGER,
    labor_change REAL,
    snapshot_date TEXT
);

CREATE INDEX IF NOT EXISTS idx_chart_t ON chart_points(t);
CREATE INDEX IF NOT EXISTS idx_elix_tiers_at ON elix_tiers(at);
CREATE INDEX IF NOT EXISTS idx_liquidity_security_at ON liquidity_security(at);
CREATE INDEX IF NOT EXISTS idx_dex_at ON dex_feed(at);
CREATE INDEX IF NOT EXISTS idx_elix_at ON elix_feed(at);
CREATE INDEX IF NOT EXISTS idx_token_prices_ticker ON token_prices(ticker, fetched_at);
CREATE INDEX IF NOT EXISTS idx_player_snapshots_user ON player_snapshots(username, fetched_at);
-- Bare-fetched_at range seeks (anon_match.py's per-cluster window query):
-- idx_player_snapshots_user leads with `username`, so it can't serve a
-- WHERE on fetched_at alone without scanning the whole table.
CREATE INDEX IF NOT EXISTS idx_player_snapshots_fetched_at ON player_snapshots(fetched_at);
CREATE INDEX IF NOT EXISTS idx_player_holdings_ticker ON player_holdings(ticker);
CREATE INDEX IF NOT EXISTS idx_token_detail_ticker ON token_detail(ticker, fetched_at);
CREATE INDEX IF NOT EXISTS idx_token_owner_snapshot_ticker ON token_owner_snapshot(ticker);
CREATE INDEX IF NOT EXISTS idx_stock_prices_symbol ON stock_prices(symbol, fetched_at);
CREATE INDEX IF NOT EXISTS idx_gem_prices_type ON gem_prices(gem_type, fetched_at);
CREATE INDEX IF NOT EXISTS idx_stock_trade_feed_at ON stock_trade_feed(at);
CREATE INDEX IF NOT EXISTS idx_stock_trade_feed_symbol ON stock_trade_feed(symbol COLLATE NOCASE, at);
CREATE INDEX IF NOT EXISTS idx_stock_trade_feed_symbol_impact ON stock_trade_feed(symbol COLLATE NOCASE, price_impact);
CREATE INDEX IF NOT EXISTS idx_stock_trade_feed_trader_type ON stock_trade_feed(trader_type COLLATE NOCASE, at);
CREATE INDEX IF NOT EXISTS idx_stock_trade_feed_trader_name ON stock_trade_feed(trader_name COLLATE NOCASE, at);
CREATE INDEX IF NOT EXISTS idx_stock_poll_runs_feed_at ON stock_poll_runs(feed, fetched_at);
CREATE INDEX IF NOT EXISTS idx_stock_baselines_latest ON stock_baselines(metric, scope, computed_at DESC);
CREATE INDEX IF NOT EXISTS idx_baseline_checks_status ON baseline_checks(status, checked_at DESC);
CREATE INDEX IF NOT EXISTS idx_dex_feed_ticker ON dex_feed(ticker COLLATE NOCASE);
CREATE INDEX IF NOT EXISTS idx_dex_feed_ticker_at ON dex_feed(ticker, at);
CREATE INDEX IF NOT EXISTS idx_dex_feed_trader ON dex_feed(trader COLLATE NOCASE);
-- Serves both anonymous_trades_page()'s paging query and anon_match.py's
-- per-cluster "every anonymous trade in this window" ambiguity-guard query.
CREATE INDEX IF NOT EXISTS idx_dex_feed_anonymous_at ON dex_feed(anonymous, at);
CREATE INDEX IF NOT EXISTS idx_elix_feed_trader ON elix_feed(trader COLLATE NOCASE);
CREATE INDEX IF NOT EXISTS idx_login_requests_nonce ON login_requests(nonce);
CREATE INDEX IF NOT EXISTS idx_login_requests_refund ON login_requests(refund_status);
CREATE INDEX IF NOT EXISTS idx_login_requests_status_created ON login_requests(status, created_at);
CREATE INDEX IF NOT EXISTS idx_pro_purchases_player_status ON pro_purchases(playfab_id, status);
CREATE INDEX IF NOT EXISTS idx_payment_txn_request ON payment_transactions (transfer_request_id);
CREATE INDEX IF NOT EXISTS idx_payment_txn_created ON payment_transactions (created_at);
CREATE UNIQUE INDEX IF NOT EXISTS idx_payment_txn_in_request
    ON payment_transactions (transfer_request_id) WHERE direction = 'in' AND transfer_request_id IS NOT NULL;
CREATE INDEX IF NOT EXISTS idx_auth_sessions_expires ON auth_sessions(expires_at);
CREATE INDEX IF NOT EXISTS idx_login_events_created_at ON login_events(created_at);
CREATE INDEX IF NOT EXISTS idx_action_log_created_at ON action_log(created_at);
CREATE INDEX IF NOT EXISTS idx_action_log_playfab ON action_log(playfab_id);
CREATE INDEX IF NOT EXISTS idx_player_display_names_playfab ON player_display_names(playfab_id, set_at);
CREATE INDEX IF NOT EXISTS idx_top_tokens_ticker_at ON top_tokens(ticker, snapshot_at);
CREATE INDEX IF NOT EXISTS idx_snapshots_fetched_at ON snapshots(fetched_at);
CREATE INDEX IF NOT EXISTS idx_earnings_reports_symbol_date ON earnings_reports(symbol, report_date);
CREATE INDEX IF NOT EXISTS idx_gem_commodities_snapshots_type ON gem_commodities_snapshots(gem_type, fetched_at);
"""


# Seconds a connection will wait for a lock held by another writer before
# raising "database is locked" -- see issue #130. Without this, gunicorn's
# multiple request threads (--threads 4) plus the poller/sweep/refund-retry
# background jobs racing a write against each other raised immediately
# instead of queuing.
CONNECT_TIMEOUT_SECONDS = 10


@contextmanager
def get_conn():
    conn = sqlite3.connect(DB_PATH, timeout=CONNECT_TIMEOUT_SECONDS)
    conn.row_factory = sqlite3.Row
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()


def init_db():
    with get_conn() as conn:
        # WAL lets readers proceed concurrently with a writer instead of
        # blocking on SQLite's default rollback-journal exclusive lock --
        # the real fix for issue #130's contention under multiple concurrent
        # writers. Persists in the database file itself, but PRAGMA is cheap
        # and idempotent to re-run every startup.
        conn.execute("PRAGMA journal_mode=WAL")
        conn.executescript(SCHEMA)
        _migrate_dex_feed_null_traders(conn)
        _migrate_dex_feed_trader_key(conn)
        _migrate_elix_feed_trader_key(conn)
        _migrate_user_settings_show_event_markers(conn)
        _migrate_user_settings_enabled_chart_timeframes(conn)
        _migrate_auth_sessions_view_as_demo(conn)
        _migrate_pro_purchases_pricing_columns(conn)
        _migrate_economy_snapshots_market_columns(conn)
        _migrate_gem_commodities_snapshots_price_columns(conn)
        _migrate_player_identity_links_id_evidence(conn)
        _migrate_player_ids_reputation(conn)
        _migrate_vitrine_network_columns(conn)
        _migrate_names_market_state_columns(conn)
        _backfill_payment_transactions(conn)


def _migrate_economy_snapshots_market_columns(conn):
    """Adds the pawnPool/mining/processing/labor/snapshotDate columns
    (endpoint map P1-1, 2026-11-27) to an economy_snapshots table created
    before them. Nullable, no DEFAULT:
    older rows predate the columns."""
    existing = {c["name"] for c in conn.execute("PRAGMA table_info(economy_snapshots)").fetchall()}
    columns = {
        "pawn_pool_balance": "REAL",
        "pawn_pool_target_balance": "REAL",
        "pawn_pool_rate": "REAL",
        "pawn_pool_condition": "TEXT",
        "pawn_pool_price_ratio": "REAL",
        "pawn_pool_deposited": "REAL",
        "pawn_pool_withdrawn": "REAL",
        "mining_total_output": "REAL",
        "mining_change": "REAL",
        "processing_throughput_24h": "REAL",
        "processing_change": "REAL",
        "labor_open_jobs": "INTEGER",
        "labor_employed_workers": "INTEGER",
        "labor_change": "REAL",
        "snapshot_date": "TEXT",
    }
    for name, sql_type in columns.items():
        if name not in existing:
            conn.execute(f"ALTER TABLE economy_snapshots ADD COLUMN {name} {sql_type}")


def _migrate_player_identity_links_id_evidence(conn):
    """Adds the player-ID evidence and cut-over columns to a
    player_identity_links table created before them (2026-11-27). Nullable,
    no DEFAULT: older rows have no evidence yet."""
    existing = {c["name"] for c in conn.execute("PRAGMA table_info(player_identity_links)").fetchall()}
    for name in ("id_verdict", "id_evidence", "id_checked_at", "valid_until", "proposed_valid_until"):
        if name not in existing:
            conn.execute(f"ALTER TABLE player_identity_links ADD COLUMN {name} TEXT")


def _migrate_player_ids_reputation(conn):
    """Adds player_ids.reputation (2026-11-27) to a table created before it."""
    existing = {c["name"] for c in conn.execute("PRAGMA table_info(player_ids)").fetchall()}
    if "reputation" not in existing:
        conn.execute("ALTER TABLE player_ids ADD COLUMN reputation REAL")


def _migrate_gem_commodities_snapshots_price_columns(conn):
    """Adds price/fair_value/price_ratio (endpoint map P1-2, 2026-11-27) to a
    gem_commodities_snapshots table created before them. price_ratio here is
    price / fairValue, unlike gem_prices.price_ratio (price / basePrice)."""
    existing = {c["name"] for c in conn.execute("PRAGMA table_info(gem_commodities_snapshots)").fetchall()}
    for name in ("price", "fair_value", "price_ratio"):
        if name not in existing:
            conn.execute(f"ALTER TABLE gem_commodities_snapshots ADD COLUMN {name} REAL")


def _migrate_user_settings_show_event_markers(conn):
    """One-time-safe migration, run on every startup. user_settings shipped
    without show_event_markers; CREATE TABLE IF NOT EXISTS can't add a
    column to an already-existing table, same reasoning as
    the other _migrate_* helpers."""
    has_column = any(
        c["name"] == "show_event_markers" for c in conn.execute("PRAGMA table_info(user_settings)").fetchall()
    )
    if not has_column:
        conn.execute("ALTER TABLE user_settings ADD COLUMN show_event_markers INTEGER")


def _migrate_user_settings_enabled_chart_timeframes(conn):
    """One-time-safe migration, run on every startup. user_settings shipped
    without enabled_chart_timeframes; CREATE TABLE IF NOT EXISTS can't add a
    column to an already-existing table, same reasoning as
    _migrate_user_settings_show_event_markers above."""
    has_column = any(
        c["name"] == "enabled_chart_timeframes"
        for c in conn.execute("PRAGMA table_info(user_settings)").fetchall()
    )
    if not has_column:
        conn.execute("ALTER TABLE user_settings ADD COLUMN enabled_chart_timeframes TEXT")


def _migrate_vitrine_network_columns(conn):
    """vitrine_treasury_snapshots predates fromNamesElix/fromRelayElix."""
    have = {c["name"] for c in conn.execute("PRAGMA table_info(vitrine_treasury_snapshots)").fetchall()}
    for col in ("from_names_elix", "from_relay_elix"):
        if col not in have:
            conn.execute(f"ALTER TABLE vitrine_treasury_snapshots ADD COLUMN {col} REAL")


def _migrate_names_market_state_columns(conn):
    """names_market_snapshots predates pricesElix/headStartEndsAt."""
    have = {c["name"] for c in conn.execute("PRAGMA table_info(names_market_snapshots)").fetchall()}
    for col in ("prices_json", "head_start_ends_at"):
        if col not in have:
            conn.execute(f"ALTER TABLE names_market_snapshots ADD COLUMN {col} TEXT")


def _migrate_auth_sessions_view_as_demo(conn):
    """auth_sessions predates the owner demo-view toggle. Same PRAGMA-guarded
    ALTER TABLE ADD COLUMN idiom as the other _migrate_* functions here."""
    has_col = any(
        c["name"] == "view_as_demo"
        for c in conn.execute("PRAGMA table_info(auth_sessions)").fetchall()
    )
    if not has_col:
        conn.execute(
            "ALTER TABLE auth_sessions ADD COLUMN view_as_demo INTEGER NOT NULL DEFAULT 0"
        )


def _migrate_pro_purchases_pricing_columns(conn):
    """pro_purchases predates cash-anchored pricing: record the cash anchor
    and the ELIX price each checkout was quoted at. NULL = pre-migration
    fixed-ELIX purchase."""
    existing = {c["name"] for c in conn.execute("PRAGMA table_info(pro_purchases)").fetchall()}
    if "cash_anchor" not in existing:
        conn.execute("ALTER TABLE pro_purchases ADD COLUMN cash_anchor INTEGER")
    if "elix_price_used" not in existing:
        conn.execute("ALTER TABLE pro_purchases ADD COLUMN elix_price_used REAL")


def _migrate_dex_feed_null_traders(conn):
    """One-time-safe migration, run on every startup. SQLite's PRIMARY KEY
    treats NULL as always-distinct from other NULLs, so anonymous dex trades
    (trader IS NULL) never deduped against each other via INSERT OR IGNORE --
    every poll that still saw the same anonymous trade in the upstream
    rolling window silently added another row for it. Collapse existing
    duplicates (same at/ticker/side/token_amount/elix_amount) down to one
    row each, then coalesce NULL -> 'anonymous' so future inserts (see
    _store_dex_trades) dedupe correctly going forward. Once no NULL-trader
    rows remain this is a no-op, so it's cheap to run unconditionally."""
    c = conn.cursor()
    c.execute(
        """
        DELETE FROM dex_feed
        WHERE trader IS NULL
        AND rowid NOT IN (
            SELECT MIN(rowid) FROM dex_feed
            WHERE trader IS NULL
            GROUP BY at, ticker, side, token_amount, elix_amount
        )
        """
    )
    c.execute("UPDATE dex_feed SET trader = 'anonymous' WHERE trader IS NULL")


def _migrate_dex_feed_trader_key(conn):
    """One-time-safe migration, run on every startup -- see issue #110.
    dex_feed's PRIMARY KEY used to include `trader`, but upstream re-reports
    a player's *historical* trades under their current username after they
    rename -- with trader in the key, a re-poll of an already-stored trade
    looked like a brand-new one under the new username, duplicating that
    player's entire trade history in the feed. Rebuilds the table with
    `trader` no longer part of the key (a trade's real identity is
    at+ticker+side+amounts, not who currently claims it), collapsing any
    duplicates already stored down to one row each -- keeping whichever
    trader was most recently seen per trade, via MAX(rowid) as an
    insertion-order proxy (same idiom as _migrate_dex_feed_null_traders).
    Detected via PRAGMA table_info: once `trader` is no longer flagged part
    of the primary key, later startups no-op immediately."""
    trader_col = next(
        (c for c in conn.execute("PRAGMA table_info(dex_feed)").fetchall() if c["name"] == "trader"),
        None,
    )
    if trader_col is None or trader_col["pk"] == 0:
        return

    conn.execute(
        """
        CREATE TABLE dex_feed_new (
            at TEXT,
            trader TEXT,
            anonymous INTEGER,
            buyback INTEGER,
            side TEXT,
            ticker TEXT,
            token_amount REAL,
            elix_amount REAL,
            price REAL,
            PRIMARY KEY (at, ticker, side, token_amount, elix_amount)
        )
        """
    )
    conn.execute(
        """
        INSERT INTO dex_feed_new
        SELECT at, trader, anonymous, buyback, side, ticker, token_amount, elix_amount, price
        FROM dex_feed
        WHERE rowid IN (
            SELECT MAX(rowid) FROM dex_feed
            GROUP BY at, ticker, side, token_amount, elix_amount
        )
        """
    )
    conn.execute("DROP TABLE dex_feed")
    conn.execute("ALTER TABLE dex_feed_new RENAME TO dex_feed")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_dex_feed_ticker ON dex_feed(ticker COLLATE NOCASE)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_dex_feed_ticker_at ON dex_feed(ticker, at)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_dex_feed_trader ON dex_feed(trader COLLATE NOCASE)")


def _migrate_elix_feed_trader_key(conn):
    """Same rationale/pattern as _migrate_dex_feed_trader_key above -- see
    issue #110. Also incidentally fixes a pre-existing gap unique to
    elix_feed: unlike dex_feed, elix trades were never coalescing a NULL
    trader to a sentinel, so anonymous-trader elix trades never deduped
    against each other either -- dropping `trader` from the key fixes that
    for free, since grouping no longer depends on it being non-NULL."""
    trader_col = next(
        (c for c in conn.execute("PRAGMA table_info(elix_feed)").fetchall() if c["name"] == "trader"),
        None,
    )
    if trader_col is None or trader_col["pk"] == 0:
        return

    conn.execute(
        """
        CREATE TABLE elix_feed_new (
            at TEXT,
            trader TEXT,
            side TEXT,
            elix REAL,
            cash REAL,
            PRIMARY KEY (at, side, elix, cash)
        )
        """
    )
    conn.execute(
        """
        INSERT INTO elix_feed_new
        SELECT at, trader, side, elix, cash
        FROM elix_feed
        WHERE rowid IN (
            SELECT MAX(rowid) FROM elix_feed
            GROUP BY at, side, elix, cash
        )
        """
    )
    conn.execute("DROP TABLE elix_feed")
    conn.execute("ALTER TABLE elix_feed_new RENAME TO elix_feed")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_elix_feed_trader ON elix_feed(trader COLLATE NOCASE)")


def _backfill_payment_transactions(conn):
    """Seed payment_transactions from pre-existing login_requests / pro_purchases so
    the ledger is not blank on first deploy. Idempotent by WHERE NOT EXISTS on
    every statement -- safe on every boot, self-heals a partial run, needs no
    emptiness flag and no transaction atomicity. Read-only against the source
    tables. login_requests is pruned at 30 days, so the login side is
    inherently partial -- expected."""
    # login buy-ins -> 'in' rows
    conn.execute("""
        INSERT INTO payment_transactions
          (direction, purpose, kind, amount, ticker, transfer_request_id, external_ref, playfab_id,
           memo, status, raw_response, created_at, settled_at)
        SELECT 'in', 'login_buyin', 'elix', 0.0001, NULL, lr.transfer_request_id, lr.nonce, lr.playfab_id,
               'market-terminal login',
               CASE lr.status
                   WHEN 'confirmed' THEN 'confirmed'
                   WHEN 'denied'    THEN 'denied'
                   WHEN 'expired'   THEN 'expired'
                   ELSE 'created'
               END,
               NULL, lr.created_at, lr.resolved_at
        FROM login_requests lr
        WHERE lr.transfer_request_id IS NOT NULL
          AND NOT EXISTS (
            SELECT 1 FROM payment_transactions t
            WHERE t.transfer_request_id = lr.transfer_request_id AND t.direction = 'in'
        )
        ORDER BY lr.created_at
    """)
    # login refunds (terminal only) -> 'out' rows
    conn.execute("""
        INSERT INTO payment_transactions
          (direction, purpose, kind, amount, ticker, transfer_request_id, external_ref, playfab_id,
           memo, status, raw_response, created_at, settled_at)
        SELECT 'out', 'login_refund', 'elix', 0.0001, NULL, NULL,
               'refund_' || lr.transfer_request_id, lr.playfab_id, NULL,
               CASE lr.refund_status WHEN 'done' THEN 'paid' ELSE 'error' END,
               NULL, COALESCE(lr.resolved_at, lr.created_at), lr.resolved_at
        FROM login_requests lr
        WHERE lr.refund_status IN ('done', 'failed')
          AND lr.transfer_request_id IS NOT NULL
          AND NOT EXISTS (
            SELECT 1 FROM payment_transactions t
            WHERE t.external_ref = 'refund_' || lr.transfer_request_id AND t.direction = 'out'
          )
        ORDER BY lr.created_at
    """)
    # pro purchases -> 'in' rows
    conn.execute("""
        INSERT INTO payment_transactions
          (direction, purpose, kind, amount, ticker, transfer_request_id, external_ref, playfab_id,
           memo, status, raw_response, created_at, settled_at)
        SELECT 'in', 'pro_purchase', 'elix', pp.amount_elix, NULL, pp.transfer_request_id, NULL, pp.playfab_id,
               'market-terminal pro ' || pp.plan,
               CASE pp.status
                   WHEN 'confirmed' THEN 'confirmed'
                   WHEN 'expired'   THEN 'expired'
                   WHEN 'denied'    THEN 'denied'
                   ELSE 'created'
               END,
               NULL, pp.created_at, pp.confirmed_at
        FROM pro_purchases pp
        WHERE pp.transfer_request_id IS NOT NULL
          AND NOT EXISTS (
            SELECT 1 FROM payment_transactions t
            WHERE t.transfer_request_id = pp.transfer_request_id AND t.direction = 'in'
        )
        ORDER BY pp.created_at
    """)


def _store_dex_trades(conn, trades):
    """Shared insert logic for dex-style trades, used by the overview feed,
    the per-player trade history, and the per-token trade history -- they're
    all the same shape and land in the same deduped table. `trader` is
    coalesced to the 'anonymous' sentinel (never left NULL) so a real
    username never collides with a literal NULL. Upserts rather than
    INSERT OR IGNORE (see issue #110 / _migrate_dex_feed_trader_key):
    `trader` is not part of the primary key, since upstream re-reports a
    player's historical trades under their current username after they
    rename -- re-polling an already-stored trade under a new trader name
    updates that row's trader (and anonymous flag, which upstream may
    revise alongside a rename) in place instead of inserting a duplicate."""
    c = conn.cursor()
    for trade in trades or []:
        c.execute(
            """
            INSERT INTO dex_feed
            (at, trader, anonymous, buyback, side, ticker, token_amount, elix_amount, price)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT (at, ticker, side, token_amount, elix_amount)
            DO UPDATE SET trader = excluded.trader, anonymous = excluded.anonymous
            """,
            (
                trade.get("at"), trade.get("trader") or "anonymous",
                int(bool(trade.get("anonymous"))), int(bool(trade.get("buyback"))),
                trade.get("side"), trade.get("ticker"),
                trade.get("tokenAmount"), trade.get("elixAmount"), trade.get("price"),
            ),
        )


def store_overview(data: dict):
    """Persist one /explorer/api/overview payload. Safe to call repeatedly --
    every table uses INSERT OR IGNORE (or, for dex_feed/elix_feed, an
    upsert -- see issue #110) on a natural key, so re-polling the same
    rolling feed windows never creates duplicate rows."""
    with get_conn() as conn:
        c = conn.cursor()
        s = data.get("stats", {}) or {}
        at = data.get("at")

        c.execute(
            """
            INSERT OR IGNORE INTO snapshots
            (at, phase, elix_price, pool_elix, pool_cash, circulating_elix,
             swap_volume_cash_today, swap_trades_today, dex_volume_elix_24h,
             dex_trades_24h, elix_holders, elix_top10_pct, elix_gini)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                at, s.get("phase"), s.get("elixPrice"), s.get("poolElix"),
                s.get("poolCash"), s.get("circulatingElix"),
                s.get("swapVolumeCashToday"), s.get("swapTradesToday"),
                s.get("dexVolumeElix24h"), s.get("dexTrades24h"),
                s.get("elixHolders"), s.get("elixTop10Pct"), s.get("elixGini"),
            ),
        )

        for point in data.get("chart", []) or []:
            c.execute(
                "INSERT OR IGNORE INTO chart_points (t, p) VALUES (?, ?)",
                (point.get("t"), point.get("p")),
            )

        tiers = data.get("elixTiers", {}) or {}
        if tiers:
            c.execute(
                """
                INSERT OR IGNORE INTO elix_tiers (at, total, t1, t2_10, t11_50, rest)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    at, tiers.get("total"), tiers.get("t1"),
                    tiers.get("t2_10"), tiers.get("t11_50"), tiers.get("rest"),
                ),
            )

        sec = data.get("liquiditySecurity", {}) or {}
        if sec:
            c.execute(
                """
                INSERT OR IGNORE INTO liquidity_security
                (at, pooled_elix, secured_elix, live_tokens, vaulted_tokens, timelocked_tokens)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    at, sec.get("pooledElix"), sec.get("securedElix"),
                    sec.get("liveTokens"), sec.get("vaultedTokens"), sec.get("timelockedTokens"),
                ),
            )

        for tok in data.get("topTokens", []) or []:
            c.execute(
                """
                INSERT OR IGNORE INTO top_tokens
                (snapshot_at, ticker, name, price, liquidity_elix, volume_elix, holders)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    at, tok.get("ticker"), tok.get("name"), tok.get("price"),
                    tok.get("liquidityElix"), tok.get("volumeElix"), tok.get("holders"),
                ),
            )

        _store_dex_trades(conn, data.get("dexFeed", []))

        # Upserts rather than INSERT OR IGNORE -- same rationale as
        # _store_dex_trades above (see issue #110): `trader` is not part of
        # elix_feed's primary key either, so a re-poll of an already-stored
        # transfer under a renamed username updates trader in place.
        for trade in data.get("elixFeed", []) or []:
            c.execute(
                """
                INSERT INTO elix_feed (at, trader, side, elix, cash)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT (at, side, elix, cash) DO UPDATE SET trader = excluded.trader
                """,
                (
                    trade.get("at"), trade.get("trader"), trade.get("side"),
                    trade.get("elix"), trade.get("cash"),
                ),
            )

        _store_vitrine_if_changed(c, at, data.get("vitrineTreasury"))
        _store_network_overview_if_changed(c, at, data.get("names"), data.get("relay"))


def _store_vitrine_if_changed(c, at, block) -> None:
    """overview.vitrineTreasury: a row only when a value differs from the
    newest stored row (PK seek), so the 30s poll adds almost nothing."""
    v = _blk(block)
    if not v or not at:
        return
    row = (_num(v.get("elix")), _num(v.get("fromMintElix")), _num(v.get("fromFeesElix")),
           _num(v.get("secondaryVolumeElix")), _int(v.get("minted")),
           _num(v.get("fromNamesElix")), _num(v.get("fromRelayElix")))
    last = c.execute(
        "SELECT elix, from_mint_elix, from_fees_elix, secondary_volume_elix, minted,"
        " from_names_elix, from_relay_elix"
        " FROM vitrine_treasury_snapshots ORDER BY at DESC LIMIT 1"
    ).fetchone()
    if last is not None and tuple(last) == row:
        return
    c.execute("INSERT OR IGNORE INTO vitrine_treasury_snapshots VALUES (?, ?, ?, ?, ?, ?, ?, ?)", (at, *row))


def _store_network_overview_if_changed(c, at, names, relay) -> None:
    """overview.names/relay: change-only row; nothing when both blocks are absent."""
    n, r = _blk(names), _blk(relay)
    if not (n or r) or not at:
        return
    row = (_int(n.get("held")), _int(n.get("owners")), _int(n.get("listed")), _num(n.get("salesElix24h")),
           _num(r.get("paidYesterdayElix")), _num(r.get("poolElix")),
           _int(r.get("owned")), _int(r.get("unowned")), _int(r.get("total")))
    last = c.execute(
        "SELECT names_held, names_owners, names_listed, names_sales_elix_24h, relay_paid_yesterday_elix,"
        " relay_pool_elix, relay_owned, relay_unowned, relay_total"
        " FROM network_overview_snapshots ORDER BY at DESC LIMIT 1"
    ).fetchone()
    if last is not None and tuple(last) == row:
        return
    c.execute("INSERT OR IGNORE INTO network_overview_snapshots VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", (at, *row))


def record_primary_name(c, username: str, primary_name: str | None, seen_at: str, key_present: bool = False) -> None:
    """Upsert one observed player -> .elix link. A payload that carries the key with no name
    writes the sentinel '' (the player now has none, so their old link ends, FM15); a payload
    without the key writes nothing (old-shape payloads must not wipe links)."""
    if not primary_name:
        if not key_present:
            return
        primary_name = ""
    prev = c.execute("SELECT primary_name FROM player_primary_names WHERE username = ? "
                     "ORDER BY last_seen_at DESC LIMIT 1", (username,)).fetchone()
    if prev and prev[0] and prev[0] != primary_name:
        # Upstream names each owner by their primary name, so every name filed under the old
        # one is now stale: mark it for the next recheck (network_poller.queue_new_player_names).
        c.execute("UPDATE names_registry SET checked_at = NULL WHERE owner = ?", (prev[0],))
    c.execute(
        "INSERT INTO player_primary_names VALUES (?, ?, ?, ?)"
        " ON CONFLICT(username, primary_name) DO UPDATE SET last_seen_at = excluded.last_seen_at",
        (username, primary_name, seen_at, seen_at),
    )


def norm_at(s: str) -> str:
    """Any ISO-8601 timestamp -> UTC, milliseconds, 'Z' (one dedupe spelling)."""
    d = datetime.fromisoformat(s.replace("Z", "+00:00"))
    if d.tzinfo is None:
        d = d.replace(tzinfo=timezone.utc)
    return d.astimezone(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def _store_names_events(c, events, first_seen_at) -> int:
    n = 0
    for e in events:
        name, kind, at = _txt(e.get("name")), _txt(e.get("kind")), _txt(e.get("at"))
        if not (name and kind and at):
            continue
        try:
            at = norm_at(at)
        except ValueError:
            continue
        # OR IGNORE: actor/counterparty drift upstream (current primary names); keep first seen.
        n += c.execute(
            "INSERT OR IGNORE INTO names_events VALUES (?, ?, ?, ?, ?, ?, ?)",
            (name, kind, at, _num(e.get("priceElix")), _txt(e.get("actor")),
             _txt(e.get("counterparty")), first_seen_at),
        ).rowcount
    return n


def store_names_events(events: list[dict], first_seen_at: str) -> int:
    with get_conn() as c:
        return _store_names_events(c, events, first_seen_at)


def upsert_names_registry(payload: dict, checked_at: str) -> None:
    name = _txt(payload.get("name"))
    if not name or payload.get("valid") is False:
        return
    listing, prot = _blk(payload.get("listing")), _blk(payload.get("protectedFor"))
    with get_conn() as c:
        c.execute(
            "INSERT OR REPLACE INTO names_registry VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (name, _txt(payload.get("status")), _txt(payload.get("owner")), _txt(payload.get("heldUntil")),
             _txt(prot.get("label")), _txt(payload.get("expiresAt")), _txt(payload.get("registeredAt")),
             _num(payload.get("lastSaleElix")), _txt(listing.get("id")), _num(listing.get("priceElix")),
             len(name), checked_at),
        )
        _store_names_events(c, [{**e, "name": name} for e in payload.get("history") or []], checked_at)


def store_names_market(fetched_at: str, stats: dict, market_stats: dict, state: dict) -> None:
    s, m = _blk(stats), _blk(market_stats)
    with get_conn() as c:
        c.execute(
            "INSERT OR IGNORE INTO names_market_snapshots VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (fetched_at, _int(s.get("names")), _int(s.get("owners")), _int(m.get("listed", s.get("listed"))),
             _num(m.get("floorElix")), _num(m.get("volume24hElix")), _num(m.get("volume7dElix")),
             _int(m.get("sales24h")), _int(m.get("sales7d")), _num(s.get("toTreasuryElix")),
             _num(_blk(state).get("elixPriceCash")),
             json.dumps(_blk(state).get("pricesElix")) if _blk(state).get("pricesElix") else None,
             _txt(_blk(state).get("headStartEndsAt"))),
        )


def store_names_listings(fetched_at: str, listings: list[dict]) -> None:
    with get_conn() as c:
        for l in listings:
            if _txt(l.get("name")):
                c.execute("INSERT OR IGNORE INTO names_listings VALUES (?, ?, ?, ?, ?)",
                          (fetched_at, l["name"], _txt(l.get("id")), _num(l.get("priceElix")), _txt(l.get("seller"))))


def names_to_recheck() -> list[str]:
    with get_conn() as c:
        return [r[0] for r in c.execute("SELECT name FROM names_registry WHERE status IS NOT 'available' ORDER BY name")]


def names_stale() -> list[str]:
    """Names marked for a recheck (their owner changed primary name)."""
    with get_conn() as c:
        return [r[0] for r in c.execute("SELECT name FROM names_registry WHERE checked_at IS NULL ORDER BY name")]


def newest_names_event_at() -> str | None:
    with get_conn() as c:
        return c.execute("SELECT MAX(at) FROM names_events").fetchone()[0]

def store_relay_map(fetched_at: str, payload: dict, full: bool) -> int:
    """Hub rows always; plot rows for every plot when `full`, else only plots whose
    owner/state/price/listing changed since their latest row. Returns plot rows written."""
    relays, hubs = payload.get("relays"), payload.get("hubs")
    if not isinstance(relays, list) or not isinstance(hubs, list):
        logger.warning("relay map payload missing relays/hubs; nothing stored")
        return 0
    basis = _txt(payload.get("estimateBasis"))
    n = 0
    with get_conn() as c:
        for h in hubs:
            h = _blk(h)
            if _txt(h.get("key")):
                c.execute("INSERT OR IGNORE INTO relay_hub_snapshots VALUES (?, ?, ?, ?, ?)",
                          (fetched_at, h["key"], _num(h.get("fees7d")), _num(h.get("earn7d")),
                           _txt(h.get("estimateBasis")) or basis))
        last = {} if full else {
            r[0]: tuple(r[1:]) for r in c.execute(
                "SELECT relay_id, owner, state, price, listing_id FROM relay_map_snapshots m"
                " WHERE fetched_at = (SELECT MAX(fetched_at) FROM relay_map_snapshots WHERE relay_id = m.relay_id)")}
        for p in relays:
            p = _blk(p)
            rid = _int(p.get("id"))
            if rid is None:
                continue
            key = (_txt(p.get("owner")), _txt(p.get("state")), _num(p.get("price")), _txt(p.get("listingId")))
            if not full and last.get(rid) == key:
                continue
            n += c.execute(
                "INSERT OR IGNORE INTO relay_map_snapshots VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (fetched_at, rid, _int(p.get("q")), _int(p.get("r")), _int(p.get("ring")), _txt(p.get("near")),
                 key[1], key[0], key[2], _num(p.get("earn7d")), _num(p.get("worst")), _int(p.get("rank")),
                 None if p.get("estimated") is None else int(bool(p["estimated"])), key[3]),
            ).rowcount
    return n


def store_relay_detail(payload: dict) -> None:
    rid = _int(payload.get("id"))
    if rid is None:
        return
    with get_conn() as c:
        days, sales = payload.get("days"), payload.get("sales")
        for d in days if isinstance(days, list) else []:
            d = _blk(d)
            if _txt(d.get("day")):  # upsert: a day's figure may settle; a NULL never overwrites a good one
                c.execute(
                    "INSERT INTO relay_days VALUES (?, ?, ?) ON CONFLICT(relay_id, day) DO UPDATE SET "
                    "alloc_elix = COALESCE(excluded.alloc_elix, relay_days.alloc_elix)",
                    (rid, d["day"], _num(d.get("alloc"))))
        for s in sales if isinstance(sales, list) else []:
            s = _blk(s)
            kind = _txt(s.get("kind"))
            try:
                at = norm_at(s["at"]) if _txt(s.get("at")) else None
            except ValueError:
                at = None
            if at and kind:
                c.execute("INSERT OR IGNORE INTO relay_sales VALUES (?, ?, ?, ?, ?)",
                          (rid, at, kind, _num(s.get("price")), _txt(s.get("by"))))


def last_relay_sweep_at() -> str | None:
    with get_conn() as c:
        r = c.execute("SELECT at FROM network_job_state WHERE job = 'relay_sweep'").fetchone()
        return r[0] if r else None


def record_relay_sweep(at: str) -> None:
    with get_conn() as c:
        c.execute("INSERT OR REPLACE INTO network_job_state VALUES ('relay_sweep', ?)", (at,))


def network_job_at(job: str) -> str | None:
    with get_conn() as c:
        r = c.execute("SELECT at FROM network_job_state WHERE job = ?", (job,)).fetchone()
        return r[0] if r else None


def record_network_job(job: str, at: str) -> None:
    with get_conn() as c:
        c.execute("INSERT OR REPLACE INTO network_job_state VALUES (?, ?)", (job, at))


def set_network_closed(site: str, closed: bool, at: str) -> None:
    """Row present = `site` closed upstream since `at` (kept from first sighting); removed when open."""
    with get_conn() as c:
        if closed:
            c.execute("INSERT OR IGNORE INTO network_job_state VALUES (?, ?)", (f"closed:{site}", at))
        else:
            c.execute("DELETE FROM network_job_state WHERE job = ?", (f"closed:{site}",))


def network_closed_since(site: str) -> str | None:
    return network_job_at(f"closed:{site}")


def names_registry_names(status: str | None = None) -> set[str]:
    with get_conn() as c:
        if status:
            return {r[0] for r in c.execute("SELECT name FROM names_registry WHERE status = ?", (status,))}
        return {r[0] for r in c.execute("SELECT name FROM names_registry")}


def _downsampled(
    conn, table: str, time_col: str, select_cols: str, where_sql: str, params: tuple, max_points: int,
    entity_filtered: bool | None = None,
) -> list:
    """Evenly downsample rows matching `where_sql` to at most `max_points`.

    Was a ROW_NUMBER()/COUNT() OVER() window-function pass over every
    matching row -- correct, but SQLite can't use an index to satisfy that
    (confirmed via EXPLAIN QUERY PLAN: always a full "SCAN" + "USE TEMP
    B-TREE FOR ORDER BY", even with an index on `time_col`), so cost was
    O(matching rows) *before* downsampling, every request, and grows
    forever right along with the table -- the real reason elix_tiers/
    liquidity_security stayed multi-second even after #154/#157 capped the
    *response* size, not the *scan* cost (issue #172).

    For an unfiltered (`where_sql` empty) call -- elix_tiers/
    liquidity_security/chart_points, which downsample the *whole*,
    unbounded-growth table -- count matches, then keep every `stride`-th
    row by rowid, ordered by `time_col` via a plain indexed scan: no
    window function, no sort. Relies on rowid (SQLite's implicit
    insertion-order rowid) tracking `time_col` order, which holds when
    every row in the table participates.

    For a *filtered* call (player/token/etc. history, `where_sql` present)
    that rowid-tracks-time assumption stops applying to the filtered
    subset even though it still holds for the table as a whole: confirmed
    live (a fabricated-looking multi-day gap on a player's portfolio
    chart, investigated directly against production data) that a single
    watched entity's rows land at a near-fixed offset in the *global*
    rowid stream, because a fixed-order polling loop (e.g.
    poll_watchlist() writing one row per watched player, same order every
    cycle) always inserts that entity's row at roughly the same position
    relative to every other entity's writes in between. `rowid % stride`
    then filters on that fixed offset against `stride` -- for an
    unlucky/aliasing stride it can miss nearly all of that entity's real
    rows for an extended stretch, not just sample them unevenly. Row-number
    the *filtered* subset itself instead (`ROW_NUMBER() OVER (ORDER BY
    time_col)` scoped inside the WHERE, not over the whole table), so the
    stride applies evenly to this entity's own row sequence. This re-adds
    the window-function/no-index cost the whole-table path above avoids,
    but scoped to one entity's own (indexed, comparatively small) row
    count rather than the shared table's unbounded total, so it doesn't
    reintroduce the issue #172 regression.

    `entity_filtered` says which path applies, since a time-bound-only
    `where_sql` (the recent/older split in _history_with_downsampled_tail)
    is still "every row participates" within that range. Defaults to
    `bool(where_sql)` for direct callers."""
    if entity_filtered is None:
        entity_filtered = bool(where_sql)
    n = conn.execute(f"SELECT COUNT(*) AS n FROM {table} {where_sql}", params).fetchone()["n"]  # noqa: S608
    if n == 0:
        return []
    stride = max(1, n // max_points)
    if not entity_filtered:
        stride_where = f"{where_sql} AND rowid % ? = 0" if where_sql else "WHERE rowid % ? = 0"
        return conn.execute(
            f"SELECT {select_cols} FROM {table} {stride_where} ORDER BY {time_col} ASC",  # noqa: S608
            (*params, stride),
        ).fetchall()
    return conn.execute(
        f"""
        WITH filtered AS (
            SELECT {select_cols}, ROW_NUMBER() OVER (ORDER BY {time_col}) AS _rn
            FROM {table} {where_sql}
        )
        SELECT {select_cols} FROM filtered WHERE (_rn - 1) % ? = 0 ORDER BY {time_col} ASC
        """,  # noqa: S608
        (*params, stride),
    ).fetchall()


def _history_with_downsampled_tail(
    conn, table: str, time_col: str, select_cols: str,
    where_sql: str = "", where_params: tuple = (),
    recent_days: int = 7, max_older_points: int = 2000, max_recent_points: int = 2000,
) -> list[dict]:
    """Full resolution for the most recent `recent_days` up to
    `max_recent_points` (0 recent_days = no recent carve-out -- downsample
    the whole range), evenly downsampled to at most `max_older_points` rows
    for anything older. Every one of these history tables grows forever
    with no natural cap (a poll every POLL_SECONDS/TOKEN_SWEEP_SECONDS/etc,
    indefinitely) -- confirmed live as a real production incident:
    bundling several of these into one response produced a ~29s, ~12MB
    request, and even split back into independent requests a single one of
    them still took 18+ seconds.

    The "recent" slice being uncapped (any resolution up to the raw poll
    cadence) was itself a second, still-live instance of the same root
    cause (issue #157): at POLL_SECONDS=30, 7 days of full resolution is
    ~20,160 rows / ~900KB for chart_points alone, served fresh on every
    request -- and since PriceGlowChart/frontend does no client-side
    thinning, that's the steady-state per-request cost, not a one-time
    artifact, repeating on every Dashboard refetchInterval tick (20s) and
    every page navigation. Now downsampled the same way as the older
    slice once it exceeds max_recent_points.

    `table`/`time_col`/`select_cols`/`where_sql` are always literal
    strings from call sites in this file, never user input -- same
    allowlisting pattern as EXPORTABLE_TABLES in app.py."""
    if recent_days > 0:
        cutoff = (datetime.now(timezone.utc) - timedelta(days=recent_days)) \
            .isoformat(timespec="milliseconds").replace("+00:00", "Z")
        recent_where = f"{where_sql} AND {time_col} >= ?" if where_sql else f"WHERE {time_col} >= ?"
        recent_params = (*where_params, cutoff)
        recent_rows = _downsampled(
            conn, table, time_col, select_cols, recent_where, recent_params, max_recent_points,
            entity_filtered=bool(where_sql),
        )
        older_where = f"{where_sql} AND {time_col} < ?" if where_sql else f"WHERE {time_col} < ?"
        older_params = (*where_params, cutoff)
    else:
        recent_rows = []
        older_where = where_sql
        older_params = where_params

    older_rows = _downsampled(
        conn, table, time_col, select_cols, older_where, older_params, max_older_points,
        entity_filtered=bool(where_sql),
    )

    return [dict(r) for r in older_rows] + [dict(r) for r in recent_rows]


def elix_tiers_history() -> list[dict]:
    """No timeframe picker consumes this (see wealth-tiers-chart.tsx) --
    downsampled across the whole range, no recent-window carve-out needed."""
    with get_conn() as conn:
        return _history_with_downsampled_tail(
            conn, "elix_tiers", "at", "at, total, t1, t2_10, t11_50, rest",
            recent_days=0, max_older_points=1000,
        )


def liquidity_security_history() -> list[dict]:
    """Same rationale as elix_tiers_history above -- no timeframe picker
    consumes this (see liquidity-area-chart.tsx)."""
    with get_conn() as conn:
        return _history_with_downsampled_tail(
            conn, "liquidity_security", "at",
            "at, pooled_elix, secured_elix, live_tokens, vaulted_tokens, timelocked_tokens",
            recent_days=0, max_older_points=1000,
        )


def chart_points_history() -> list[dict]:
    """Site-wide ELIX price series behind the Dashboard hero chart. Same
    downsampling rationale as token_price_history -- full resolution for
    the last 7 days, downsampled beyond that."""
    with get_conn() as conn:
        return _history_with_downsampled_tail(conn, "chart_points", "t", "t, p")


def data_collection_start() -> str | None:
    """Earliest `fetched_at` recorded in `snapshots` -- i.e. when this
    project started polling, not when the game's own market went live.
    Powers the site-wide 'data collected since' footnote."""
    with get_conn() as conn:
        row = conn.execute("SELECT MIN(fetched_at) AS m FROM snapshots").fetchone()
    return row["m"] if row else None


def dex_feed_collection_start() -> str | None:
    """Earliest trade timestamp captured in the shared dex feed."""
    with get_conn() as conn:
        row = conn.execute("SELECT MIN(at) AS m FROM dex_feed").fetchone()
    return row["m"] if row else None


def token_price_history(ticker: str) -> list[dict]:
    """Price history for one ticker from its own dex_feed trades -- each
    point is a real trade's `at`/price, not a token_detail poll snapshot.
    Used to be sourced from a per-sweep-cycle snapshot (first the
    partner-API token_prices table, then token_detail); either way, a
    point's timestamp was really "whenever this sweep happened to run",
    not when the price actually moved -- fine at a 60s cadence, but with
    TOKEN_SWEEP_SECONDS slowed down for req/min (see poller.py), that
    smears every real price move onto the next poll boundary and can
    hide intra-interval moves entirely. dex_feed already has every trade
    at its exact timestamp regardless of poll cadence (same source
    market_heatmap()'s pct-change windows already trust), so this is
    both more accurate and cadence-independent. liquidity_elix/circulating
    stay NULL here (not a per-trade figure) -- see latest_token_prices()
    for current liquidity/circulating instead. Full resolution for the
    last 7 days (matches every PriceGlowChart timeframe tab up to 7D),
    downsampled beyond that -- see _history_with_downsampled_tail."""
    with get_conn() as conn:
        return _history_with_downsampled_tail(
            conn,
            "(SELECT ticker, at AS fetched_at, price, NULL AS liquidity_elix, "
            "NULL AS circulating FROM dex_feed)",
            "fetched_at", "fetched_at, price, liquidity_elix, circulating",
            "WHERE ticker = ?", (ticker,),
        )


def top_tokens_history(ticker: str) -> list[dict]:
    """History for one ticker from the free top-5 leaderboard, for whenever it
    happened to be in the top 5 at poll time. Same downsampling rationale
    as token_price_history above."""
    with get_conn() as conn:
        return _history_with_downsampled_tail(
            conn, "top_tokens", "snapshot_at",
            "snapshot_at, price, liquidity_elix, volume_elix, holders",
            "WHERE ticker = ?", (ticker,),
        )


def known_tickers() -> list[str]:
    """Every ticker we've ever observed, from the free public feeds and the
    token directory/search (token_universe, which sees tokens that never
    traded). Used to decide which tickers to look up via the authenticated
    partner-API price endpoint (which covers far more tokens than the top-5 list)."""
    with get_conn() as conn:
        rows = conn.execute(
            """
            SELECT ticker FROM top_tokens
            UNION
            SELECT ticker FROM dex_feed
            UNION
            SELECT ticker FROM token_universe
            """
        ).fetchall()
    return sorted({r["ticker"] for r in rows if r["ticker"]})


def known_players() -> list[str]:
    """Every player username we've ever observed -- mirrors known_tickers()
    for the same reason: there's no upstream player directory/leaderboard
    endpoint (confirmed, see docs/engineering-notes.md), so this is built from every trader
    name that's ever shown up in stored trade feeds or watchlist snapshots,
    not fetched from a real directory. Powers /api/search. Anonymous dex
    trades are excluded -- the rest of the app already hides that trader's
    real name behind "anonymous" (see app.py's trader_totals logic), so
    surfacing it here via search would leak identity the UI otherwise
    deliberately hides."""
    with get_conn() as conn:
        rows = conn.execute(
            """
            SELECT trader AS username FROM dex_feed WHERE trader IS NOT NULL AND anonymous = 0
            UNION
            SELECT trader AS username FROM elix_feed WHERE trader IS NOT NULL
            UNION
            SELECT username FROM player_snapshots
            """
        ).fetchall()
        links = {
            r["old_username"]: r["canonical_username"]
            for r in conn.execute(
                "SELECT old_username, canonical_username FROM player_identity_links "
                "WHERE status = 'approved' AND valid_until IS NULL"   # a cut-over old name is its own player
            ).fetchall()
        }
    return sorted({links.get(r["username"], r["username"]) for r in rows if r["username"]})


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def canonical_username(username: str) -> str:
    with get_conn() as conn:
        row = conn.execute(
            "SELECT canonical_username FROM player_identity_links "
            "WHERE old_username = ? COLLATE NOCASE AND status = 'approved' AND valid_until IS NULL",
            (username,),
        ).fetchone()
    return row["canonical_username"] if row else username


class AliasSet(NamedTuple):
    canonical: str
    names: list[str]                    # merged with no time limit
    before: list[tuple[str, str]]       # (old name, valid_until): merged only where row time < valid_until
    after: list[tuple[str, str]]        # (name, valid_until): its own rows only where row time >= valid_until


def alias_set(username: str) -> AliasSet:
    """The names whose rows belong to `username`'s player, one connection.

    A link with `valid_until` NULL merges its old name with no time limit. A cut-over
    link (valid_until set) means the old name was later reused by a different player:
    the canonical player owns the old name's rows only BEFORE valid_until, and the
    old name itself (as `username`) is its new holder, owning its own rows only
    AT/AFTER valid_until. In that case `username` is not in `names`: its rows are
    reachable only through `after`. Query rows with alias_where(), never by `names` alone.

    A case-only variant of a stored username (e.g. "Vitzy" vs "vitzy") is the same
    account -- callers match with `COLLATE NOCASE`, so it resolves without a link."""
    with get_conn() as conn:
        row = conn.execute(
            "SELECT old_username, canonical_username, valid_until FROM player_identity_links "
            "WHERE old_username = ? COLLATE NOCASE AND status = 'approved'",
            (username,),
        ).fetchone()
        names: list[str] = []
        after: list[tuple[str, str]] = []
        if row is None:
            canon, names = username, [username]
        elif row["valid_until"] is None:
            canon, names = row["canonical_username"], [username]
            own = conn.execute(   # canon was itself cut over: only its rows from the cut-over on
                "SELECT old_username, valid_until FROM player_identity_links "
                "WHERE old_username = ? COLLATE NOCASE AND status = 'approved' AND valid_until IS NOT NULL",
                (canon,),
            ).fetchone()
            if own is None:
                names.insert(0, canon)
            else:
                after = [(own["old_username"], own["valid_until"])]
        else:
            canon, after = username, [(row["old_username"], row["valid_until"])]
        before: list[tuple[str, str]] = []
        for r in conn.execute(
            "SELECT old_username, valid_until FROM player_identity_links "
            "WHERE canonical_username = ? COLLATE NOCASE AND status = 'approved'",
            (canon,),
        ).fetchall():
            if r["valid_until"] is None:
                names.append(r["old_username"])
            else:
                before.append((r["old_username"], r["valid_until"]))
    return AliasSet(canon, list(dict.fromkeys(names)), before, after)


def alias_where(a: AliasSet, col: str, time_col: str) -> tuple[str, list]:
    """Parenthesised SQL fragment + params selecting `col` rows that belong to the
    alias set. `col` and `time_col` are code constants, never request input (they are
    interpolated). Each term is the same NOCASE equality the callers always used, so
    the trader indexes on dex_feed/elix_feed still serve every OR term. Row times
    compare as strings: valid_until is YYYY-MM-DDTHH:MM:SS UTC and every stored row
    time starts with that 19-char UTC prefix, so a row stamped in the cut-over second
    counts as AFTER it."""
    terms: list[str] = []
    params: list = []
    if a.names:
        terms.append(f"{col} COLLATE NOCASE IN ({','.join('?' * len(a.names))})")
        params.extend(a.names)
    for name, until in a.before:
        terms.append(f"({col} = ? COLLATE NOCASE AND {time_col} < ?)")
        params.extend((name, until))
    for name, until in a.after:
        terms.append(f"({col} = ? COLLATE NOCASE AND {time_col} >= ?)")
        params.extend((name, until))
    return "(" + " OR ".join(terms) + ")", params


def resolve_alias_set(username: str) -> list[str]:
    """Every name in `username`'s alias set, cut-over names included. Display only
    (e.g. past usernames): query rows with alias_where(alias_set(...)), never by
    this list. With no cut-over link this is `username` plus every approved
    old-username that resolves to the same canonical name."""
    a = alias_set(username)
    return list(dict.fromkeys([*a.names, *(n for n, _ in a.before), *(n for n, _ in a.after)]))


_CUTOVER_RE = re.compile(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}")


def set_link_cutover(old_username: str, valid_until: str | None, reviewed_by: str, now: str | None = None) -> str:
    """Owner action: after `valid_until` the old name belongs to its new holder, not to
    the canonical player. Only on an approved link. None clears it. Setting also moves
    every user's star on the old name to the canonical name, in the same transaction
    (a star placed on the old name afterwards belongs to the new holder). Returns
    ok | not_found | not_approved | same_account | bad_time."""
    now = now or _now_iso()
    if valid_until is not None:
        if not isinstance(valid_until, str) or not _CUTOVER_RE.fullmatch(valid_until):
            return "bad_time"
        try:
            datetime.fromisoformat(valid_until)
        except ValueError:
            return "bad_time"
    with get_conn() as conn:
        conn.execute("BEGIN IMMEDIATE")
        row = conn.execute(
            "SELECT old_username, canonical_username, status, valid_until FROM player_identity_links "
            "WHERE old_username = ? COLLATE NOCASE",
            (old_username,),
        ).fetchone()
        if row is None:
            return "not_found"
        if row["status"] != "approved":
            return "not_approved"
        if valid_until is not None and link_id_evidence(conn, row["old_username"], row["canonical_username"])[0] == "same_account":
            return "same_account"   # computed live: links approved before id evidence have no stored verdict
        conn.execute(
            "UPDATE player_identity_links SET valid_until = ?, reviewed_at = ?, reviewed_by = ? "
            "WHERE old_username = ?",
            (valid_until, now, reviewed_by, row["old_username"]),
        )
        if valid_until is None:   # a link into the old name hopped over it while it was cut over: re-point, as approve_rename does
            conn.execute(
                "UPDATE player_identity_links SET canonical_username = ? "
                "WHERE canonical_username = ? COLLATE NOCASE AND status = 'approved'",
                (row["canonical_username"], row["old_username"]),
            )
        elif row["valid_until"] is None:   # first application only; a re-set keeps the new holder's stars
            conn.execute(
                "UPDATE OR IGNORE starred SET ref = ? WHERE kind = 'player' AND ref = ? COLLATE NOCASE",
                (row["canonical_username"], row["old_username"]),
            )
            conn.execute(   # leftovers: that user already starred the canonical name
                "DELETE FROM starred WHERE kind = 'player' AND ref = ? COLLATE NOCASE",
                (row["old_username"],),
            )
    return "ok"


class RenameGroupError(ValueError):
    """A group action the owner can't do; `.code` is the API error."""
    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


def _group_canonical(conn, name: str) -> str:
    row = conn.execute(
        "SELECT canonical_username FROM player_identity_links "
        "WHERE old_username = ? COLLATE NOCASE AND status = 'approved' AND valid_until IS NULL",
        (name,),
    ).fetchone()
    return row["canonical_username"] if row else name


def _shares_id(conn, a: str, b: str) -> bool:
    """Some PlayFab id has been seen under both names. The only evidence a group
    action needs (not the link verdict, which reads different_accounts for a
    reused name even when the id is shared)."""
    return conn.execute(
        "SELECT 1 FROM player_ids x JOIN player_ids y ON x.playfab_id = y.playfab_id "
        "WHERE x.name = ? COLLATE NOCASE AND y.name = ? COLLATE NOCASE LIMIT 1",
        (a, b),
    ).fetchone() is not None


def _check_new_group_name(conn, canon: str, name: str) -> None:
    """Refusals for a name that is not yet in canon's group (nothing is written)."""
    if conn.execute(
        "SELECT 1 FROM player_identity_links WHERE old_username = ? COLLATE NOCASE AND status = 'approved'",
        (name,),
    ).fetchone():
        raise RenameGroupError("in_another_group")
    if not _shares_id(conn, canon, name):
        raise RenameGroupError("not_id_confirmed")
    if conn.execute(
        "SELECT 1 FROM player_identity_links WHERE canonical_username = ? COLLATE NOCASE AND status = 'approved'",
        (name,),
    ).fetchone():
        raise RenameGroupError("is_a_group")


def _drop_unapproved(conn, name: str) -> None:
    conn.execute(
        "DELETE FROM player_identity_links WHERE old_username = ? COLLATE NOCASE AND status != 'approved'",
        (name,),
    )


def set_group_current_name(group: str, new_name: str, reviewed_by: str, now: str | None = None) -> str:
    """Owner action: make `new_name` the group's current (canonical) name, keeping the
    group flat. `new_name` is an existing member or a new name that shares a player id
    with the group. Cut-over links keep their valid_until. Returns the new canonical;
    raises RenameGroupError."""
    now = now or _now_iso()
    with get_conn() as conn:
        conn.execute("BEGIN IMMEDIATE")
        canon = _group_canonical(conn, group)
        if new_name.casefold() == canon.casefold():
            raise RenameGroupError("already_current")
        member = conn.execute(
            "SELECT old_username, confidence_pct, valid_until FROM player_identity_links "
            "WHERE old_username = ? COLLATE NOCASE AND canonical_username = ? COLLATE NOCASE AND status = 'approved'",
            (new_name, canon),
        ).fetchone()
        if member is not None:
            if member["valid_until"] is not None:
                raise RenameGroupError("cut_over_name")
            new, confidence = member["old_username"], member["confidence_pct"]
        else:
            _check_new_group_name(conn, canon, new_name)
            new, confidence = new_name, 100.0
        if conn.execute(   # canon as an approved old name can only be a cut-over link
            "SELECT 1 FROM player_identity_links WHERE old_username = ? COLLATE NOCASE AND status = 'approved'",
            (canon,),
        ).fetchone():
            raise RenameGroupError("in_another_group")
        if member is not None:
            conn.execute("DELETE FROM player_identity_links WHERE old_username = ?", (member["old_username"],))
        else:
            _drop_unapproved(conn, new)
        _drop_unapproved(conn, canon)
        conn.execute(
            "INSERT INTO player_identity_links (old_username, canonical_username, status, confidence_pct, "
            "detected_at, reviewed_at, reviewed_by) VALUES (?, ?, 'approved', ?, ?, ?, ?)",
            (canon, new, confidence, now, now, reviewed_by),
        )
        conn.execute(
            "UPDATE player_identity_links SET canonical_username = ? "
            "WHERE canonical_username = ? COLLATE NOCASE AND status = 'approved'",
            (new, canon),
        )
    refresh_link_evidence([new, canon], now)   # after the writer's `with` block has committed
    return new


def add_group_name(group: str, name: str, reviewed_by: str, now: str | None = None) -> str:
    """Owner action: add `name` to the group as an old name; it must share a player id
    with the group's canonical name. Returns the canonical; raises RenameGroupError."""
    now = now or _now_iso()
    with get_conn() as conn:
        conn.execute("BEGIN IMMEDIATE")
        canon = _group_canonical(conn, group)
        if name.casefold() == canon.casefold():
            raise RenameGroupError("same_name")
        if conn.execute(
            "SELECT 1 FROM player_identity_links WHERE old_username = ? COLLATE NOCASE "
            "AND canonical_username = ? COLLATE NOCASE AND status = 'approved'",
            (name, canon),
        ).fetchone():
            raise RenameGroupError("already_current")
        if conn.execute(   # canon as an approved old name can only be a cut-over link: its ids predate the cut-over
            "SELECT 1 FROM player_identity_links WHERE old_username = ? COLLATE NOCASE AND status = 'approved'",
            (canon,),
        ).fetchone():
            raise RenameGroupError("in_another_group")
        _check_new_group_name(conn, canon, name)
        _drop_unapproved(conn, name)
        conn.execute(
            "INSERT INTO player_identity_links (old_username, canonical_username, status, confidence_pct, "
            "detected_at, reviewed_at, reviewed_by) VALUES (?, ?, 'approved', 100.0, ?, ?, ?)",
            (name, canon, now, now, reviewed_by),
        )
    refresh_link_evidence([name, canon], now)
    return canon


# Names many accounts carry at once (upstream /player/Player answers 409 "ambiguous"; 29+
# player ids seen as "Player"). Never a rename endpoint. Casefolded.
PLACEHOLDER_NAMES = frozenset({"", "unknown", "player"})


def is_placeholder_name(name: str) -> bool:
    return name.strip().casefold() in PLACEHOLDER_NAMES


def record_rename_candidate(
    old_username: str,
    canonical_username: str,
    confidence_pct: float,
    balance_match_pct: float,
    name_similarity_pct: float,
    detected_at: str | None = None,
) -> bool:
    """Queue a pending link; False if old_username already has one or either name is a placeholder."""
    if is_placeholder_name(old_username) or is_placeholder_name(canonical_username):
        return False
    detected_at = detected_at or _now_iso()
    with get_conn() as conn:
        cur = conn.execute(
            """
            INSERT OR IGNORE INTO player_identity_links
            (old_username, canonical_username, status, confidence_pct,
             balance_match_pct, name_similarity_pct, detected_at)
            VALUES (?, ?, 'pending', ?, ?, ?, ?)
            """,
            (old_username, canonical_username, confidence_pct,
             balance_match_pct, name_similarity_pct, detected_at),
        )
        inserted = cur.rowcount > 0
    # After the writer's `with` block has committed: refresh opens its own connection.
    if inserted:
        refresh_link_evidence([old_username], now=detected_at)
    return inserted


def list_rename_candidates(status: str = "pending") -> list[dict]:
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT * FROM player_identity_links WHERE status = ? "
            "ORDER BY detected_at DESC",
            (status,),
        ).fetchall()
    return [dict(r) for r in rows]


def approve_rename(old_username: str, reviewed_by: str, now: str | None = None) -> str | None:
    """Approve a pending/rejected link; returns the canonical, None if there is no such link.
    Raises RenameGroupError("would_link_to_itself") if hopping to the live holder loops back."""
    now = now or _now_iso()
    with get_conn() as conn:
        row = conn.execute(
            "SELECT canonical_username FROM player_identity_links "
            "WHERE old_username = ? AND status IN ('pending', 'rejected')",
            (old_username,),
        ).fetchone()
        if row is None:
            return None
        canon = row["canonical_username"]
        hop = conn.execute(
            "SELECT canonical_username FROM player_identity_links "
            "WHERE old_username = ? AND status = 'approved' AND valid_until IS NULL",   # a cut-over name is its new holder
            (canon,),
        ).fetchone()
        if hop is not None:
            canon = hop["canonical_username"]
        if canon.casefold() == old_username.casefold():
            raise RenameGroupError("would_link_to_itself")
        conn.execute(
            "UPDATE player_identity_links SET status = 'approved', "
            "canonical_username = ?, reviewed_at = ?, reviewed_by = ? "
            "WHERE old_username = ?",
            (canon, now, reviewed_by, old_username),
        )
        conn.execute(
            "UPDATE player_identity_links SET canonical_username = ? "
            "WHERE canonical_username = ? AND status = 'approved'",
            (canon, old_username),
        )
    return canon


def reject_rename(old_username: str, reviewed_by: str, now: str | None = None) -> bool:
    # Matches 'approved' too so an approved merge is reversible in-product:
    # resolve_alias_set/canonical_username only honor status='approved', so
    # flipping to 'rejected' un-merges on the next query. Known limitation:
    # for a 3+-rename chain whose inbound links were re-pointed at approval
    # time, rejecting one middle link does not restore earlier links' old
    # targets -- single-rename reversal is exact, deeper chains are
    # best-effort and each link can be rejected individually.
    now = now or _now_iso()
    with get_conn() as conn:
        cur = conn.execute(
            "UPDATE player_identity_links SET status = 'rejected', "
            "reviewed_at = ?, reviewed_by = ? "
            "WHERE old_username = ? AND status IN ('pending', 'approved')",
            (now, reviewed_by, old_username),
        )
        return cur.rowcount > 0


# The owner's own game account. /messages/search never returns it, so it can't be
# looked up by name; it is never searched and an `unknown` verdict says why.
OWNER_GAME_NAME = "owner"

_SOURCE_LABELS = {
    "gems_listings": "dBay listings",
    "hall_of_tape": "hall of tape",
    "lounge_search": "lounge search",
    "media_feed": "media posts",
}


def _is_owner_name(name: str) -> bool:
    return name.casefold() == OWNER_GAME_NAME.casefold()


def _labels(rows) -> str:
    return ", ".join(sorted({_SOURCE_LABELS.get(r["source"], r["source"]) for r in rows}))


def link_id_evidence(conn, old: str, canon: str) -> tuple[str, str, str | None]:
    """(verdict, plain-language sentence, proposed cut-over time) for the rename
    old -> canon, from player_ids sightings and the latest lounge lookups only.
    Overlapping activity is never evidence. The sentence never contains an id.
    Takes `conn` so a caller can run it inside its own transaction."""
    def ids_for(name):
        return {r["playfab_id"]: r for r in conn.execute(
            "SELECT playfab_id, name, first_seen, last_seen, source FROM player_ids "
            "WHERE name = ? COLLATE NOCASE ORDER BY first_seen", (name,))}

    def lookup(name):
        if _is_owner_name(name):
            return None   # search excludes the owner's account, so a row could only be a false "not found"
        return conn.execute("SELECT * FROM player_lookup_state WHERE name = ?", (name,)).fetchone()

    ids_old, ids_canon = ids_for(old), ids_for(canon)
    l_old, l_canon = lookup(old), lookup(canon)
    status_old = l_old["status"] if l_old else None
    if l_canon is not None and l_canon["status"] == "found":
        canon_id = l_canon["playfab_id"]
    elif len(ids_canon) == 1:
        canon_id = next(iter(ids_canon))
    else:
        canon_id = None
    date = l_old["checked_at"][:10] if l_old else ""

    def proposed_time():
        for clause in ("username = ?", "username = ? COLLATE NOCASE"):   # exact spelling uses the index
            first = conn.execute(
                f"SELECT MIN(fetched_at) FROM player_snapshots WHERE {clause}", (canon,)
            ).fetchone()[0]
            if first:
                return first[:19]
        firsts = [r["first_seen"] for r in ids_canon.values()]
        return min(firsts)[:19] if firsts else None

    proposed = None
    if canon_id is None:
        if not ids_canon:
            verdict, text = "unknown", f"Unknown: no player ID has been seen for {canon} yet."
        else:
            verdict, text = "unknown", (
                f"Unknown: {canon} has been seen with {len(ids_canon)} different player IDs; "
                "waiting for a lounge search to show which one holds it now.")
    elif canon_id in ids_old:
        old_row = ids_old[canon_id]
        sources = _labels([old_row] + ([ids_canon[canon_id]] if canon_id in ids_canon else []))
        if status_old == "found" and l_old["playfab_id"] != canon_id:
            proposed = proposed_time()
            verdict, text = "different_accounts", (
                f"Name reused: {canon}'s player ID was seen as {old} ({_labels([old_row])}, until "
                f"{old_row['last_seen'][:10]}), but a lounge search on {date} shows {old} now belongs to a "
                f"different account. Keep the link with a cut-over{f' at {proposed}' if proposed else ''}.")
        elif status_old == "found" and l_old["checked_at"][:19] > (
                ids_canon[canon_id]["first_seen"] if canon_id in ids_canon else l_canon["checked_at"])[:19]:
            # "again" only when the lookup that found the old name came after the new name appeared;
            # an older lookup just predates the rename (2026-12-17: unanimous -> uunanimous)
            verdict, text = "same_account", (
                f"Same account: the same player ID appears under both names ({sources}). It is named {old} "
                f"again today (lounge search, {date}); use Make {old} current to switch back.")
        elif status_old == "not_found":
            verdict, text = "same_account", (
                f"Same account: the same player ID appears under both names ({sources}). The old name {old} "
                f"no longer resolves to any player (lounge search, {date}).")
        elif status_old == "found":
            verdict, text = "same_account", (
                f"Same account: the same player ID appears under both names ({sources}). The last lounge "
                f"search for {old} ({date}) is from before {canon} first appeared.")
        else:
            verdict, text = "same_account", f"Same account: the same player ID appears under both names ({sources})."
    elif ids_old:
        proposed = proposed_time()
        if status_old == "found" and l_canon is not None and l_canon["status"] == "found":
            verdict, text = "different_accounts", (
                f"Different accounts today: both names exist with different player IDs (lounge search, {date}). "
                f"No ID was ever seen under both names; if {old} was renamed before ID tracking began, it has "
                "since been reused: apply a cut-over instead of rejecting.")
        else:
            verdict, text = "different_accounts", (
                f"Different player IDs: every ID seen as {old} ({_labels(ids_old.values())}) differs from "
                f"{canon}'s. Either these are different accounts, or {old} was reused after {canon}'s account "
                "left it.")
    elif status_old == "crowded":
        verdict, text = "unknown", (
            f"Unknown: a lounge search for {old} is crowded (20 matches, none exact), so it can't be checked by name.")
    elif status_old == "not_found":
        verdict, text = "unknown", (
            f"Unknown: {canon}'s player ID is known, but {old} was never seen with an ID and no longer "
            f"resolves (lounge search, {date}).")
    else:
        verdict, text = "unknown", f"Unknown: no player ID has been seen for {old} yet."

    if verdict == "unknown":
        owner = old if _is_owner_name(old) else canon if _is_owner_name(canon) else None
        if owner is not None:
            text = (f"Unknown: {owner} is the owner's own game account, which lounge search can't look up; "
                    "only a player ID seen on dBay, the hall of tape or the media feed can confirm it.")
    return verdict, text, proposed


def refresh_link_evidence(names=None, now: str | None = None) -> int:
    """Recompute id_verdict / id_evidence / proposed_valid_until for every link
    (any status) touching one of `names` (NOCASE; all links when None). One
    connection. Never touches status, canonical_username or valid_until.
    Call it after the caller's own writer `with` block has exited."""
    now = now or _now_iso()
    wanted = None if names is None else {n.casefold() for n in names}
    with get_conn() as conn:
        links = [r for r in conn.execute("SELECT old_username, canonical_username FROM player_identity_links")
                 if wanted is None or r["old_username"].casefold() in wanted
                 or r["canonical_username"].casefold() in wanted]
        # Read every verdict before the first UPDATE opens the write transaction.
        evidence = [(r["old_username"], *link_id_evidence(conn, r["old_username"], r["canonical_username"]))
                    for r in links]
        for old, verdict, text, proposed in evidence:
            conn.execute(
                "UPDATE player_identity_links SET id_verdict = ?, id_evidence = ?, proposed_valid_until = ?, "
                "id_checked_at = ? WHERE old_username = ?",
                (verdict, text, proposed, now, old),
            )
    return len(links)


RENAME_GONE_DAYS = 3
RENAME_WINDOW_HOURS = 48
RENAME_CONFIDENCE_FLOOR = 60.0
RENAME_NAME_WEIGHT = 0.3
# Mirrors anon_match.MATCH_TOLERANCE_PCT (the source of truth). NOT imported:
# anon_match.py does `from db import get_conn`, and app.py imports anon_match
# before db, so a module-level `from anon_match import ...` here would import
# a half-initialised module and raise ImportError in prod.
_MATCH_TOLERANCE_PCT = 0.02


def _name_similarity_pct(a: str, b: str) -> float:
    na = re.sub(r"[^a-z0-9]", "", a.lower())
    nb = re.sub(r"[^a-z0-9]", "", b.lower())
    if not na or not nb:
        return 0.0
    return difflib.SequenceMatcher(None, na, nb).ratio() * 100.0


def _col_match_pct(old_val, new_val) -> float:
    if old_val is None or new_val is None:
        return 0.0
    err = abs(new_val - old_val) / max(abs(old_val), 1e-9)
    return max(0.0, 100.0 * (1 - err / _MATCH_TOLERANCE_PCT))


def _balance_match_pct(old_row, new_row) -> float:
    def _tot(r):
        return abs(r["elix_balance"] or 0) + abs(r["portfolio_elix"] or 0)

    # Two ~empty accounts (new players, abandoned accounts) trivially "match"
    # on balance -- that's not identity continuity evidence, so score it 0.
    if _tot(old_row) < 1.0 and _tot(new_row) < 1.0:
        return 0.0
    return (
        _col_match_pct(old_row["elix_balance"], new_row["elix_balance"])
        + _col_match_pct(old_row["portfolio_elix"], new_row["portfolio_elix"])
    ) / 2.0


def check_rename_candidate(old_username: str, canonical_username: str) -> dict:
    """On-demand score for an owner-picked pair, bypassing the gone/fresh
    timing windows detect_rename_candidates() uses -- the owner is already
    naming the pair, so there's nothing to "discover" about timing. Returns
    the same confidence/balance/name fields detect_rename_candidates()
    would record, plus `existing_link`: the current player_identity_links
    row for old_username if one already exists (old_username is that
    table's primary key, so at most one ever will), so a caller can short-
    circuit re-insertion instead of relying on INSERT OR IGNORE to no-op
    silently."""
    with get_conn() as conn:
        existing = conn.execute(
            "SELECT * FROM player_identity_links WHERE old_username = ? COLLATE NOCASE",
            (old_username,),
        ).fetchone()
        old_row = conn.execute(
            "SELECT elix_balance, portfolio_elix FROM player_snapshots "
            "WHERE username = ? COLLATE NOCASE ORDER BY fetched_at DESC LIMIT 1",
            (old_username,),
        ).fetchone()
        new_row = conn.execute(
            "SELECT elix_balance, portfolio_elix FROM player_snapshots "
            "WHERE username = ? COLLATE NOCASE ORDER BY fetched_at DESC LIMIT 1",
            (canonical_username,),
        ).fetchone()
        id_verdict, id_evidence, _ = link_id_evidence(conn, old_username, canonical_username)

    bpct = round(_balance_match_pct(old_row, new_row), 1) if (old_row and new_row) else None
    npct = round(_name_similarity_pct(old_username, canonical_username), 1)
    conf = npct if bpct is None else round((1 - RENAME_NAME_WEIGHT) * bpct + RENAME_NAME_WEIGHT * npct, 1)
    return {
        "confidence_pct": conf,
        "balance_match_pct": bpct,
        "name_similarity_pct": npct,
        "existing_link": dict(existing) if existing else None,
        "id_verdict": id_verdict,
        "id_evidence": id_evidence,
    }


def detect_rename_candidates(now: str | None = None) -> int:
    now = now or _now_iso()
    now_dt = datetime.fromisoformat(now.replace("Z", "+00:00"))
    gone_cutoff = now_dt - timedelta(days=RENAME_GONE_DAYS)
    window = timedelta(hours=RENAME_WINDOW_HOURS)

    with get_conn() as conn:
        linked = {
            r["old_username"]
            for r in conn.execute("SELECT old_username FROM player_identity_links").fetchall()
        }
        bounds = conn.execute(
            "SELECT username, MIN(fetched_at) AS first_seen, MAX(fetched_at) AS last_seen "
            "FROM player_snapshots GROUP BY username"
        ).fetchall()

        def _row_at(username, ts):
            return conn.execute(
                "SELECT elix_balance, portfolio_elix FROM player_snapshots "
                "WHERE username = ? AND fetched_at = ?",
                (username, ts),
            ).fetchone()

        def _dt(ts):
            return datetime.fromisoformat(ts.replace("Z", "+00:00"))

        gone, fresh = [], []
        for b in bounds:
            if b["username"] in linked:
                continue
            if _dt(b["last_seen"]) < gone_cutoff:
                gone.append(b)
            else:
                fresh.append(b)

        inserted = 0
        for g in gone:
            g_last_dt = _dt(g["last_seen"])
            g_row = _row_at(g["username"], g["last_seen"])
            best = None  # (conf, bpct, npct, f_username)
            for f in fresh:
                if f["username"] == g["username"]:
                    continue
                if abs(_dt(f["first_seen"]) - g_last_dt) > window:
                    continue
                f_row = _row_at(f["username"], f["first_seen"])
                bpct = _balance_match_pct(g_row, f_row)
                npct = _name_similarity_pct(g["username"], f["username"])
                conf = (1 - RENAME_NAME_WEIGHT) * bpct + RENAME_NAME_WEIGHT * npct
                if best is None or conf > best[0]:
                    best = (conf, bpct, npct, f["username"])
            if best and best[0] >= RENAME_CONFIDENCE_FLOOR:
                if record_rename_candidate(
                    g["username"], best[3], round(best[0], 1),
                    round(best[1], 1), round(best[2], 1), detected_at=now,
                ):
                    inserted += 1
        return inserted


def store_chart_point(t: str, p: float):
    """Persist one {t, p} point into chart_points -- same shape/table as
    store_overview's live 30s poll, so INSERT OR IGNORE on t (its PK)
    dedupes naturally. Called by token_owner.backfill_elix_price_history()."""
    with get_conn() as conn:
        conn.execute("INSERT OR IGNORE INTO chart_points (t, p) VALUES (?, ?)", (t, p))


def earliest_chart_point_t() -> str | None:
    """Earliest timestamp in chart_points -- bounds the ELIX all-time-chart
    backfill (token_owner.backfill_elix_price_history) to only fill history
    older than our own live polling, so it never mixes the backfill's
    coarser hourly resolution into the live-polled range."""
    with get_conn() as conn:
        row = conn.execute("SELECT MIN(t) AS m FROM chart_points").fetchone()
    return row["m"] if row else None


def store_token_price_history_point(ticker: str, point: dict):
    """Persist one point from a GET /obsidian/tokens/token/{ticker}/chart
    response (only price/t, no liquidity_elix/circulating/status) into the
    token_prices table. That table is no longer fed by a recurring poll
    (see poller.py -- the old partner-API price sweep was dropped as
    redundant with sweep_token_details()/token_detail, which already
    covers every known ticker's price history at the same cadence via the
    free API); this backfill is now token_prices' only writer, kept as a
    disaster-recovery tool (see docs/incident-report-2026-08-16-db-corruption.md)
    rather than something read on the regular request/poll path. Called by
    token_owner.backfill_token_price_history()."""
    with get_conn() as conn:
        conn.execute(
            """
            INSERT OR IGNORE INTO token_prices (ticker, fetched_at, price)
            VALUES (?, ?, ?)
            """,
            (ticker, point.get("t"), point.get("price")),
        )


def latest_token_prices() -> list[dict]:
    """Most recent price/liquidity/circulating/status row per ticker, from
    the free-API token_detail sweep (sweep_token_details() already covers
    every known ticker every TOKEN_SWEEP_SECONDS) -- liquidity_elix/
    circulating derived the same way market_heatmap()/the token detail
    page already do (pool_elix as liquidity, supply-minus-burned as
    circulating). Used to be sourced from a dedicated partner-API price
    sweep (poll_token_prices, since removed); that sweep was hitting every
    known ticker a second time for data this table already had."""
    with get_conn() as conn:
        rows = conn.execute(
            """
            SELECT td.ticker, td.fetched_at, td.price, td.pool_elix AS liquidity_elix,
                   (td.supply - td.burned) AS circulating, td.status
            FROM token_detail td
            JOIN (
                SELECT ticker, MAX(fetched_at) AS m FROM token_detail GROUP BY ticker
            ) latest ON td.ticker = latest.ticker AND td.fetched_at = latest.m
            ORDER BY liquidity_elix DESC
            """
        ).fetchall()
    return [dict(r) for r in rows]


def store_player(username: str, fetched_at: str, payload: dict, dedup_snapshot: bool = False):
    """Persist one /explorer/api/player/:username payload: a balance/portfolio
    snapshot, a holdings breakdown, and that player's own trade history
    (shares the same deduped dex_feed table as everything else).

    dedup_snapshot=True skips the player_snapshots insert when the incoming
    (elix_balance, portfolio_elix) is identical to that player's last stored
    row -- used by poller.sweep_player_details() for the full known-player
    universe, where storing an identical row every cycle forever would be
    wasteful. Defaults to False so poll_watchlist()'s existing WATCHED_PLAYERS
    behavior (every poll gets its own row, no gaps to reason about) stays
    unchanged."""
    with get_conn() as conn:
        c = conn.cursor()
        player = payload.get("player", {}) or {}
        elix_balance = player.get("elixBalance")
        portfolio_elix = payload.get("portfolioElix")
        record_primary_name(c, username, _txt(player.get("primaryName")), fetched_at, "primaryName" in player)

        skip_snapshot = False
        if dedup_snapshot:
            last = c.execute(
                "SELECT elix_balance, portfolio_elix FROM player_snapshots "
                "WHERE username = ? ORDER BY fetched_at DESC LIMIT 1",
                (username,),
            ).fetchone()
            if last is not None and (last["elix_balance"], last["portfolio_elix"]) == (elix_balance, portfolio_elix):
                skip_snapshot = True

        if not skip_snapshot:
            c.execute(
                """
                INSERT OR IGNORE INTO player_snapshots (username, fetched_at, elix_balance, portfolio_elix)
                VALUES (?, ?, ?, ?)
                """,
                (username, fetched_at, elix_balance, portfolio_elix),
            )
        holdings = payload.get("holdings", []) or []
        incoming = sorted(
            (h.get("ticker"), h.get("balance"), h.get("price"), h.get("valueElix"))
            for h in holdings
        )
        last_fetched_at = c.execute(
            "SELECT MAX(fetched_at) AS m FROM player_holdings WHERE username = ?", (username,)
        ).fetchone()["m"]
        previous_rows = c.execute(
            "SELECT ticker, name, balance, price, value_elix FROM player_holdings "
            "WHERE username = ? AND fetched_at = ?",
            (username, last_fetched_at),
        ).fetchall() if last_fetched_at else []
        previous = sorted(
            (r["ticker"], r["balance"], r["price"], r["value_elix"]) for r in previous_rows
        )

        # Holdings are unchanged between polls far more often than not -- skip
        # re-inserting an identical snapshot so this table doesn't grow by
        # (poll count * ticker count) when nothing actually moved.
        if incoming != previous:
            for h in holdings:
                c.execute(
                    """
                    INSERT OR IGNORE INTO player_holdings
                    (username, fetched_at, ticker, name, balance, price, value_elix)
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        username, fetched_at, h.get("ticker"), h.get("name"),
                        h.get("balance"), h.get("price"), h.get("valueElix"),
                    ),
                )
            # A ticker the player used to hold and no longer does gets an
            # explicit balance=0 marker row at this same fetched_at. Without
            # one, a ticker's absence from later rows is ambiguous between
            # "they sold out" and "nothing changed, so the whole snapshot was
            # deduped away" -- which made "who currently holds X?" unanswerable
            # from player_holdings alone (see latest_ticker_holders()). Only
            # the held -> not-held *transition* is marked: previous rows
            # already at balance 0 are skipped, so a ticker dropped in an
            # earlier poll never gets a duplicate marker on every poll after.
            incoming_tickers = {h.get("ticker") for h in holdings}
            for r in previous_rows:
                if r["ticker"] in incoming_tickers or not (r["balance"] or 0) > 0:
                    continue
                c.execute(
                    """
                    INSERT OR IGNORE INTO player_holdings
                    (username, fetched_at, ticker, name, balance, price, value_elix)
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                    """,
                    (username, fetched_at, r["ticker"], r["name"], 0.0, r["price"], 0.0),
                )
        _store_dex_trades(conn, payload.get("trades", []))


def latest_player_snapshots() -> list[dict]:
    with get_conn() as conn:
        rows = conn.execute(
            """
            SELECT ps.* FROM player_snapshots ps
            JOIN (
                SELECT username, MAX(fetched_at) AS m FROM player_snapshots GROUP BY username
            ) latest ON ps.username = latest.username AND ps.fetched_at = latest.m
            ORDER BY ps.portfolio_elix DESC
            """
        ).fetchall()
    return [dict(r) for r in rows]


def player_history(username: str) -> list[dict]:
    """Full resolution for the last 7 days (matches every PriceGlowChart
    timeframe tab up to 7D on the player detail page), downsampled beyond
    that -- watched players in particular can accumulate a row every single
    poll (WATCHED_PLAYERS' poll_watchlist() path has no dedup, see
    docs/engineering-notes.md), so this table's growth is unbounded and can be the
    steepest of any history table here.

    History spans an approved rename alias set so a renamed player's chart
    is continuous."""
    where, params = alias_where(alias_set(username), "username", "fetched_at")
    with get_conn() as conn:
        return _history_with_downsampled_tail(
            conn, "player_snapshots", "fetched_at",
            "fetched_at, elix_balance, portfolio_elix",
            f"WHERE {where}", tuple(params),
        )


def latest_player_holdings(username: str) -> list[dict]:
    where, params = alias_where(alias_set(username), "username", "fetched_at")
    with get_conn() as conn:
        latest = conn.execute(
            f"SELECT MAX(fetched_at) AS m FROM player_holdings WHERE {where}",
            tuple(params),
        ).fetchone()["m"]
        if not latest:
            return []
        # balance > 0 filters out the explicit "sold out of this ticker"
        # marker rows store_player() writes (see its comment) -- those exist so
        # latest_ticker_holders() can tell a sale from a deduped-away poll,
        # and are not something this player actually holds.
        rows = conn.execute(
            f"SELECT * FROM player_holdings WHERE {where} "
            "AND fetched_at = ? AND balance > 0 ORDER BY value_elix DESC",
            (*params, latest),
        ).fetchall()
    return [dict(r) for r in rows]


def latest_ticker_holders(ticker: str) -> list[dict]:
    """Every player currently holding `ticker`, from each player's own
    latest overall player_holdings snapshot -- not just their latest row for
    this ticker, since a player who sold out would otherwise still surface
    via their last non-zero row.

    player_holdings alone is a sufficient source of truth here because
    store_player() writes an explicit balance=0 marker row whenever a ticker
    disappears from a player's payload; `balance > 0` below is what excludes
    those. Deliberately NOT sourced from player_snapshots: the two tables are
    written under independent dedup conditions, so a player_snapshots
    fetched_at frequently has no matching player_holdings row at all, which
    silently dropped real, unchanged holders. See
    the internal design notes."""
    with get_conn() as conn:
        rows = conn.execute(
            """
            WITH candidates AS (
                SELECT DISTINCT username FROM player_holdings WHERE ticker = ?
            ),
            latest_fetch AS (
                SELECT ph.username, MAX(ph.fetched_at) AS max_fetched_at
                FROM player_holdings ph
                JOIN candidates c ON ph.username = c.username
                GROUP BY ph.username
            )
            SELECT ph.username, ph.balance, ph.price, ph.value_elix
            FROM player_holdings ph
            JOIN latest_fetch lf
                ON ph.username = lf.username AND ph.fetched_at = lf.max_fetched_at
            WHERE ph.ticker = ? AND ph.balance > 0
            ORDER BY ph.balance DESC
            LIMIT 200
            """,  # noqa: S608 - placeholders are bound params, not interpolated values
            (ticker, ticker),
        ).fetchall()
    return [dict(r) for r in rows]


def top_elix_holders(limit: int = 10) -> dict[str, list[dict]]:
    """Richest players by each player's latest player_snapshots row, ranked
    two ways (#524): `elix` = raw ELIX balance (not counting ELIX sitting in
    coins), `portfolio` = portfolio_elix (raw ELIX + current coin value, the
    upstream `portfolioElix`). Every known player is swept (PR #103), so
    this covers the whole known universe, not just the watchlist.

    No freshness cutoff: store_player() dedups unchanged snapshots, so an
    idle whale's latest row can legitimately be old. Old usernames with an
    approved rename link are dropped -- their canonical name has its own,
    current row."""
    with get_conn() as conn:
        rows = [dict(r) for r in conn.execute(
            """
            WITH latest AS (
                SELECT username, MAX(fetched_at) AS fetched_at
                FROM player_snapshots GROUP BY username
            )
            SELECT ps.username, ps.elix_balance, ps.portfolio_elix, ps.fetched_at
            FROM player_snapshots ps
            JOIN latest l ON ps.username = l.username AND ps.fetched_at = l.fetched_at
            WHERE NOT EXISTS (
                SELECT 1 FROM player_identity_links l
                WHERE l.status = 'approved' AND l.old_username = ps.username
                  AND (l.valid_until IS NULL OR ps.fetched_at < l.valid_until)
            )
            """
        ).fetchall()]
    return {
        key: sorted((r for r in rows if r[col] is not None), key=lambda r, c=col: r[c], reverse=True)[:limit]
        for key, col in (("elix", "elix_balance"), ("portfolio", "portfolio_elix"))
    }


def store_token_detail(ticker: str, fetched_at: str, payload: dict):
    """Persist one /explorer/api/token/:ticker payload: metadata snapshot plus
    that token's own dedicated trade feed (much deeper than the mixed global
    50-trade feed) into the shared dex_feed table."""
    with get_conn() as conn:
        tok = payload.get("token", {}) or {}
        conn.execute(
            """
            INSERT OR IGNORE INTO token_detail
            (ticker, fetched_at, price, pool_elix, supply, burned, cloak, status,
             created_at, lock, locked_until, withdrawable_elix, secured_elix)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                ticker, fetched_at, tok.get("price"), tok.get("poolElix"),
                tok.get("supply"), tok.get("burned"), int(bool(tok.get("cloak"))),
                tok.get("status"), tok.get("createdAt"), tok.get("lock"),
                tok.get("lockedUntil"), tok.get("withdrawableElix"), tok.get("securedElix"),
            ),
        )
        _store_dex_trades(conn, payload.get("trades", []))


def store_token_universe_snapshot(ticker: str, payload: dict, fetched_at: str) -> None:
    """Persist one row from the /obsidian/tokens/tokens directory response
    (see token_owner.sweep_token_universe). Scalar tokenomics/liquidity
    fields become columns; the nested/variable `health`, `flags`,
    `features`, `badges` shapes are stored as JSON text -- health.tier and
    health.score are also pulled out as their own columns since those are
    the two fields most likely to be filtered/sorted on directly.
    INSERT OR IGNORE on (ticker, fetched_at), same rolling-window dedup as
    token_detail."""
    health = payload.get("health") or {}

    def _json_or_none(value):
        return json.dumps(value) if value not in (None, {}, []) else None

    with get_conn() as conn:
        conn.execute(
            """
            INSERT OR IGNORE INTO token_universe
            (ticker, fetched_at, holder_count, effective_holders, active_traders_24h,
             momentum, market_cap_elix, real_mcap_elix, volume_elix_today, trades_total,
             change_24h, health_tier, health_score, health_json, flags_json,
             features_json, badges_json)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                ticker, fetched_at,
                payload.get("holderCount"), payload.get("effectiveHolders"),
                payload.get("activeTraders24h"), payload.get("momentum"),
                payload.get("marketCapElix"), payload.get("realMcapElix"),
                payload.get("volumeElixToday"), payload.get("tradesTotal"),
                payload.get("change24h"),
                health.get("tier"), health.get("score"),
                _json_or_none(payload.get("health")),
                _json_or_none(payload.get("flags")),
                _json_or_none(payload.get("features")),
                _json_or_none(payload.get("badges")),
            ),
        )


def store_token_owner_snapshot(ticker: str, payload: dict, fetched_at: str):
    """Persist one authenticated token-owner snapshot."""
    with get_conn() as conn:
        token = payload.get("token", {}) or {}
        ownership = token.get("ownership", {}) or {}
        conn.execute(
            """
            INSERT OR IGNORE INTO token_owner_snapshot
            (ticker, fetched_at, deployed_by, cloak, creator_pct, creator_allocation_bps,
             creator_burned, buyback_count, last_buyback_at, swap_tax_bps, burn_bps,
             vest_total, vest_claimed, vest_start, vest_days, vested_now, claimable)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                ticker, fetched_at, token.get("deployedBy"), int(bool(token.get("cloak"))),
                ownership.get("creatorPct"), token.get("creatorAllocationBps"),
                token.get("creatorBurned"), token.get("buybackCount"), token.get("lastBuybackAt"),
                token.get("swapTaxBps"), token.get("burnBps"), token.get("vestTotal"),
                token.get("vestClaimed"), token.get("vestStart"), token.get("vestDays"),
                token.get("vestedNow"), token.get("claimable"),
            ),
        )


def creator_by_ticker(tickers: list[str]) -> dict[str, str]:
    """Latest known creator (token_owner_snapshot.deployed_by) for each of
    the given tickers -- used to fill the owner's name into anonymous
    buyback-mechanic feed rows that span many tickers (see
    attribute_anonymous_buybacks)."""
    tickers = list({t for t in tickers if t})
    if not tickers:
        return {}
    placeholders = ",".join("?" for _ in tickers)
    with get_conn() as conn:
        rows = conn.execute(
            f"""
            SELECT ticker, deployed_by FROM token_owner_snapshot
            WHERE ticker IN ({placeholders}) AND deployed_by IS NOT NULL
            GROUP BY ticker HAVING fetched_at = MAX(fetched_at)
            """,  # noqa: S608 - placeholders are just "?" repeated, values are bound params
            tickers,
        ).fetchall()
    return {r["ticker"]: r["deployed_by"] for r in rows}


def _is_anonymous_trader(trader) -> bool:
    return isinstance(trader, str) and trader.lower() == "anonymous"


def attribute_anonymous_buybacks(rows: list[dict]) -> list[dict]:
    """Fill the token creator's name into feed rows that are real
    buyback-mechanic trades (buyback=1) but arrived under the trader-NULL
    'anonymous' sentinel (see store_dex_trades) -- the same inference the
    owner activity panel already does for one known ticker (app.py's
    _build_owner_activity), generalized here for feeds mixing many tickers
    so buybacks don't show as "anonymous" in the dashboard/global feed.
    Every observed buyback row has this sentinel trader with the upstream
    `anonymous` flag left at 0 -- that flag means something else (a
    genuinely hidden third-party trader) and isn't buyback-specific, so
    it's not part of this check."""
    buyback_rows = [r for r in rows if r.get("buyback") and _is_anonymous_trader(r.get("trader"))]
    creators = creator_by_ticker([r["ticker"] for r in buyback_rows])
    for r in buyback_rows:
        owner = creators.get(r["ticker"])
        if owner:
            r["trader"] = owner
            r["anonymous"] = 0
    return rows


def previous_token_owner_snapshot(ticker: str, before: str) -> dict | None:
    with get_conn() as conn:
        row = conn.execute(
            "SELECT * FROM token_owner_snapshot WHERE ticker = ? AND fetched_at < ? "
            "ORDER BY fetched_at DESC LIMIT 1",
            (ticker, before),
        ).fetchone()
    return dict(row) if row else None


def token_owner_snapshot_history(ticker: str) -> list[dict]:
    """Every stored snapshot for a ticker, ascending by fetched_at -- one
    bulk query, for _owner_cost_basis's full vest-claim replay. Not a loop
    of previous_token_owner_snapshot() calls (that was an O(n) N+1 pattern
    for a frequently-viewed ticker -- found in review of #373)."""
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT * FROM token_owner_snapshot WHERE ticker = ? ORDER BY fetched_at",
            (ticker,),
        ).fetchall()
    return [dict(r) for r in rows]


def token_creation_event(ticker: str) -> dict | None:
    """The single token_creation_events row for a ticker (natural PK is the
    ticker), or None if we've never recorded its creation."""
    with get_conn() as conn:
        row = conn.execute(
            "SELECT created_at, detected_at FROM token_creation_events WHERE ticker = ?",
            (ticker,),
        ).fetchone()
    return dict(row) if row else None


def token_vest_claim_events(ticker: str) -> list[dict]:
    """Discrete vest-claim events for a ticker, derived by scanning
    token_owner_snapshot rows ascending and emitting one event each time
    vest_claimed increases from the previous snapshot. Resolution is the
    owner-snapshot sweep cadence (hourly), so this is sparse until that
    sweep has run for a while -- expected."""
    events = []
    prev = None
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT fetched_at, vest_claimed FROM token_owner_snapshot WHERE ticker = ? ORDER BY fetched_at",
            (ticker,),
        ).fetchall()
    for row in rows:
        claimed = row["vest_claimed"]
        if claimed is None:
            continue
        if prev is not None and claimed > prev:
            events.append({"at": row["fetched_at"], "delta": claimed - prev})
        prev = claimed if prev is None else max(prev, claimed)
    return events


def record_token_creation_if_new(ticker: str, created_at: str | None, detected_at: str):
    """Insert one token_creation_events row the first time a ticker is
    seen -- INSERT OR IGNORE on the natural key (ticker) makes this safe
    to call on every sweep, forever. `created_at` is upstream's own
    token-creation timestamp (may be None if upstream hasn't reported one
    for this ticker); `detected_at` is when *this* sweep first stored it.
    Called from poller.sweep_token_details() on every ticker it sweeps, so
    the first sweep after this feature ships backfills every
    already-known ticker, and every later sweep silently no-ops for
    tickers already recorded -- see
    the internal design notes (#49)."""
    with get_conn() as conn:
        conn.execute(
            "INSERT OR IGNORE INTO token_creation_events (ticker, created_at, detected_at) VALUES (?, ?, ?)",
            (ticker, created_at, detected_at),
        )


def store_stock_price(stock_id: str, fetched_at: str, payload: dict):
    """Persist one ticker's entry from a GET /prices response's `stocks`
    dict -- payload is that dict's per-ticker value; stock_id is the
    dict's key itself (upstream's own UUID for the stock, not a field
    inside the value)."""
    with get_conn() as conn:
        conn.execute(
            """
            INSERT OR IGNORE INTO stock_prices
            (symbol, fetched_at, stock_id, name, sector, price, previous_close,
             day_open, day_high, day_low, change, change_percent, volume, trades,
             bid, ask, spread, outstanding_shares, market_cap, ownership_cap,
             liquidity_percent, liquidity_healthy, liquidity_warning, liquidity_critical,
             token_reserve_percent, token_reserve_healthy, token_reserve_warning,
             token_reserve_critical, dividend_yield)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                payload.get("symbol"), fetched_at, stock_id, payload.get("name"), payload.get("sector"),
                payload.get("price"), payload.get("previousClose"), payload.get("dayOpen"),
                payload.get("dayHigh"), payload.get("dayLow"), payload.get("change"),
                payload.get("changePercent"), payload.get("volume"), payload.get("trades"),
                payload.get("bid"), payload.get("ask"), payload.get("spread"),
                payload.get("outstandingShares"), payload.get("marketCap"), payload.get("ownershipCap"),
                payload.get("liquidityPercent"), int(bool(payload.get("liquidityHealthy"))),
                int(bool(payload.get("liquidityWarning"))), int(bool(payload.get("liquidityCritical"))),
                payload.get("tokenReservePercent"), int(bool(payload.get("tokenReserveHealthy"))),
                int(bool(payload.get("tokenReserveWarning"))), int(bool(payload.get("tokenReserveCritical"))),
                payload.get("dividendYield"),
            ),
        )


def store_gem_price(gem_type: str, fetched_at: str, payload: dict):
    """Persist one gem type's entry from a GET /gems/prices response's
    `prices` dict -- payload is that dict's per-gem-type value; gem_type
    is the dict's key itself ("Diamond"/"Emerald"/"Sapphire", used
    exactly as upstream returns it, never uppercased)."""
    with get_conn() as conn:
        conn.execute(
            """
            INSERT OR IGNORE INTO gem_prices
            (gem_type, fetched_at, current_price, base_price, fair_value, price_ratio,
             premium_percent, change, condition, description, sell_bonus_percent,
             effective_sell_price, reserve_cash, reserve_gems, volume_today, trades_today,
             processing_time)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                gem_type, fetched_at, payload.get("currentPrice"), payload.get("basePrice"),
                payload.get("fairValue"), payload.get("priceRatio"), payload.get("premiumPercent"),
                payload.get("change"), payload.get("condition"), payload.get("description"),
                payload.get("sellBonusPercent"), payload.get("effectiveSellPrice"),
                payload.get("reserveCash"), payload.get("reserveGems"), payload.get("volumeToday"),
                payload.get("tradesToday"), payload.get("processingTime"),
            ),
        )


def _num(value) -> float | None:
    """Coerce an upstream number (int, float or numeric string) to float; anything
    else (None, bool, junk text, NaN/inf) -> None so a malformed field stores NULL
    instead of losing the whole row."""
    if isinstance(value, bool) or value is None:
        return None
    try:
        out = float(value)
    except (TypeError, ValueError):
        return None
    return out if math.isfinite(out) else None


def _int(value) -> int | None:
    out = _num(value)
    return None if out is None else int(out)


def _txt(value) -> str | None:
    return value if isinstance(value, str) else None


def _blk(value) -> dict:
    """An upstream block, or {} if it is missing or not an object."""
    return value if isinstance(value, dict) else {}


def _json(value) -> str | None:
    return None if value is None else json.dumps(value, separators=(",", ":"), sort_keys=True)


def _insert_flat(conn, table: str, fixed: dict, src, cols) -> None:
    """INSERT OR IGNORE one row: `fixed` columns as given, then each (column,
    dotted.path, coerce) in `cols` read from `src` (a missing block reads None)."""
    names, vals = list(fixed), list(fixed.values())
    for col, path, coerce in cols:
        v = src
        for key in path.split("."):
            v = _blk(v).get(key)
        names.append(col)
        vals.append(coerce(v))
    conn.execute(
        f"INSERT OR IGNORE INTO {table} ({', '.join(names)}) VALUES ({', '.join('?' * len(names))})",  # noqa: S608 - fixed names
        vals,
    )


_COMPANY_COLS = (
    ("name", "name", _txt), ("slug", "slug", _txt), ("color", "color", _txt),
    ("founded_at", "foundedAt", _txt), ("members", "members", _int), ("value", "value", _num),
    ("price_per_share", "pricePerShare", _num), ("join_price", "joinPrice", _num),
    ("total_shares", "totalShares", _num), ("shares_authorized", "sharesAuthorized", _num),
    ("unsold_shares", "unsoldShares", _num), ("return_30d", "return30d", _num),
    ("return_all", "returnAll", _num), ("paid_30d", "paid30d", _num), ("ticker", "ticker", _txt),
    ("maker_pct", "makerPct", _num), ("desk_pct", "deskPct", _num),
    ("market_price", "marketPrice", _num), ("seal_json", "seal", _json),
)


def store_company_snapshots(fetched_at: str, companies: list, ipos: list) -> None:
    """One daily fetch of GET /companies/list (all pages) and GET /companies/ipos,
    one transaction. A company row without an id is skipped."""
    with get_conn() as conn:
        for c in companies:
            if isinstance(c, dict) and _txt(c.get("id")):
                _insert_flat(conn, "company_snapshots", {"company_id": c["id"], "fetched_at": fetched_at},
                             c, _COMPANY_COLS)
        for i, ipo in enumerate(ipos):
            ipo_id = ipo.get("id") if isinstance(ipo, dict) else None
            key = str(ipo_id) if isinstance(ipo_id, (str, int)) and not isinstance(ipo_id, bool) else str(i)
            conn.execute("INSERT OR IGNORE INTO company_ipo_snapshots VALUES (?, ?, ?)",
                         (fetched_at, key, _json(ipo)))


def store_stock_flow(symbol: str, period: str, fetched_at: str, payload: dict) -> None:
    """One GET /terminal/flow/{symbol} response: a row per byCategory entry plus one
    stock_flow_totals row, one transaction."""
    p = _blk(payload)
    key = {"symbol": symbol, "period": period, "fetched_at": fetched_at}
    with get_conn() as conn:
        for category, block in _blk(p.get("byCategory")).items():
            _insert_flat(conn, "stock_flow_snapshots", {**key, "category": category}, block,
                         (("buy", "buy", _num), ("sell", "sell", _num), ("net", "net", _num)))
        _insert_flat(conn, "stock_flow_totals", key, p,
                     (("total_buy", "totalBuy", _num), ("total_sell", "totalSell", _num),
                      ("net_flow", "netFlow", _num), ("sentiment", "sentiment", _txt)))


def stock_flow_period_seen(period: str) -> bool:
    with get_conn() as conn:
        return conn.execute("SELECT 1 FROM stock_flow_totals WHERE period = ? LIMIT 1", (period,)).fetchone() is not None


_DIVIDEND_POOL_COLS = (
    ("balance", "balance", _num), ("total_deposited", "totalDeposited", _num),
    ("total_distributed", "totalDistributed", _num), ("last_deposit_at", "lastDepositAt", _txt),
    ("last_distribution_at", "lastDistributionAt", _txt), ("total_shares", "totalShares", _num),
    ("holder_count", "holderCount", _int), ("current_dps", "currentDPS", _num),
    ("projected_annual_yield", "projectedAnnualYield", _num), ("trailing_yield", "trailingYield", _num),
)
_DIVIDEND_DIST_COLS = (
    ("dps", "dps", _num), ("total_paid", "totalPaid", _num), ("holders_paid", "holdersPaid", _int),
    ("yield_rate", "yieldRate", _num), ("price_at_distribution", "priceAtDistribution", _num),
)


def store_dividends(fetched_at: str, payload: dict) -> None:
    """One GET /terminal/dividends response, one transaction. Distributions INSERT OR
    IGNORE on (date, symbol), so the first observation of each is kept."""
    p = _blk(payload)
    with get_conn() as conn:
        for symbol, pool in _blk(p.get("pools")).items():
            _insert_flat(conn, "dividend_pool_snapshots", {"symbol": symbol, "fetched_at": fetched_at},
                         pool, _DIVIDEND_POOL_COLS)
        for d in p.get("recentDistributions") or []:
            if isinstance(d, dict) and _txt(d.get("date")) and _txt(d.get("symbol")):
                _insert_flat(conn, "dividend_distributions",
                             {"date": d["date"], "symbol": d["symbol"], "fetched_at": fetched_at}, d,
                             _DIVIDEND_DIST_COLS)
        _insert_flat(conn, "dividend_totals_snapshots", {"fetched_at": fetched_at}, p,
                     (("upstream_timestamp", "timestamp", _txt), ("total_balance", "totals.totalBalance", _num),
                      ("total_deposited", "totals.totalDeposited", _num),
                      ("total_distributed", "totals.totalDistributed", _num),
                      ("deposits_by_source_json", "depositsBySource", _json)))


def store_card_floors(fetched_at: str, payload: dict) -> None:
    """utilityFloors and cardFloors from one GET /cards/market-stats response."""
    p = _blk(payload)
    floor = (("floor_price", "floorPrice", _num), ("available", "available", _int))
    with get_conn() as conn:
        for key, block in _blk(p.get("utilityFloors")).items():
            _insert_flat(conn, "card_utility_floors", {"utility_key": key, "fetched_at": fetched_at}, block, floor)
        for c in p.get("cardFloors") or []:
            if isinstance(c, dict) and _txt(c.get("definitionId")):
                _insert_flat(conn, "card_floors", {"definition_id": c["definitionId"], "fetched_at": fetched_at}, c,
                             (("name", "name", _txt), ("rarity", "rarity", _txt),
                              ("utility_key", "utilityKey", _txt), *floor))


def store_richest_fortune(fetched_at: str, fortune: dict) -> None:
    """GET /front/snapshot `fortune`: INSERT OR IGNORE each {t, v} under fortune.name."""
    f = _blk(fortune)
    name = _txt(f.get("name"))
    if not name:
        return
    with get_conn() as conn:
        conn.executemany(
            "INSERT OR IGNORE INTO richest_fortune (name, date, value, fetched_at) VALUES (?, ?, ?, ?)",
            [(name, pt["t"], _num(pt.get("v")), fetched_at)
             for pt in f.get("series") or [] if isinstance(pt, dict) and _txt(pt.get("t"))],
        )


def store_gem_commodities_snapshot(gem_type: str, fetched_at: str, payload: dict):
    """Persist one gem type's entry from a GET /terminal/commodities
    response's `gems` dict -- payload is that dict's per-gem-type value.
    Public, unauthenticated endpoint (terminal_poller.py). Stores upstream's
    already-computed summary fields raw rather than re-deriving them --
    see the internal design notes.
    idea #22. sparkline is no longer stored (2026-11-27): 168 floats per gem
    per 5 min, ~1.4 MB/day, duplicating gem_price_history; no reader. The
    column stays (always NULL) so SELECT * keeps its shape."""
    pool = _blk(payload.get("pool"))
    volume_24h = _blk(payload.get("volume24h"))
    period_volume = _blk(payload.get("periodVolume"))
    with get_conn() as conn:
        conn.execute(
            """
            INSERT OR IGNORE INTO gem_commodities_snapshots
            (gem_type, fetched_at, change_24h, change_7d, change_30d, market_condition,
             pool_health, pool_gems, pool_cash, volume_24h_marketplace, volume_24h_pawn,
             volume_24h_pool, volume_today, trades_today, period_volume_current_30d,
             period_volume_previous_30d, period_volume_avg_3mo, period_volume_change,
             period_volume_vs_avg, sparkline, price, fair_value, price_ratio)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, NULL, ?, ?, ?)
            """,
            (
                gem_type, fetched_at, payload.get("change24h"), payload.get("change7d"),
                payload.get("change30d"), payload.get("marketCondition"), payload.get("poolHealth"),
                pool.get("gems"), pool.get("cash"), volume_24h.get("marketplace"),
                volume_24h.get("pawn"), volume_24h.get("pool"), payload.get("volumeToday"),
                payload.get("tradesToday"), period_volume.get("current30d"),
                period_volume.get("previous30d"), period_volume.get("avg3mo"),
                period_volume.get("change"), period_volume.get("vsAvg"),
                _num(payload.get("price")), _num(payload.get("fairValue")), _num(payload.get("priceRatio")),
            ),
        )


def store_gem_supply_snapshot(fetched_at: str, supply: dict, snapshot_time: str | None) -> None:
    """One row per /terminal/commodities sweep: the global gem supply block
    (endpoint map P1-2). Missing keys store NULL."""
    with get_conn() as conn:
        conn.execute(
            """
            INSERT OR IGNORE INTO gem_supply_snapshots
            (fetched_at, snapshot_time, total_raw, total_revealed, currently_processing,
             mined_24h, processed_24h)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                fetched_at, _txt(snapshot_time), _num(supply.get("totalRaw")), _num(supply.get("totalRevealed")),
                _num(supply.get("currentlyProcessing")), _num(supply.get("mined24h")), _num(supply.get("processed24h")),
            ),
        )


def store_pawn_rate_snapshot(fetched_at: str, payload: dict) -> None:
    """One GET /gems/pawn-rate response (authed, owner's account). Junk or
    missing values store NULL."""
    p = _blk(payload)
    with get_conn() as conn:
        conn.execute(
            """
            INSERT OR IGNORE INTO pawn_rate_snapshots
            (fetched_at, pawn_rate, pawn_rate_percent, max_rate, market_condition, pool_balance,
             target_balance, pool_health, max_withdraw_ratio, total_deposited, total_withdrawn)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                fetched_at, _num(p.get("pawnRate")), _num(p.get("pawnRatePercent")), _num(p.get("maxRate")),
                _txt(p.get("marketCondition")), _num(p.get("poolBalance")), _num(p.get("targetBalance")),
                _num(p.get("poolHealth")), _num(p.get("maxWithdrawRatio")), _num(p.get("totalDeposited")),
                _num(p.get("totalWithdrawn")),
            ),
        )


def store_commission_pool_snapshot(fetched_at: str, payload: dict) -> None:
    """One GET /commissions/pool-info response (authed). The four count/total
    fields arrive as strings upstream; _num/_int coerce them."""
    p = _blk(payload)
    with get_conn() as conn:
        conn.execute(
            """
            INSERT OR IGNORE INTO commission_pool_snapshots
            (fetched_at, pool_balance, commission_rate, commission_rate_percent, max_rate,
             total_deposited, total_withdrawn, active_count, fulfilled_count, total_paid_out,
             total_broker_fees)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                fetched_at, _num(p.get("poolBalance")), _num(p.get("commissionRate")),
                _num(p.get("commissionRatePercent")), _num(p.get("maxRate")),
                _num(p.get("totalDeposited")), _num(p.get("totalWithdrawn")),
                _int(p.get("active_count")), _int(p.get("fulfilled_count")),
                _num(p.get("total_paid_out")), _num(p.get("total_broker_fees")),
            ),
        )


def store_pawn_sales(rows: list[dict]) -> int:
    """Wholesale-sale rows from GET /ledger?category=gems (owner's ledger).
    Other ledger rows are ignored. INSERT OR IGNORE on the ledger id; returns
    the number of new rows."""
    new = 0
    with get_conn() as conn:
        for r in rows:
            r = _blk(r)
            lid, created = _txt(r.get("id")), _txt(r.get("createdAt"))
            if r.get("referenceType") != "wholesale_sale" or not lid or not created:
                continue
            m = _blk(r.get("metadata"))
            pawn, full = _num(m.get("pawnValue")), _num(m.get("fullValue"))
            n = re.search(r"\((\d+) gems?\)", _txt(m.get("gemType")) or "")
            cur = conn.execute(
                """
                INSERT OR IGNORE INTO pawn_sales
                (ledger_id, created_at, subcategory, gem_count, pawn_value, full_value, cost_basis,
                 realized_pnl, implied_rate, description)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (lid, created, _txt(r.get("subcategory")), int(n.group(1)) if n else None, pawn, full,
                 _num(m.get("costBasis")), _num(m.get("realizedPnL")),
                 pawn / full if pawn is not None and full is not None and full > 0 else None,
                 _txt(r.get("description"))),
            )
            new += cur.rowcount
    return new


def ledger_backfill_state() -> dict:
    with get_conn() as conn:
        row = conn.execute("SELECT cursor, done, pages FROM ledger_backfill_state WHERE id = 1").fetchone()
    return dict(row) if row else {"cursor": None, "done": 0, "pages": 0}


def save_ledger_backfill_state(cursor: str | None, done: bool, pages_delta: int) -> None:
    with get_conn() as conn:
        conn.execute(
            """
            INSERT INTO ledger_backfill_state (id, cursor, done, pages, updated_at) VALUES (1, ?, ?, ?, ?)
            ON CONFLICT(id) DO UPDATE SET cursor = excluded.cursor, done = excluded.done,
                pages = pages + excluded.pages, updated_at = excluded.updated_at
            """,
            (cursor, int(bool(done)), pages_delta, _now_iso()),
        )


def latest_pawn_sale_at() -> str | None:
    with get_conn() as conn:
        return conn.execute("SELECT MAX(created_at) FROM pawn_sales").fetchone()[0]


_PLAYFAB_ID_RE = re.compile(r"^[0-9A-F]{16}$")


# Where an (id, name) sighting may come from. Evidence is only ever an id and a name
# taken from the SAME record: sellerId/sellerName, playFabId/displayName, id/name on a
# search result, authorId/authorName. Never pair an id with another field's name (a
# jewelry seller's id with the piece's designedByName produced a false conclusion).
PLAYER_ID_SOURCES = {
    "gems_listings": "sellerId/sellerName",
    "hall_of_tape": "playFabId/displayName",
    "lounge_search": "id/name",
    "media_feed": "authorId/authorName",
}


def record_player_ids(source: str, pairs, seen_at: str, conn=None) -> int:
    """Upsert (PlayFab id, name[, reputation]) sightings in one transaction.
    Placeholder names and anything that isn't a 16-hex id are skipped. A reputation
    updates player_ids.reputation and the per-day player_reputation row. Returns
    pairs written. Raises ValueError for a source not in PLAYER_ID_SOURCES. `conn`: write on the
    caller's connection (its transaction) instead of opening one."""
    if source not in PLAYER_ID_SOURCES:
        raise ValueError(f"unknown player-id source {source!r}")
    clean = {}
    for pair in pairs:
        pid, name = pair[0], pair[1]
        if not isinstance(pid, str) or not isinstance(name, str) or not _PLAYFAB_ID_RE.fullmatch(pid):
            continue
        name = name.strip()
        if name and name.lower() != "unknown":
            rep = _num(pair[2]) if len(pair) > 2 else None
            clean[(pid, name)] = (pid, name, seen_at, seen_at, source, rep)
    if not clean:
        return 0
    with (nullcontext(conn) if conn is not None else get_conn()) as conn:
        conn.executemany(
            """
            INSERT INTO player_ids (playfab_id, name, first_seen, last_seen, source, reputation)
            VALUES (?, ?, ?, ?, ?, ?)
            ON CONFLICT(playfab_id, name) DO UPDATE SET
                last_seen = MAX(last_seen, excluded.last_seen),
                first_seen = MIN(first_seen, excluded.first_seen),
                reputation = COALESCE(excluded.reputation, player_ids.reputation)
            """,
            list(clean.values()),
        )
        conn.executemany(
            """
            INSERT INTO player_reputation (playfab_id, date, reputation) VALUES (?, ?, ?)
            ON CONFLICT(playfab_id, date) DO UPDATE SET reputation = excluded.reputation
            """,
            [(r[0], seen_at[:10], r[5]) for r in clean.values() if r[5] is not None],
        )
    return len(clean)


# Days until a lounge-search result is looked up again, by outcome.
# deferred = refused during a run of 400s (maybe upstream, not the name): retry soon, never evidence
LOOKUP_RECHECK_DAYS = {"found": 30, "not_found": 7, "crowded": 30, "ambiguous": 7, "unsearchable": 90, "deferred": 1}
LOOKUP_ACTIVE_DAYS = 14        # "active" = a non-anonymous trade this recently
LOOKUP_CROWDED_COUNT = 20      # /messages/search returns at most this many players
APPROVED_RECHECK_DAYS = 7      # names on an approved link are looked up again this often


def store_player_lookup(name: str, players: list[dict] | None, checked_at: str, defer: bool = False) -> str:
    """Record one /messages/search result for `name` and return its status.
    `players` None = upstream refused the name (400): `unsearchable`, or `deferred`
    (retry in a day) when `defer` -- a refusal during a run of 400s may be upstream's
    fault, not the name's. Every returned (id, name)
    pair is kept as a sighting; the lookup counts as `found` only on exactly one
    id whose returned name equals the searched name (casefold). 20 results with no
    exact match is `crowded`, never evidence."""
    status, pid = ("deferred" if defer else "unsearchable"), None
    count = None
    if players is not None:
        count = len(players)
        recorded = [(p.get("id"), p.get("name"), p.get("reputation")) for p in players if isinstance(p, dict)]
        record_player_ids("lounge_search", recorded, checked_at)
        want = name.strip().casefold()
        ids = {i for i, n, _ in recorded
               if isinstance(i, str) and _PLAYFAB_ID_RE.fullmatch(i) and isinstance(n, str)
               and n.strip().casefold() == want}
        if len(ids) == 1:
            status, pid = "found", next(iter(ids))
        elif ids:
            status = "ambiguous"
        else:
            status = "crowded" if count >= LOOKUP_CROWDED_COUNT else "not_found"
    next_check = (datetime.fromisoformat(checked_at) + timedelta(days=LOOKUP_RECHECK_DAYS[status])
                  ).isoformat(timespec="seconds")
    with get_conn() as conn:
        conn.execute(
            """
            INSERT INTO player_lookup_state (name, status, playfab_id, result_count, checked_at, next_check)
            VALUES (?, ?, ?, ?, ?, ?)
            ON CONFLICT(name) DO UPDATE SET status = excluded.status, playfab_id = excluded.playfab_id,
                result_count = excluded.result_count, checked_at = excluded.checked_at,
                next_check = excluded.next_check
            """,
            (name, status, pid, count, checked_at, next_check),
        )
    refresh_link_evidence([name], now=checked_at)      # after the writer's `with` block has exited
    return status


_NEVER_LOOKED_UP = "NOT EXISTS (SELECT 1 FROM player_lookup_state s WHERE s.name = {col})"

# Tier 1/2 candidates (stripped names, tier order) are scanned from player_snapshots (millions of
# rows, never pruned) at most once per UTC day per database; every run then filters the cached list
# by primary-key lookups. ponytail: a name first seen today waits for tomorrow's rebuild.
_lookup_cache: dict = {"key": None, "names": []}


def _lookup_candidates(conn, cutoff: str) -> list[str]:
    names: list[str] = []
    seen: set[str] = set()
    for rows in (
        conn.execute(
            f"""SELECT trader FROM (
                    SELECT trader, MAX(at) AS m FROM (
                        SELECT trader, at FROM dex_feed WHERE at >= ? AND anonymous = 0 AND trader IS NOT NULL
                        UNION ALL
                        SELECT trader, at FROM elix_feed WHERE at >= ? AND trader IS NOT NULL
                            AND trader != 'anonymous' COLLATE NOCASE)
                    GROUP BY trader)
                WHERE EXISTS (SELECT 1 FROM player_snapshots ps WHERE ps.username = trader)
                  AND {_NEVER_LOOKED_UP.format(col="trader")}
                ORDER BY m DESC, trader""", (cutoff, cutoff)),
        conn.execute(
            f"""SELECT username FROM (SELECT username, MAX(fetched_at) AS m FROM player_snapshots GROUP BY username)
                WHERE {_NEVER_LOOKED_UP.format(col="username")}
                ORDER BY m DESC, username"""),
    ):
        for (n,) in rows:
            n = n.strip()
            if len(n) >= 2 and n.casefold() not in seen and not _is_owner_name(n):
                seen.add(n.casefold())
                names.append(n)
    return names


def next_lookup_names(limit: int, now: str) -> list[str]:
    """Names the lounge-search job should look up next (<= `limit`, NOCASE-deduped, never the
    owner's name or one under 2 chars). Names are always stripped, and `player_lookup_state` is
    keyed and checked by that same stripped string. Tiers, lazily, stopping at `limit`: 0 names on a
    pending link with no lookup; 1 never looked up and active in dex/elix in the last LOOKUP_ACTIVE_DAYS;
    2 never looked up, the rest, newest snapshot first (1 and 2 come from a once-a-day cached scan);
    3 due for a re-check, oldest first; 4 both names of every approved link, unchecked for
    APPROVED_RECHECK_DAYS, oldest first."""
    cutoff = (datetime.fromisoformat(now) - timedelta(days=LOOKUP_ACTIVE_DAYS)).isoformat(timespec="seconds")
    out: list[str] = []
    seen: set[str] = set()

    def take(names):
        for n in names:
            if len(out) >= limit:
                return
            n = n.strip()
            if len(n) < 2 or n.casefold() in seen or _is_owner_name(n):
                continue
            seen.add(n.casefold())
            out.append(n)

    with get_conn() as conn:
        def checked_at(n):       # None = never looked up
            row = conn.execute("SELECT checked_at FROM player_lookup_state WHERE name = ?", (n,)).fetchone()
            return row[0] if row else None

        take(n for (n,) in conn.execute(
            """SELECT old_username FROM player_identity_links WHERE status = 'pending'
               UNION SELECT canonical_username FROM player_identity_links WHERE status = 'pending'""").fetchall()
            if checked_at(n.strip()) is None)
        if len(out) < limit:
            key = (DB_PATH, now[:10])
            if _lookup_cache["key"] != key:
                _lookup_cache.update(key=key, names=_lookup_candidates(conn, cutoff))
            cached = _lookup_cache["names"]
            while cached and checked_at(cached[0]) is not None:     # drop the drained front
                cached.pop(0)
            take(n for n in cached if checked_at(n) is None)
        if len(out) < limit:
            take(n for (n,) in conn.execute(
                "SELECT name FROM player_lookup_state WHERE next_check <= ? ORDER BY next_check, name", (now,)))
        if len(out) < limit:
            recheck = (datetime.fromisoformat(now) - timedelta(days=APPROVED_RECHECK_DAYS)).isoformat(timespec="seconds")
            due = []
            for (n,) in conn.execute(
                """SELECT old_username FROM player_identity_links WHERE status = 'approved'
                   UNION SELECT canonical_username FROM player_identity_links WHERE status = 'approved'""").fetchall():
                c = checked_at(n.strip())
                if c is None or c < recheck:
                    due.append((c or "", n.strip()))
            take(n for _, n in sorted(due))
    return out


def player_id_renames() -> list[dict]:
    """Names one PlayFab id has carried, as old -> latest (by first_seen: a dBay listing can keep
    re-stamping an old name's last_seen, but a new name always first appears later). A recased name is
    not a rename. No ids in the result."""
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT playfab_id, name, first_seen, last_seen FROM player_ids ORDER BY playfab_id, first_seen DESC, last_seen DESC, name"
        ).fetchall()
    by_id: dict[str, list] = {}
    for r in rows:
        if not is_placeholder_name(r["name"]):   # a shared name says nothing about which account renamed
            by_id.setdefault(r["playfab_id"], []).append(r)
    out = []
    for names in by_id.values():
        canon = names[0]
        for old in names[1:]:
            if old["name"].lower() != canon["name"].lower():
                out.append({"old_name": old["name"], "canonical_name": canon["name"],
                            "old_last_seen": old["last_seen"], "canonical_first_seen": canon["first_seen"]})
    return out


def player_id_directory() -> list[dict]:
    """Owner-only: one entry per PlayFab id -- its current name (latest first_seen, as
    player_id_renames picks it), every past name, sources, and which names are Obsidian
    (explorer) players. Renamed ids first, then most recently seen. Case-only variants of the
    current name are not past names."""
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT playfab_id, name, first_seen, last_seen, source FROM player_ids "
            "ORDER BY playfab_id, first_seen DESC, last_seen DESC, name"
        ).fetchall()
        names = sorted({r["name"] for r in rows})
        on_obsidian: set[str] = set()
        # ponytail: exact-case match so the player_snapshots index is used; a NOCASE match would scan per name
        for i in range(0, len(names), 500):
            chunk = names[i:i + 500]
            on_obsidian.update(r[0] for r in conn.execute(
                f"SELECT DISTINCT username FROM player_snapshots WHERE username IN ({','.join('?' * len(chunk))})",
                chunk,
            ).fetchall())
    by_id: dict[str, list] = {}
    for r in rows:
        by_id.setdefault(r["playfab_id"], []).append(r)
    out = []
    for pid, rs in by_id.items():
        cur = rs[0]
        past = [{"name": r["name"], "first_seen": r["first_seen"], "last_seen": r["last_seen"],
                 "on_obsidian": r["name"] in on_obsidian}
                for r in rs[1:] if r["name"].lower() != cur["name"].lower()]
        out.append({
            "playfab_id": pid, "current_name": cur["name"], "current_on_obsidian": cur["name"] in on_obsidian,
            "first_seen": min(r["first_seen"] for r in rs), "last_seen": max(r["last_seen"] for r in rs),
            "sources": sorted({r["source"] for r in rs}), "past_names": past,
        })
    out.sort(key=lambda e: e["last_seen"], reverse=True)
    out.sort(key=lambda e: not e["past_names"])            # stable: renamed ids first
    return out


def link_renames_from_player_ids(now: str | None = None) -> int:
    """Queue id-confirmed renames as *pending* player_identity_links when both
    names are explorer players (matched NOCASE, stored with the player_snapshots
    spelling). The owner still approves. Existing rows are never overwritten, except a
    *rejected* link to a different name: the id evidence supersedes it and it is re-queued as
    pending to the id's name (2026-12-17: a rejected Elon Musk (Squenchy) -> Yewz guess had hidden
    the id-confirmed Elon Musk (Squenchy) -> squenchy for weeks)."""
    pairs = []
    with get_conn() as conn:
        def explorer_name(n):
            row = conn.execute(
                "SELECT username FROM player_snapshots WHERE username = ? COLLATE NOCASE LIMIT 1", (n,)
            ).fetchone()
            return row[0] if row else None
        for r in player_id_renames():
            old, canon = explorer_name(r["old_name"]), explorer_name(r["canonical_name"])
            if old and canon and old != canon:
                pairs.append((old, canon))
        requeued = []
        for old, canon in pairs:
            cur = conn.execute(
                "UPDATE player_identity_links SET canonical_username = ?, status = 'pending', "
                "confidence_pct = 100.0, balance_match_pct = NULL, name_similarity_pct = NULL, "
                "detected_at = ?, reviewed_at = NULL, reviewed_by = NULL "
                "WHERE old_username = ? COLLATE NOCASE AND status = 'rejected' "
                "AND canonical_username != ? COLLATE NOCASE",
                (canon, now or _now_iso(), old, canon),
            )
            if cur.rowcount:
                requeued.append(old)
    if requeued:   # after the writer's `with` block has committed
        refresh_link_evidence(requeued, now=now)
    # ponytail: an existing pending A->B row isn't re-pointed when B later renames to C; the owner sees both rows
    return len(requeued) + sum(record_rename_candidate(old, canon, 100.0, None, None, detected_at=now)
                               for old, canon in pairs)


def store_stock_fundamentals_snapshot(symbol: str, fetched_at: str, sector: str, entry: dict) -> None:
    """One stock entry from GET /terminal/markets `sectors[sector].stocks`
    (public). liquidity / shortInterest may be null: those columns store NULL."""
    e = _blk(entry)
    liq = _blk(e.get("liquidity"))
    short = _blk(e.get("shortInterest"))
    with get_conn() as conn:
        conn.execute(
            """
            INSERT OR IGNORE INTO stock_fundamentals_snapshots
            (symbol, fetched_at, sector, price, change_24h, change_7d, volume_24h, fair_value,
             liquidity_cash, liquidity_tokens, short_positions, shares_short, short_value)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                symbol, fetched_at, _txt(sector), _num(e.get("price")), _num(e.get("change24h")),
                _num(e.get("change7d")), _num(e.get("volume24h")), _num(e.get("fairValue")),
                _num(liq.get("cash")), _num(liq.get("tokens")), _int(short.get("positionCount")),
                _num(short.get("sharesShort")), _num(short.get("totalValue")),
            ),
        )


def latest_hourly_bar_start(symbol: str) -> str | None:
    """Newest stored period_start for a symbol (a PK seek), or None."""
    with get_conn() as conn:
        row = conn.execute(
            "SELECT MAX(period_start) AS m FROM stock_hourly_bars WHERE symbol = ?", (symbol,)
        ).fetchone()
    return row["m"] if row else None


def upsert_hourly_bars(symbol: str, bars: list, fetched_at: str) -> int:
    """Store /terminal/history hourly bars, overwriting an existing bar for the
    same (symbol, period_start): recent bars can be revised upstream. Entries
    without a periodStart are skipped. Returns rows written."""
    rows = []
    for b in bars if isinstance(bars, list) else []:
        b = _blk(b)
        start = _txt(b.get("periodStart"))
        if not start:
            continue
        rows.append((
            symbol, start, _num(b.get("open")), _num(b.get("high")), _num(b.get("low")),
            _num(b.get("close")), _int(b.get("trades")), _num(b.get("volume")),
            _num(b.get("buyVolume")), _num(b.get("sellVolume")),
            _num(b.get("institutionalNet")), _num(b.get("playerNet")), fetched_at,
        ))
    if not rows:
        return 0
    with get_conn() as conn:
        conn.executemany(
            """
            INSERT INTO stock_hourly_bars
            (symbol, period_start, open, high, low, close, trades, volume,
             buy_volume, sell_volume, institutional_net, player_net, fetched_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(symbol, period_start) DO UPDATE SET
                open = excluded.open, high = excluded.high, low = excluded.low,
                close = excluded.close, trades = excluded.trades, volume = excluded.volume,
                buy_volume = excluded.buy_volume, sell_volume = excluded.sell_volume,
                institutional_net = excluded.institutional_net,
                player_net = excluded.player_net, fetched_at = excluded.fetched_at
            """,
            rows,
        )
    return len(rows)


_FLOW_COLS = "period_start, close, trades, volume, buy_volume, sell_volume, institutional_net, player_net"
FLOW_WINDOW_DAYS = 30


# Most game-reported hours before this read 0 volume for every stock.
STOCK_VOLUME_FROM = "2026-11-29T10:00:00.000Z"


def _price_hours(conn, symbol: str, since: str, until: str) -> list[list]:
    """[period_start, open, high, low, close] per UTC hour in [since, until),
    built from our own per-minute stock_prices. Hours without polls are absent."""
    hours: list[list] = []
    for r in conn.execute(
        "SELECT fetched_at, price FROM stock_prices WHERE symbol = ? AND fetched_at >= ? AND fetched_at < ? "
        "AND price > 0 ORDER BY fetched_at",
        (symbol, since, until),
    ):
        start, p = r["fetched_at"][:13] + ":00:00.000Z", r["price"]
        if hours and hours[-1][0] == start:
            b = hours[-1]
            b[2], b[3], b[4] = max(b[2], p), min(b[3], p), p
        else:
            hours.append([start, p, p, p, p])
    return hours


def backfill_hourly_bars(symbol: str) -> int:
    """Add hourly bars older than the game's first one for this symbol, from
    stock_prices, with volume and flow left NULL. Never replaces a bar; safe
    to re-run. Returns rows added. Run by scripts/backfill_hourly_candles.py."""
    with get_conn() as conn:
        first = conn.execute(
            "SELECT MIN(period_start) AS m FROM stock_hourly_bars WHERE symbol = ? AND fetched_at != 'stock_prices'", (symbol,)
        ).fetchone()["m"]
        if not first:
            return 0
        before = conn.total_changes
        conn.executemany(
            "INSERT OR IGNORE INTO stock_hourly_bars (symbol, period_start, open, high, low, close, fetched_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            [(symbol, *b, "stock_prices") for b in _price_hours(conn, symbol, "", first[:13])],
        )
        return conn.total_changes - before


def stock_candles(symbol: str) -> list[list]:
    """Every hour for one symbol, oldest first, as compact rows:
    [period_start, open, high, low, close, buy_volume, sell_volume]. The game
    publishes bars 2-3h late, so the newest hours come from stock_prices.
    Volume is None where unknown, never 0."""
    with get_conn() as conn:
        rows = [
            [r["period_start"], r["open"], r["high"], r["low"], r["close"],
             *((r["buy_volume"], r["sell_volume"]) if r["period_start"] >= STOCK_VOLUME_FROM else (None, None))]
            for r in conn.execute(
                "SELECT period_start, open, high, low, close, buy_volume, sell_volume FROM stock_hourly_bars "
                "WHERE symbol = ? AND open > 0 AND close > 0 ORDER BY period_start", (symbol,))
        ]
        if rows:
            after = datetime.fromisoformat(rows[-1][0].replace("Z", "+00:00")) + timedelta(hours=1)
            rows += [[*b, None, None] for b in _price_hours(conn, symbol, after.isoformat()[:13], "9999")]
    for r in rows:  # the game has sent a low of 0 (DMND 2026-12-13)
        r[2] = max(r[1], r[4], r[2] or 0)
        r[3] = min(r[1], r[4], r[3] if r[3] and r[3] > 0 else r[1])
    return rows


def _filled_candles(points, volume: dict, volume_from: str) -> list[list]:
    """Hourly candle rows (see stock_candles) from ordered (at, price) points, for
    markets whose price only moves on a trade: each hour opens at the previous
    close, and an hour without points is flat. Runs to the current hour. `volume`
    is {hour: [buy, sell]}; volume is None before the hour `volume_from`."""
    hours: dict[str, list] = {}
    for at, p in points:
        b = hours.setdefault(at[:13], [p, p, p, p])
        b[1], b[2], b[3] = max(b[1], p), min(b[2], p), p
    if not hours:
        return []
    rows: list[list] = []
    close = None
    t = datetime.fromisoformat(min(hours) + ":00:00+00:00")
    now = datetime.now(timezone.utc)
    while t <= now:
        hour = t.strftime("%Y-%m-%dT%H")
        o, h, low, c = hours.get(hour) or (close, close, close, close)
        if close is not None:
            o, h, low = close, max(h, close), min(low, close)
        buy, sell = volume.get(hour, (0, 0)) if hour >= volume_from else (None, None)
        rows.append([hour + ":00:00.000Z", o, h, low, c, buy, sell])
        close = c
        t += timedelta(hours=1)
    return rows


def _add_volume(volume: dict, at: str, side: str, amount) -> None:
    volume.setdefault(at[:13], [0, 0])[0 if side == "buy" else 1] += amount or 0


def token_candles(ticker: str) -> list[list]:
    """Hourly candles for one token from its own trades; volume in ELIX."""
    with get_conn() as conn:
        trades = conn.execute(
            "SELECT at, price, side, elix_amount FROM dex_feed WHERE ticker = ? AND price > 0 ORDER BY at", (ticker,)
        ).fetchall()
    volume: dict[str, list] = {}
    for r in trades:
        _add_volume(volume, r["at"], r["side"], r["elix_amount"])
    return _filled_candles([(r["at"], r["price"]) for r in trades], volume, "")


def elix_candles() -> list[list]:
    """Hourly ELIX/USD candles from chart_points. elix_feed trades fill away from
    the pool price, so they only supply the volume (in dollars)."""
    with get_conn() as conn:
        points = [(r["t"], r["p"]) for r in conn.execute("SELECT t, p FROM chart_points WHERE p > 0 ORDER BY t")]
        trades = conn.execute("SELECT at, side, cash FROM elix_feed ORDER BY at").fetchall()
    volume: dict[str, list] = {}
    for r in trades:
        _add_volume(volume, r["at"], r["side"], r["cash"])
    return _filled_candles(points, volume, trades[0]["at"][:13] if trades else "9999")


def stock_hourly_flow(symbol: str) -> list[dict]:
    """Every game-reported hourly bar for one symbol, oldest first (PK range
    read); bars we built ourselves carry no flow and are left out. Backs the
    stock detail 'Players vs institutions' panel."""
    with get_conn() as conn:
        rows = conn.execute(
            f"SELECT {_FLOW_COLS} FROM stock_hourly_bars WHERE symbol = ? AND fetched_at != 'stock_prices' "  # noqa: S608
            "ORDER BY period_start",
            (symbol,),
        ).fetchall()
    return [dict(r) for r in rows]


def stock_flow_split(now: datetime | None = None) -> dict:
    """Game-reported hourly flow (stock_hourly_bars) for the Flow tab:
    - index_hourly: player vs institutional net per hour, summed over the
      index symbols, last FLOW_WINDOW_DAYS;
    - by_symbol: per-symbol 24h / 7d player and institutional net;
    - comparison: per symbol, the game's player net next to our sampled
      tape's player net (stock_player_order_flow's method: PLAYER_TRADER_TYPES,
      direction from `side`, notional = price x quantity, no-move rows
      skipped) over the SAME span the bars cover, so the two are comparable."""
    now = now or datetime.now(timezone.utc)
    iso = lambda d: d.strftime("%Y-%m-%dT%H:%M:%S")  # noqa: E731 -- period_start is ISO with .000Z; prefix compare
    since = iso(now - timedelta(days=FLOW_WINDOW_DAYS))
    d1, d7 = iso(now - timedelta(days=1)), iso(now - timedelta(days=7))
    with get_conn() as conn:
        symbols = sorted(stock_index_members())  # the 21, minus recorded delistings
        ph = ",".join("?" * len(symbols)) or "NULL"
        hourly = conn.execute(
            f"""SELECT period_start, SUM(player_net) AS player_net, SUM(institutional_net) AS institutional_net
                FROM stock_hourly_bars WHERE period_start >= ? AND fetched_at != 'stock_prices' AND symbol IN ({ph})
                GROUP BY period_start ORDER BY period_start""",  # noqa: S608
            (since, *symbols),
        ).fetchall()
        per = conn.execute(
            """SELECT symbol,
                      SUM(CASE WHEN period_start >= ? THEN player_net END) AS player_net_24h,
                      SUM(CASE WHEN period_start >= ? THEN institutional_net END) AS institutional_net_24h,
                      SUM(CASE WHEN period_start >= ? THEN player_net END) AS player_net_7d,
                      SUM(CASE WHEN period_start >= ? THEN institutional_net END) AS institutional_net_7d,
                      SUM(player_net) AS game_player_net, MIN(period_start) AS first, MAX(period_start) AS last
               FROM stock_hourly_bars WHERE period_start >= ? AND fetched_at != 'stock_prices' GROUP BY symbol ORDER BY symbol""",
            (d1, d1, d7, d7, since),
        ).fetchall()
        first = min((r["first"] for r in per), default=None)
        last = max((r["last"] for r in per), default=None)
        until = (datetime.fromisoformat(last.replace("Z", "+00:00")) + timedelta(hours=1)).isoformat() if last else None
        # Each symbol's tape is summed over that symbol's own bar span, so a
        # symbol whose bars lag doesn't count tape the game total can't contain.
        hour = lambda ps: (datetime.fromisoformat(ps.replace("Z", "+00:00")) + timedelta(hours=1)).isoformat()  # noqa: E731
        spans = {r["symbol"]: (r["first"], hour(r["last"])) for r in per}
        tape: dict[str, dict] = {}
        if first and until:
            tph = ",".join("?" * len(PLAYER_TRADER_TYPES))
            for r in conn.execute(
                f"""SELECT symbol, at, price, price_after, quantity, side FROM stock_trade_feed
                    WHERE trader_type COLLATE NOCASE IN ({tph}) AND at >= ? AND at < ?""",  # noqa: S608
                (*PLAYER_TRADER_TYPES, first, until),
            ):
                span = spans.get(r["symbol"])
                if span is None or not (span[0] <= r["at"] < span[1]):
                    continue
                if r["price"] is None or r["price_after"] is None or r["price"] == r["price_after"]:
                    continue
                t = tape.setdefault(r["symbol"], {"net": 0.0, "trades": 0})
                notional = (r["price"] or 0) * (r["quantity"] or 0)
                t["net"] += notional if _persona_side(r) == "buy" else -notional
                t["trades"] += 1
    in_index = set(symbols)
    return {
        "symbols": symbols,
        "index_hourly": [dict(r) for r in hourly],
        "by_symbol": [
            {k: r[k] for k in ("symbol", "player_net_24h", "institutional_net_24h", "player_net_7d", "institutional_net_7d")}
            for r in per if r["symbol"] in in_index
        ],
        "comparison": {
            "since": first, "until": until,
            "rows": [
                {"symbol": r["symbol"], "game_player_net": r["game_player_net"],
                 "tape_player_net": tape.get(r["symbol"], {}).get("net", 0.0),
                 "tape_trades": tape.get(r["symbol"], {}).get("trades", 0)}
                for r in per if r["symbol"] in in_index
            ],
        },
    }


_PROTOCOL_HISTORY_COLS = (
    "elix_price", "bridge_reserve_cash", "bridge_reserve_elix", "fee_revenue_today", "fee_revenue_30d",
    "held_by_players", "in_pool", "in_token_pools", "burned", "holders", "active_tokens_24h",
)


PROTOCOL_HISTORY_DAYS = 90


def obsidian_protocol(include_history: bool = True) -> dict:
    """Latest /terminal/obsidian snapshot, latest vitrine treasury row, and
    (if include_history) the first snapshot of each hour over the last
    PROTOCOL_HISTORY_DAYS, downsampled in SQL. Every read is a fetched_at
    PK seek/range; non-Pro callers skip the history query entirely."""
    with get_conn() as conn:
        latest = conn.execute("SELECT * FROM obsidian_macro_snapshots ORDER BY fetched_at DESC LIMIT 1").fetchone()
        vitrine = conn.execute("SELECT * FROM vitrine_treasury_snapshots ORDER BY at DESC LIMIT 1").fetchone()
        history = []
        if include_history:
            since = (datetime.now(timezone.utc) - timedelta(days=PROTOCOL_HISTORY_DAYS)).isoformat()
            history = [dict(r) for r in conn.execute(
                f"""SELECT fetched_at, {', '.join(_PROTOCOL_HISTORY_COLS)} FROM obsidian_macro_snapshots
                    WHERE fetched_at IN (
                        SELECT MIN(fetched_at) FROM obsidian_macro_snapshots
                        WHERE fetched_at >= ? GROUP BY substr(fetched_at, 1, 13))
                    ORDER BY fetched_at""",  # noqa: S608
                (since,),
            )]
    return {
        "latest": dict(latest) if latest else None,
        "vitrine": dict(vitrine) if vitrine else None,
        "history": history,
    }


def store_obsidian_macro_snapshot(fetched_at: str, payload: dict) -> None:
    """One GET /terminal/obsidian payload (public). A missing block or field
    stores NULL. tokenMarket.aggregateMarketCapElix is skipped: it sums
    per-token caps into a meaningless ~5e14."""
    p = _blk(payload)
    e, sup, br = _blk(p.get("elix")), _blk(p.get("supply")), _blk(p.get("bridge"))
    fee, tm, net = _blk(br.get("feeRevenue")), _blk(p.get("tokenMarket")), _blk(p.get("network"))
    values = (
        fetched_at, _txt(p.get("timestamp")), _txt(p.get("phase")),
        _num(e.get("priceCash")), _num(e.get("change24h")), _num(e.get("marketCapCash")),
        _num(e.get("volumeCashToday")), _int(e.get("tradesToday")),
        _num(e.get("low24h")), _num(e.get("high24h")), _num(e.get("entryFee")), _num(e.get("exitFee")),
        _num(sup.get("genesis")), _num(sup.get("heldByPlayers")), _num(sup.get("inPool")),
        _num(sup.get("inTokenPools")), _num(sup.get("undistributedAirdrop")),
        _num(sup.get("burned")), _num(sup.get("circulating")),
        _num(br.get("reserveCash")), _num(br.get("reserveElix")), _num(br.get("totalCashBurned")),
        _num(fee.get("today")), _num(fee.get("trailing7d")), _num(fee.get("trailing30d")),
        _int(tm.get("liveTokens")), _int(tm.get("totalLaunched")), _num(tm.get("tvlElix")),
        _num(tm.get("volumeElix24h")), _int(tm.get("launches7d")),
        _int(net.get("holders")), _int(net.get("activeTokens24h")),
        _num(net.get("airdropReserveElix")), _num(net.get("airdropDistributedElix")),
    )
    with get_conn() as conn:
        conn.execute(
            f"INSERT OR IGNORE INTO obsidian_macro_snapshots VALUES ({','.join('?' * len(values))})",  # noqa: S608
            values,
        )


def store_economy_snapshot(fetched_at: str, payload: dict):
    """Persist one GET /terminal/economy response -- public, unauthenticated,
    server-wide (one row per sweep, not per gem/symbol). The mining,
    processing, labor and pawnPool blocks are stored since 2026-11-27
    (endpoint map P1-1). `pawnPool.currentRate` is NOT the rate actually
    paid (that is /gems/pawn-rate, pawn_rate_snapshots). Every block is
    optional upstream: a missing block stores NULLs."""
    money_supply = _blk(payload.get("moneySupply"))
    active_players = _blk(payload.get("activePlayers"))
    volume = _blk(payload.get("volume"))
    shorts = _blk(payload.get("shorts"))
    dividend_pools = _blk(payload.get("dividendPools"))
    pawn = _blk(payload.get("pawnPool"))
    mining = _blk(payload.get("mining"))
    processing = _blk(payload.get("processing"))
    labor = _blk(payload.get("labor"))
    with get_conn() as conn:
        conn.execute(
            """
            INSERT OR IGNORE INTO economy_snapshots
            (fetched_at, money_supply_current, money_supply_change, total_assets,
             notional_assets, asset_ratio, paper_premium, active_players_24h,
             active_players_7d, volume_marketplace, volume_pawn, volume_transfers,
             volume_total, shorts_total_interest, dividend_pools_balance,
             dividend_pools_deposited, dividend_pools_distributed,
             pawn_pool_balance, pawn_pool_target_balance, pawn_pool_rate,
             pawn_pool_condition, pawn_pool_price_ratio, pawn_pool_deposited,
             pawn_pool_withdrawn, mining_total_output, mining_change,
             processing_throughput_24h, processing_change, labor_open_jobs,
             labor_employed_workers, labor_change, snapshot_date)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?,
                    ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                fetched_at, money_supply.get("current"), money_supply.get("change"),
                payload.get("totalAssets"), payload.get("notionalAssets"),
                payload.get("assetRatio"), payload.get("paperPremium"),
                active_players.get("last24h"), active_players.get("last7d"),
                volume.get("marketplace"), volume.get("pawn"), volume.get("transfers"),
                volume.get("total"), shorts.get("totalInterest"),
                dividend_pools.get("totalBalance"), dividend_pools.get("totalDeposited"),
                dividend_pools.get("totalDistributed"),
                _num(pawn.get("balance")), _num(pawn.get("targetBalance")), _num(pawn.get("currentRate")),
                _txt(pawn.get("marketCondition")), _num(pawn.get("priceRatio")),
                _num(pawn.get("totalDeposited")), _num(pawn.get("totalWithdrawn")),
                _num(mining.get("totalOutput")), _num(mining.get("change")),
                _num(processing.get("throughput24h")), _num(processing.get("change")),
                _int(labor.get("openJobs")), _int(labor.get("employedWorkers")), _num(labor.get("change")),
                _txt(payload.get("snapshotDate")),
            ),
        )


def pawn_history(since_iso: str) -> dict:
    """Pawn-rate inputs since `since_iso`, each list ascending by fetched_at:
    the rate actually paid (pawn_rate_snapshots), global gem supply, and the
    economy block's pawnPool fields (currentRate there is NOT the paid rate)."""
    with get_conn() as conn:
        def rows(sql):
            return [dict(r) for r in conn.execute(sql, (since_iso,)).fetchall()]
        return {
            "pawnRate": rows("SELECT * FROM pawn_rate_snapshots WHERE fetched_at >= ? ORDER BY fetched_at"),
            "supply": rows("SELECT * FROM gem_supply_snapshots WHERE fetched_at >= ? ORDER BY fetched_at"),
            "economyPawnPool": rows(
                """SELECT fetched_at, pawn_pool_rate, pawn_pool_condition, pawn_pool_price_ratio,
                          pawn_pool_balance
                   FROM economy_snapshots WHERE fetched_at >= ? ORDER BY fetched_at"""),
        }


def latest_gem_commodities() -> list[dict]:
    """Most recent gem_commodities_snapshots row per gem type."""
    with get_conn() as conn:
        rows = conn.execute(
            """
            SELECT gcs.* FROM gem_commodities_snapshots gcs
            JOIN (
                SELECT gem_type, MAX(fetched_at) AS m FROM gem_commodities_snapshots GROUP BY gem_type
            ) latest ON latest.gem_type = gcs.gem_type AND latest.m = gcs.fetched_at
            ORDER BY gcs.gem_type
            """
        ).fetchall()
    return [dict(row) for row in rows]


def latest_economy_snapshot() -> dict | None:
    """Most recent economy_snapshots row, or None if never polled."""
    with get_conn() as conn:
        row = conn.execute(
            "SELECT * FROM economy_snapshots ORDER BY fetched_at DESC LIMIT 1"
        ).fetchone()
    return dict(row) if row else None


def store_stock_price_history(symbol: str, point: dict):
    """Persist one point from a GET /prices/history/{symbol}?range=all
    response. Called by stock_poller.backfill_stock_history()."""
    with get_conn() as conn:
        conn.execute(
            """
            INSERT OR IGNORE INTO stock_price_history
            (symbol, timestamp, price, high, low, volume)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (symbol, point.get("timestamp"), point.get("price"), point.get("high"),
             point.get("low"), point.get("volume")),
        )


def store_stock_trades(trades: list[dict]) -> int:
    """Persist rows from a GET /trades/recent response's `trades` list.
    INSERT OR IGNORE keyed on upstream's own trade `id` -- unlike
    dex_feed/elix_feed, stock trades have no player-rename problem
    (traderName is a fixed AI-persona label), so the upstream id is used
    directly as the primary key. Returns the number of rows actually
    inserted (a repeat id from the endpoint's rolling window returns 0
    for that row). One bad row (e.g. missing/malformed) is caught, logged,
    and skipped rather than aborting the whole batch -- mirrors
    stock_poller.sweep_stock_prices()'s per-row resilience, just owned
    inside this function instead of at the call site."""
    stored = 0
    with get_conn() as conn:
        for trade in trades:
            try:
                cur = conn.execute(
                    """
                    INSERT OR IGNORE INTO stock_trade_feed
                    (id, at, stock_id, symbol, trader_name, trader_type, side,
                     quantity, price, price_impact, price_after)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        trade.get("id"), trade.get("timestamp"), trade.get("stockId"),
                        trade.get("symbol"), trade.get("traderName"), trade.get("traderType"),
                        trade.get("side"), trade.get("quantity"), trade.get("price"),
                        trade.get("priceImpact"), trade.get("priceAfter"),
                    ),
                )
                stored += cur.rowcount
            except Exception as exc:  # noqa: BLE001
                logger.error("stock trade store failed for %r: %s", trade, exc)
    return stored


def _persona_side(row) -> str:
    """A stock_trade_feed row's real trade direction. `side` is authoritative
    (verified against the chained price_after series: 100% agreement, all
    trader types); the per-row price->price_after gap is only a fallback for
    the rare row with a missing/garbled `side`, and is itself a sign-inverted
    slippage quote so it must not be trusted when `side` is present."""
    s = row["side"]
    if s in ("buy", "sell"):
        return s
    return "buy" if row["price_after"] > row["price"] else "sell"


# A baseline pinned before this changed keeps its old "idealized_before_costs"


def record_stock_poll(
    feed: str, fetched_at: str, success: bool, response_rows: int = 0,
    inserted_rows: int = 0, oldest_id: int | None = None,
    newest_id: int | None = None, id_gap: bool = False,
    truncated: bool = False, error: str | None = None,
):
    """Persist one stock sweep outcome, including rolling-feed quality flags."""
    with get_conn() as conn:
        conn.execute(
            """
            INSERT OR REPLACE INTO stock_poll_runs
            (feed, fetched_at, success, response_rows, inserted_rows,
             oldest_id, newest_id, id_gap, truncated, error)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (feed, fetched_at, int(success), response_rows, inserted_rows,
             oldest_id, newest_id, int(id_gap), int(truncated), error),
        )


def stock_poll_quality(feed: str = "trades", now: str | None = None) -> dict:
    """Summarize persisted poll completeness without inventing missing rows."""
    interval = config.STOCK_TRADE_SWEEP_SECONDS if feed == "trades" else config.STOCK_SWEEP_SECONDS
    with get_conn() as conn:
        row = conn.execute(
            """
            SELECT COUNT(*) AS observed_sweeps,
                   MIN(fetched_at) AS first_at,
                   MAX(fetched_at) AS latest,
                   SUM(success) AS successful,
                   SUM(response_rows) AS response_rows,
                   SUM(inserted_rows) AS inserted_rows,
                   MAX(id_gap) AS any_gap,
                   MAX(truncated) AS any_truncation,
                   MIN(success) AS any_failure
            FROM stock_poll_runs
            WHERE feed = ?
            """,
            (feed,),
        ).fetchone()
    if not row["observed_sweeps"]:
        return {
            "as_of": None, "stale_age_seconds": None, "observed_sweeps": 0,
            "expected_sweeps": 0, "coverage_pct": 0.0, "observed_rows": 0,
            "duplicate_count": 0, "gap_warning": False, "truncation_warning": False,
            "warnings": ["no poll history"], "readiness": "insufficient",
            "confidence_label": "insufficient",
        }

    def parse(value):
        return datetime.fromisoformat(value.replace("Z", "+00:00"))

    latest = row["latest"]
    current = parse(now) if now else datetime.now(timezone.utc)
    stale_age = max(0, int((current - parse(latest)).total_seconds()))
    span = max(0, (parse(latest) - parse(row["first_at"])).total_seconds())
    expected = max(1, int(span / interval) + 1)
    successful = row["successful"] or 0
    response_rows = row["response_rows"] or 0
    inserted_rows = row["inserted_rows"] or 0
    warnings = []
    gap_warning = bool(row["any_gap"])
    truncation_warning = bool(row["any_truncation"])
    if not row["any_failure"]:
        warnings.append("poll failure")
    if gap_warning:
        warnings.append("trade id gap")
    if truncation_warning:
        warnings.append("rolling response may be truncated")
    if stale_age > interval * 2:
        warnings.append("stale poll")
    coverage_pct = round(successful / expected * 100, 2)
    if coverage_pct < 80:
        warnings.append("incomplete sweep coverage")
    ready = bool(successful and not warnings)
    return {
        "as_of": latest,
        "stale_age_seconds": stale_age,
        "observed_sweeps": row["observed_sweeps"],
        "expected_sweeps": expected,
        "coverage_pct": coverage_pct,
        "observed_rows": response_rows,
        "duplicate_count": max(0, response_rows - inserted_rows),
        "gap_warning": gap_warning,
        "truncation_warning": truncation_warning,
        "warnings": warnings,
        "readiness": "ready" if ready else "insufficient",
        "confidence_label": "observational" if ready else "insufficient",
    }


def stock_poll_coverage(days: int = 30) -> dict:
    """Per-day sweep completeness from stock_poll_runs, for the coverage
    strip on the Structure tab. completeness = observed sweeps / expected
    sweeps for that feed's cadence, clamped to 1.0. Newest day first."""
    cutoff = (datetime.now(timezone.utc) - timedelta(days=days)).strftime("%Y-%m-%dT%H:%M:%S")
    expected = {
        "trades": max(int(86400 / config.STOCK_TRADE_SWEEP_SECONDS), 1),
        "prices": max(int(86400 / config.STOCK_SWEEP_SECONDS), 1),
    }
    out: dict = {"trades": [], "prices": [], "expected_per_day": expected}
    with get_conn() as conn:
        rows = conn.execute(
            """
            SELECT feed,
                   substr(fetched_at, 1, 10) AS day,
                   COUNT(*) AS runs,
                   COALESCE(SUM(success), 0) AS ok,
                   COALESCE(SUM(id_gap), 0) AS gaps,
                   COALESCE(SUM(truncated), 0) AS truncated
            FROM stock_poll_runs
            WHERE fetched_at >= ? AND feed IN ('trades', 'prices')
            GROUP BY feed, day
            ORDER BY day DESC
            """,
            (cutoff,),
        ).fetchall()
    for r in rows:
        feed = r["feed"]
        exp = expected.get(feed, 1)
        out.setdefault(feed, []).append({
            "day": r["day"],
            "runs": r["runs"],
            "ok": r["ok"],
            "gaps": r["gaps"],
            "truncated": r["truncated"],
            "completeness": min(r["runs"] / exp, 1.0) if exp else None,
        })
    return out


def stock_incomplete_days(feed: str, lookback_days: int = 30) -> set[str]:
    """ISO dates in the window whose sweep count for `feed` is under half
    the trailing-7-day median sweep count -- a data-derived 'this day's
    collection was broken' flag (e.g. 2026-08-29). Used to drop buckets
    from persona-drift stats so a poll gap doesn't read as behaviour
    change."""
    cutoff = (datetime.now(timezone.utc) - timedelta(days=lookback_days)).strftime("%Y-%m-%dT%H:%M:%S")
    with get_conn() as conn:
        rows = conn.execute(
            """
            SELECT substr(fetched_at, 1, 10) AS day, COUNT(*) AS runs
            FROM stock_poll_runs
            WHERE fetched_at >= ? AND feed = ?
            GROUP BY day
            ORDER BY day
            """,
            (cutoff, feed),
        ).fetchall()
    counts = [r["runs"] for r in rows]
    if len(counts) < 8:
        return set()
    bad: set[str] = set()
    for i, r in enumerate(rows):
        prior = counts[max(0, i - 7):i]
        if len(prior) < 4:
            continue
        median = sorted(prior)[len(prior) // 2]
        if median > 0 and r["runs"] < 0.5 * median:
            bad.add(r["day"])
    return bad


def store_earnings_report(symbol: str, report: dict):
    """Persist one entry from a GET /earnings/stock/{symbol} response's
    `reports` list -- see the internal design notes.
    for the confirmed schema. `key_drivers` is stored as JSON since its
    shape (which metrics appear) varies by sector, not a fixed column set.
    revenue/earnings/eps and their `_previous` counterparts arrive from
    upstream as numeric strings -- cast to float here so stored rows are
    directly usable for math without a cast at every read site."""
    def _num(v):
        return float(v) if v is not None else None

    with get_conn() as conn:
        conn.execute(
            """
            INSERT OR IGNORE INTO earnings_reports
            (symbol, id, period_label, period_start, period_end, report_date,
             revenue, earnings, eps, revenue_previous, earnings_previous, eps_previous,
             key_drivers, status, released_at, dividend_action,
             dividend_yield_before, dividend_yield_after)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                symbol, report.get("id"), report.get("period_label"), report.get("period_start"),
                report.get("period_end"), report.get("report_date"), _num(report.get("revenue")),
                _num(report.get("earnings")), _num(report.get("eps")), _num(report.get("revenue_previous")),
                _num(report.get("earnings_previous")), _num(report.get("eps_previous")),
                json.dumps(report.get("key_drivers") or []), report.get("status"), report.get("released_at"),
                report.get("dividend_action"), report.get("dividend_yield_before"),
                report.get("dividend_yield_after"),
            ),
        )


def store_earnings_upcoming(symbol: str, next_report: dict, fetched_at: str):
    """Persist a GET /earnings/stock/{symbol} response's top-level
    `nextReport` field. INSERT OR REPLACE -- this is a mutable "current
    known next report" cache, not append-only history (joins
    player_display_names/admin_grants/secret_access_grants as the small
    set of REPLACE-based tables in this schema)."""
    with get_conn() as conn:
        conn.execute(
            """
            INSERT OR REPLACE INTO earnings_upcoming (symbol, period_label, report_date, fetched_at)
            VALUES (?, ?, ?, ?)
            """,
            (symbol, next_report.get("periodLabel"), next_report.get("reportDate"), fetched_at),
        )


def _earnings_reaction(symbol: str, released_at: str) -> dict | None:
    """Forward price return at +15m/+1h/+4h/+24h/+72h and the 1h notional
    volume ratio (after/before) around an earnings release. None unless
    stock_prices for `symbol` covers >=60min before and >=24h after t0.
    `r_72h` is gated independently -- None when coverage doesn't reach
    +72h -- so a release <72h old still gets the rest of the reaction."""
    try:
        t0 = datetime.fromisoformat(released_at.replace("Z", "+00:00"))
    except (ValueError, AttributeError):
        return None
    # Bound the price pull to the window the reaction actually reads
    # (t0-90min .. t0+25h): idx_stock_prices_symbol(symbol, fetched_at)
    # turns a ~260k-row/symbol scan into ~1500 rows. The -90min lower
    # bound sits earlier than the -60min coverage gate below, so "no
    # snapshot in the -90..-60min slice" still correctly means
    # "pre-coverage doesn't reach back far enough".
    win_lo = (t0 - timedelta(minutes=90)).isoformat()
    win_hi = (t0 + timedelta(hours=73)).isoformat()
    with get_conn() as conn:
        px = conn.execute(
            "SELECT fetched_at, price FROM stock_prices "
            "WHERE symbol = ? AND fetched_at BETWEEN ? AND ? ORDER BY fetched_at",
            (symbol, win_lo, win_hi),
        ).fetchall()
        trades = conn.execute(
            "SELECT at, quantity, price FROM stock_trade_feed WHERE symbol = ? AND at >= ? AND at <= ?",
            (symbol,
             (t0 - timedelta(minutes=60)).isoformat(),
             (t0 + timedelta(minutes=60)).isoformat()),
        ).fetchall()
    pts = []
    for r in px:
        try:
            pts.append((datetime.fromisoformat(r["fetched_at"].replace("Z", "+00:00")), r["price"]))
        except (ValueError, AttributeError):
            continue
    if not pts:
        return None
    if pts[0][0] > t0 - timedelta(minutes=60) or pts[-1][0] < t0 + timedelta(hours=24):
        return None

    def price_at(target):
        return min(pts, key=lambda p: abs((p[0] - target).total_seconds()))[1]

    # Baseline is the last snapshot strictly before the release; a bar
    # stamped exactly at t0 may already carry the reaction.
    pre = [p for p in pts if p[0] < t0]
    if not pre or not pre[-1][1]:
        return None
    p0 = pre[-1][1]

    def rel(delta):
        p = price_at(t0 + delta)
        return (p - p0) / p0 if p0 else None

    before = after = 0.0
    for tr in trades:
        try:
            tt = datetime.fromisoformat(tr["at"].replace("Z", "+00:00"))
        except (ValueError, AttributeError):
            continue
        notional = (tr["quantity"] or 0.0) * (tr["price"] or 0.0)
        if tt < t0:
            before += notional
        else:
            after += notional
    return {
        "r_15m": rel(timedelta(minutes=15)),
        "r_1h": rel(timedelta(hours=1)),
        "r_4h": rel(timedelta(hours=4)),
        "r_24h": rel(timedelta(hours=24)),
        "r_72h": rel(timedelta(hours=72)) if pts[-1][0] >= t0 + timedelta(hours=72) else None,
        "vol_ratio_1h": (after / before) if before > 0 else None,
    }


def _augment_earnings_row(row: dict) -> dict:
    row["revenue_surprise"] = stats.earnings_surprise(row.get("revenue"), row.get("revenue_previous"))
    row["earnings_surprise"] = stats.earnings_surprise(row.get("earnings"), row.get("earnings_previous"))
    row["reaction"] = _earnings_reaction(row["symbol"], row["released_at"]) if row.get("released_at") else None
    return row


def earnings_history_for(symbol: str) -> list[dict]:
    """All earnings_reports rows for one symbol, newest report_date first.
    Backs GET /api/admin/stocks/<symbol>/earnings."""
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT * FROM earnings_reports WHERE symbol = ? ORDER BY report_date DESC",
            (symbol,),
        ).fetchall()
    return [_augment_earnings_row(dict(r)) for r in rows]


def earnings_history_all() -> list[dict]:
    """All earnings_reports rows across every ticker, newest first. Backs
    GET /api/admin/stocks/earnings -- the Stock Terminal's aggregate
    market-cap chart wants earnings markers too, not just a single
    ticker's own detail page (earnings_history_for). No time window (unlike
    stock_whale_trades' 24h bound): this table is one row per ticker per
    reporting period, low enough volume that an unbounded scan is fine, and
    (symbol, report_date) already isn't indexed usefully for a cross-symbol
    query anyway -- idx_earnings_reports_symbol_date only helps the
    per-symbol lookup above."""
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT * FROM earnings_reports ORDER BY report_date DESC",
        ).fetchall()
    return [_augment_earnings_row(dict(r)) for r in rows]


def earnings_upcoming_all() -> list[dict]:
    """All earnings_upcoming rows, ordered by report_date ascending (soonest
    first). Backs GET /api/admin/stocks/earnings/upcoming."""
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT * FROM earnings_upcoming ORDER BY report_date ASC",
        ).fetchall()
    return [dict(r) for r in rows]


EARNINGS_STUDY_MIN_PAIRS = 3


def stock_earnings_reaction_study() -> dict:
    """Aggregate event study over every released earnings report with both
    a computable EPS surprise and a price reaction: correlation of surprise
    with the +1h/+24h/+72h return, the negative- vs positive-surprise mean
    return at each horizon (the reaction is asymmetric -- see the 2026-09-08
    pattern report), the mean 1h volume ratio, and the per-release points
    for a scatter. Reuses earnings_history_all()'s augmented rows so it
    shares _earnings_reaction()'s single-pass price windows. Backs GET
    /api/admin/stocks/earnings/study.

    n is tiny (one ~21-day rotation cycle so far) -- correlations are
    None until EARNINGS_STUDY_MIN_PAIRS complete pairs exist, and the
    frontend labels the whole panel as indicative."""
    horizons = ("r_1h", "r_24h", "r_72h")
    points = []
    for row in earnings_history_all():
        surprise = row.get("earnings_surprise")
        reaction = row.get("reaction")
        if surprise is None or reaction is None:
            continue
        points.append({
            "symbol": row["symbol"],
            "report_date": row.get("report_date"),
            "surprise": surprise,
            "vol_ratio_1h": reaction.get("vol_ratio_1h"),
            **{h: reaction.get(h) for h in horizons},
        })

    def _corr(key: str):
        pairs = [(p["surprise"], p[key]) for p in points if p[key] is not None]
        if len(pairs) < EARNINGS_STUDY_MIN_PAIRS:
            return None
        try:
            return round(statistics.correlation([a for a, _ in pairs], [b for _, b in pairs]), 4)
        except statistics.StatisticsError:
            return None

    def _mean(vals):
        vals = [v for v in vals if v is not None]
        return round(sum(vals) / len(vals), 6) if vals else None

    neg = [p for p in points if p["surprise"] < 0]
    pos = [p for p in points if p["surprise"] > 0]

    return {
        "n": len(points),
        "correlations": {h: _corr(h) for h in horizons},
        "by_sign": {
            "negative": {"n": len(neg), **{h: _mean(p[h] for p in neg) for h in horizons}},
            "positive": {"n": len(pos), **{h: _mean(p[h] for p in pos) for h in horizons}},
        },
        "vol_ratio_1h_mean": _mean(p["vol_ratio_1h"] for p in points),
        "points": points,
    }


# `trader_type` values that represent a real player's own trade (a
# self-directed buy/sell, or opening/closing a short) rather than one of
# the market's fixed AI trading personas (`noise`, `dayTrader`,
# `meanReversion`, etc. -- each of those always maps to exactly one fixed
# `trader_name`, confirmed against live data, whereas these three map to
# many distinct real usernames). This is an exact signal, not a
# frequency-based heuristic -- issue #227's "players vs AI" filter.
PLAYER_TRADER_TYPES = ("player", "short_open", "short_close")

# trader_type values that look like a fixed AI persona in stock_trade_feed
# but aren't -- confirmed against live data 2026-08-12. "liquidation" tags
# a real player's forced short-liquidation with the liquidated player's
# own name (both observed trader_names, Harrison Rubin and Sambro, are
# confirmed real players in player_snapshots), not a fixed AI identity.
AI_PERSONA_EXCLUDED_TYPES = ("liquidation",)


def stock_ai_persona_list() -> list[dict]:
    """Distinct AI persona trader_type/trader_name pairs currently seen in
    stock_trade_feed, excluding real-player trader types
    (PLAYER_TRADER_TYPES) and non-persona types masquerading as one
    (AI_PERSONA_EXCLUDED_TYPES). trader_type is the stable, unique key
    (unique once AI_PERSONA_EXCLUDED_TYPES is excluded); trader_name is
    display-only. Derived dynamically rather than hardcoded, so a new
    upstream persona shows up without a code change. Ordered by
    trader_type. The additional impact aggregates let the list route avoid
    materializing each persona's full history. Backs GET
    /api/admin/stocks/traders."""
    excluded = PLAYER_TRADER_TYPES + AI_PERSONA_EXCLUDED_TYPES
    placeholders = ",".join("?" for _ in excluded)
    with get_conn() as conn:
        rows = conn.execute(
            f"""
            SELECT trader_type, trader_name, COUNT(*) AS trade_count,
                   AVG(price_impact) AS avg_price_impact,
                   SUM(CASE WHEN side = 'buy' AND price IS NOT NULL
                                 AND quantity IS NOT NULL
                            THEN price * quantity ELSE 0 END) AS buy_notional,
                   SUM(CASE WHEN side = 'sell' AND price IS NOT NULL
                                 AND quantity IS NOT NULL
                            THEN price * quantity ELSE 0 END) AS sell_notional
            FROM stock_trade_feed
            WHERE trader_type COLLATE NOCASE NOT IN ({placeholders})
            GROUP BY trader_type, trader_name
            ORDER BY trader_type
            """,  # noqa: S608 - placeholders only, no interpolated user input
            excluded,
        ).fetchall()
    return [dict(r) for r in rows]


AI_PERSONA_TRADER_TYPES = (
    "noise", "dayTrader", "meanReversion", "fundamentalist", "market_maker",
    "apexCapital", "ashfordPartners", "selaPartners", "earnings",
    "clarityCapital", "momentum",
)
STOCK_PENNY_SYMBOLS = frozenset({"SYNX", "DUST", "VNTR", "SHFT", "PAWN"})
_PERSONA_DRIFT_METRICS = ("buy_share", "mean_impact_bps", "iat_cv", "symbols")


def stock_persona_daily_activity(trader_type: str | None = None) -> list[dict]:
    """Per-persona, per-UTC-day behaviour series from stock_trade_feed:
    trade count, buy-share (from the `side` column, non-penny symbols
    only), mean price impact in bps, inter-arrival-time coefficient of
    variation, distinct symbol count. Buckets on a known-incomplete
    collection day are dropped. Backs the persona drift monitor (B1).

    Bounded to the trailing 30 days: the drift metrics only look back
    ~3 weeks and stock_incomplete_days is already 30-day scoped, so an
    unbounded scan of stock_trade_feed (millions of rows, docs/engineering-notes.md's
    OOM invariant) buys nothing. The trader_type predicate carries
    COLLATE NOCASE so idx_stock_trade_feed_trader_type drives it
    (index search, not a full SCAN + temp b-tree)."""
    incomplete = stock_incomplete_days("trades", 30)
    cutoff = (datetime.now(timezone.utc) - timedelta(days=30)).strftime("%Y-%m-%dT%H:%M:%S")
    placeholders = ",".join("?" for _ in AI_PERSONA_TRADER_TYPES)
    params: list = [*AI_PERSONA_TRADER_TYPES, cutoff]
    where = f"trader_type COLLATE NOCASE IN ({placeholders}) AND at >= ?"
    if trader_type is not None:
        where = "trader_type = ? COLLATE NOCASE AND at >= ?"
        params = [trader_type, cutoff]
    with get_conn() as conn:
        rows = conn.execute(
            f"""
            SELECT trader_type, substr(at, 1, 10) AS day, at, symbol,
                   price, price_after, price_impact, side
            FROM stock_trade_feed
            WHERE {where}
            ORDER BY trader_type, at
            """,  # noqa: S608 - placeholders only, no interpolated user input
            params,
        ).fetchall()

    from collections import defaultdict
    buckets: dict = defaultdict(list)
    for r in rows:
        if r["day"] in incomplete:
            continue
        buckets[(r["trader_type"], r["day"])].append(r)

    out = []
    for (tt, day), rs in sorted(buckets.items()):
        impacts = [x["price_impact"] for x in rs if x["price_impact"] is not None]
        # Direction from `side` (authoritative); the penny-symbol exclusion
        # is kept for series continuity but is no longer a correctness
        # requirement now that it doesn't rely on sign(price_after - price).
        non_penny_dir = [
            1 if _persona_side(x) == "buy" else 0
            for x in rs
            if x["symbol"] not in STOCK_PENNY_SYMBOLS
            and x["price"] is not None and x["price_after"] is not None
            and x["price_after"] != x["price"]
        ]
        times = sorted(
            datetime.fromisoformat(x["at"].replace("Z", "+00:00")).timestamp() for x in rs
        )
        gaps = [b - a for a, b in zip(times, times[1:])]
        mean_gap = sum(gaps) / len(gaps) if gaps else 0.0
        if len(gaps) > 1 and mean_gap > 0:
            var = sum((g - mean_gap) ** 2 for g in gaps) / (len(gaps) - 1)
            iat_cv = (var ** 0.5) / mean_gap
        else:
            iat_cv = None
        out.append({
            "trader_type": tt,
            "day": day,
            "n": len(rs),
            "buy_share": (sum(non_penny_dir) / len(non_penny_dir)) if len(non_penny_dir) >= 20 else None,
            "mean_impact_bps": (sum(impacts) / len(impacts) * 1e4) if impacts else None,
            "iat_cv": iat_cv,
            "symbols": len({x["symbol"] for x in rs}),
        })
    return out


def _persona_drift_metrics(rows: list[dict]) -> tuple[dict, int, bool]:
    """Per-metric trailing-band comparison shared by
    stock_persona_drift_summary (every persona) and stock_persona_drift_row
    (one persona). `rows` is one persona's stock_persona_daily_activity
    output in any order. Returns (metrics, out_of_band_count, insufficient)
    where `insufficient` is True below 7 day rows."""
    rows = sorted(rows, key=lambda r: r["day"])
    metrics: dict = {}
    out_of_band_count = 0
    insufficient = len(rows) < 7
    for m in _PERSONA_DRIFT_METRICS:
        series = [r[m] for r in rows[:-1] if r[m] is not None]
        latest = rows[-1][m] if rows else None
        if len(series) < 6 or latest is None:
            metrics[m] = {"latest": latest, "trail_mean": None, "trail_std": None,
                          "z": None, "out_of_band": False}
            continue
        mean = sum(series) / len(series)
        std = (sum((v - mean) ** 2 for v in series) / (len(series) - 1)) ** 0.5
        if std > 0:
            z = (latest - mean) / std
            oob = abs(z) > 2.0
        else:
            # Flat trailing window: no numeric z (matches the anomaly-
            # history idiom elsewhere), but any real deviation on the
            # latest day is still out of band.
            z = None
            oob = latest != mean
        out_of_band_count += 1 if oob else 0
        metrics[m] = {"latest": latest, "trail_mean": mean, "trail_std": std,
                      "z": z, "out_of_band": oob}
    return metrics, out_of_band_count, insufficient


def _persona_drift_flag(out_of_band_count: int, insufficient: bool) -> str:
    if insufficient:
        return "insufficient"
    if out_of_band_count >= 2:
        return "drift"
    if out_of_band_count == 1:
        return "watch"
    return "ok"


def stock_persona_drift_summary() -> list[dict]:
    """One row per AI persona comparing its latest complete day to the
    trailing mean +/- 2 std of its prior days, per metric. flag: 'ok',
    'watch' (1 metric out of band), 'drift' (>=2), 'insufficient' (< 7
    day rows). Backs the summary table on /stocks/traders (B1)."""
    daily = stock_persona_daily_activity(None)
    personas = stock_ai_persona_list()
    names = {p["trader_type"]: p["trader_name"] for p in personas}
    by_persona: dict = {}
    for row in daily:
        by_persona.setdefault(row["trader_type"], []).append(row)

    # AI_PERSONA_TRADER_TYPES is a hardcoded mirror of upstream's persona
    # set; unioning it with the DB-derived stock_ai_persona_list() is the
    # desync guard (FR9). A persona present in the feed but missing from the
    # tuple still gets a row -- its flag stays 'insufficient' until it has
    # history, which is the correct signal.
    trader_types = list(AI_PERSONA_TRADER_TYPES) + [
        p["trader_type"] for p in personas if p["trader_type"] not in AI_PERSONA_TRADER_TYPES
    ]

    summary = []
    for tt in trader_types:
        metrics, oob, insufficient = _persona_drift_metrics(by_persona.get(tt, []))
        summary.append({
            "trader_type": tt,
            "trader_name": names.get(tt, tt),
            "flag": _persona_drift_flag(oob, insufficient),
            "metrics": metrics,
        })
    return summary


def stock_persona_drift_row(trader_type: str, trader_name: str | None = None) -> dict:
    """One persona's drift summary row -- same shape as a
    stock_persona_drift_summary() entry, but bounded: it runs the 30-day
    single-persona stock_persona_daily_activity(trader_type) scan instead
    of the all-persona scan. Backs the detail page's ±2σ drift band (B1/FR7)
    without paying stock_persona_drift_summary()'s full cost (FR6)."""
    metrics, oob, insufficient = _persona_drift_metrics(
        stock_persona_daily_activity(trader_type)
    )
    return {
        "trader_type": trader_type,
        "trader_name": trader_name or trader_type,
        "flag": _persona_drift_flag(oob, insufficient),
        "metrics": metrics,
    }


PERSONA_NET_FLOW_WINDOW_HOURS = 72


def stock_persona_net_flow() -> dict:
    """Net signed order flow by AI persona over the trailing
    PERSONA_NET_FLOW_WINDOW_HOURS, in percent of outstanding shares
    (buy = +, sell = -, from the `side` column). Makes the structural
    dynamic legible: one persona (ashfordPartners) is a persistent net
    seller that roughly balances the buy-tilted stabilisers -- see the
    2026-09-08 pattern report, section 3. `by_symbol` is the same figure
    split per ticker, for a per-symbol "downward pressure" read. Backs
    /api/admin/stocks/persona-flow.

    One index-driven aggregate: AI_PERSONA_TRADER_TYPES + `at >=` cutoff
    means idx_stock_trade_feed_trader_type(trader_type, at) drives it, and
    the GROUP BY collapses to ~persona x symbol rows before Python sees
    them."""
    since = (datetime.now(timezone.utc) - timedelta(hours=PERSONA_NET_FLOW_WINDOW_HOURS)) \
        .isoformat(timespec="milliseconds").replace("+00:00", "Z")
    placeholders = ",".join("?" for _ in AI_PERSONA_TRADER_TYPES)
    with get_conn() as conn:
        rows = conn.execute(
            f"""
            SELECT trader_type, symbol,
                   SUM(CASE side WHEN 'buy' THEN quantity WHEN 'sell' THEN -quantity ELSE 0 END) AS net_qty,
                   SUM(CASE WHEN side = 'buy' THEN 1 ELSE 0 END) AS buy_n,
                   COUNT(*) AS n
            FROM stock_trade_feed
            WHERE trader_type COLLATE NOCASE IN ({placeholders}) AND at >= ?
            GROUP BY trader_type, symbol
            """,  # noqa: S608 - placeholders only, no interpolated user input
            (*AI_PERSONA_TRADER_TYPES, since),
        ).fetchall()

    shares = _latest_outstanding_shares()
    by_persona: dict[str, dict] = {}
    by_symbol: dict[str, list] = {}
    for r in rows:
        os_shares = shares.get(r["symbol"])
        if not os_shares or r["net_qty"] is None:
            continue
        flow_pct = r["net_qty"] / os_shares * 100
        p = by_persona.setdefault(r["trader_type"], {"trader_type": r["trader_type"], "net_flow_pct": 0.0, "buy_n": 0, "n": 0})
        p["net_flow_pct"] += flow_pct
        p["buy_n"] += r["buy_n"]
        p["n"] += r["n"]
        by_symbol.setdefault(r["symbol"], []).append({"trader_type": r["trader_type"], "net_flow_pct": round(flow_pct, 4)})

    persona_list = [
        {
            "trader_type": p["trader_type"],
            "net_flow_pct": round(p["net_flow_pct"], 4),
            "buy_share": round(p["buy_n"] / p["n"], 4) if p["n"] else None,
            "n": p["n"],
        }
        for p in by_persona.values()
    ]
    persona_list.sort(key=lambda p: p["net_flow_pct"])
    for entries in by_symbol.values():
        entries.sort(key=lambda e: e["net_flow_pct"])

    return {
        "window_hours": PERSONA_NET_FLOW_WINDOW_HOURS,
        "since": since,
        "by_persona": persona_list,
        "by_symbol": by_symbol,
    }


def stock_trader_trades(trader_type: str) -> list[dict]:
    """All stock_trade_feed rows for one trader_type, oldest first --
    ordering matters, this feeds stats.stock_trader_net_activity's replay.
    Not paginated -- callers needing pagination should go through
    stock_trade_feed_page(trader_type=...) instead; this is for the full
    replay. Uses the trader_name COLLATE NOCASE index added alongside
    this function, since trader_type is queried on its own column here
    (not trader_name), which idx_stock_trade_feed_trader_type (issue #227)
    already covers."""
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT * FROM stock_trade_feed WHERE trader_type = ? COLLATE NOCASE ORDER BY at ASC, id ASC",
            (trader_type,),
        ).fetchall()
    return [dict(r) for r in rows]


def stock_trade_feed_earliest_at() -> str | None:
    """Earliest `at` across all of stock_trade_feed -- i.e. when stock
    trade collection began. Distinct from data_collection_start()'s
    snapshots-table answer, which is the crypto side's own collection
    start. Powers the AI trader pages' 'Net Activity Since' caveat."""
    with get_conn() as conn:
        row = conn.execute("SELECT MIN(at) AS m FROM stock_trade_feed").fetchone()
    return row["m"] if row else None


def stock_trade_feed_page(
    symbol: str | None,
    trader_type: str | None,
    page: int,
    limit: int,
    since: str | None = None,
    until: str | None = None,
    trader_class: str | None = None,
    total_min: float | None = None,
    total_max: float | None = None,
) -> tuple[list[dict], int]:
    """Paginated, filterable stock_trade_feed rows, newest first. `symbol`
    (optional, case-insensitive substring match against either `symbol` or
    `trader_name` -- issue #249 lets the feed's single symbol search box
    double as a player-name search, so this deliberately isn't an exact
    ticker match) and `trader_type` (optional, case-insensitive exact
    match) narrow the result; `since`/`until` (optional ISO8601 strings)
    narrow to `at >= since` / `at <= until` -- safe as plain string
    comparison since every `at` value is upstream's own ISO timestamp
    string, which sorts lexicographically same as chronologically. This
    only holds if `since`/`until` exactly match the stored `at` format
    (milliseconds and a literal trailing `Z`, e.g.
    `2026-08-10T07:35:42.534Z`) -- a differently-formatted ISO string will
    silently miss rows in that fractional second rather than erroring.
    `trader_class` ("player" or "ai", optional) narrows to real-player
    trades or AI-persona trades respectively, via the exact
    `PLAYER_TRADER_TYPES` membership above -- combinable with
    `trader_type` (e.g. trader_class="player" plus
    trader_type="short_open" narrows to just short-opens). `total_min`/
    `total_max` (optional, inclusive) narrow to `price * quantity >=
    total_min` / `price * quantity <= total_max` -- the total dollar value
    of the trade, not the per-share price (issue #258; originally filtered
    on per-share price alone per issue #246, which was a bug). Returns
    (rows, total_matching_rows) so the caller can paginate without a
    second round trip. `page`/`limit` must already be validated by the
    caller (page >= 1, limit within an allowed range)."""
    where, params = [], []
    if symbol is not None:
        where.append("(symbol LIKE ? COLLATE NOCASE OR trader_name LIKE ? COLLATE NOCASE)")
        like = f"%{symbol}%"
        params.extend([like, like])
    if trader_type is not None:
        where.append("trader_type = ? COLLATE NOCASE")
        params.append(trader_type)
    if trader_class in ("player", "ai"):
        placeholders = ",".join("?" for _ in PLAYER_TRADER_TYPES)
        negate = "NOT " if trader_class == "ai" else ""
        where.append(f"trader_type COLLATE NOCASE {negate}IN ({placeholders})")
        params.extend(PLAYER_TRADER_TYPES)
    if since is not None:
        where.append("at >= ?")
        params.append(since)
    if until is not None:
        where.append("at <= ?")
        params.append(until)
    if total_min is not None:
        where.append("price * quantity >= ?")
        params.append(total_min)
    if total_max is not None:
        where.append("price * quantity <= ?")
        params.append(total_max)
    where_sql = ("WHERE " + " AND ".join(where)) if where else ""

    offset = (page - 1) * limit
    with get_conn() as conn:
        total = conn.execute(
            f"SELECT COUNT(*) AS c FROM stock_trade_feed {where_sql}",  # noqa: S608 - no user input interpolated, only bound params
            params,
        ).fetchone()["c"]
        rows = conn.execute(
            f"SELECT * FROM stock_trade_feed {where_sql} ORDER BY at DESC, id DESC LIMIT ? OFFSET ?",  # noqa: S608
            params + [limit, offset],
        ).fetchall()
    return [dict(r) for r in rows], total


def store_gem_price_history(gem_type: str, point: dict):
    """Persist one point from a GET /gems/prices/history/{gemType}?range=1h
    response. Called by gem_poller.sweep_gem_price_history()."""
    with get_conn() as conn:
        conn.execute(
            """
            INSERT OR IGNORE INTO gem_price_history
            (gem_type, timestamp, price, high, low, reserve_cash, reserve_gems, volume)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                gem_type, point.get("timestamp"), point.get("price"), point.get("high"),
                point.get("low"), point.get("reserveCash"), point.get("reserveGems"),
                point.get("volume"),
            ),
        )


def latest_gem_prices() -> list[dict]:
    """Most recent gem_prices row per gem type. Backs GET /api/admin/gems."""
    with get_conn() as conn:
        rows = conn.execute(
            """
            SELECT gp.* FROM gem_prices gp
            JOIN (
                SELECT gem_type, MAX(fetched_at) AS m FROM gem_prices GROUP BY gem_type
            ) latest ON gp.gem_type = latest.gem_type AND gp.fetched_at = latest.m
            ORDER BY gp.gem_type
            """
        ).fetchall()
    return [dict(r) for r in rows]


# Gem structure is intentionally a bounded, stdlib-only live view. The
# offline analysis module is allowed to depend on pandas, but importing it
# here would add a production dependency and make every admin request pay its
# import cost. Four weeks is enough to make weekday summaries useful while
# keeping a request bounded on the 30-second sweep cadence.
GEM_STRUCTURE_LOOKBACK_DAYS = 28
GEM_STRUCTURE_MIN_OBSERVATIONS = 20
GEM_STRUCTURE_HOUR = timedelta(hours=1)
GEM_STRUCTURE_ANALYSIS_BUCKET = timedelta(minutes=5)


def _gem_structure_datetime(value):
    """Parse the ISO timestamps stored by gem sweeps as UTC datetimes."""
    if not value:
        return None
    text = str(value)
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        result = datetime.fromisoformat(text)
    except ValueError:
        return None
    if result.tzinfo is None:
        result = result.replace(tzinfo=timezone.utc)
    return result.astimezone(timezone.utc)


def _gem_number(value):
    """Return a finite float or JSON-safe None for malformed DB values."""
    if value is None:
        return None
    try:
        result = float(value)
    except (TypeError, ValueError):
        return None
    return result if math.isfinite(result) else None


def _gem_mean(values):
    values = [value for value in (_gem_number(v) for v in values) if value is not None]
    return statistics.fmean(values) if values else None


def _gem_std(values):
    values = [value for value in (_gem_number(v) for v in values) if value is not None]
    return statistics.stdev(values) if len(values) >= 2 else None


def _gem_percentile(values, percentile):
    values = sorted(value for value in (_gem_number(v) for v in values) if value is not None)
    if not values:
        return None
    if len(values) == 1:
        return values[0]
    position = (len(values) - 1) * percentile
    lower = math.floor(position)
    upper = math.ceil(position)
    if lower == upper:
        return values[lower]
    return values[lower] + (values[upper] - values[lower]) * (position - lower)


def _gem_correlation(left, right):
    pairs = [
        (a, b)
        for a, b in zip(left, right)
        if _gem_number(a) is not None and _gem_number(b) is not None
    ]
    if len(pairs) < 2:
        return None
    left_values = [a for a, _ in pairs]
    right_values = [b for _, b in pairs]
    left_mean = statistics.fmean(left_values)
    right_mean = statistics.fmean(right_values)
    numerator = sum((a - left_mean) * (b - right_mean) for a, b in pairs)
    left_sum = sum((a - left_mean) ** 2 for a in left_values)
    right_sum = sum((b - right_mean) ** 2 for b in right_values)
    denominator = math.sqrt(left_sum * right_sum)
    return numerator / denominator if denominator else None


def _gem_slope_per_day(rows, field):
    values = [
        (row["at"], _gem_number(row[field]))
        for row in rows
        if _gem_number(row[field]) is not None and row["at"] is not None
    ]
    if len(values) < 2:
        return None
    origin = values[0][0]
    x_values = [(at - origin).total_seconds() / 86400 for at, _ in values]
    y_values = [value for _, value in values]
    x_mean = statistics.fmean(x_values)
    y_mean = statistics.fmean(y_values)
    denominator = sum((x - x_mean) ** 2 for x in x_values)
    if denominator == 0:
        return None
    return sum((x - x_mean) * (y - y_mean) for x, y in zip(x_values, y_values)) / denominator


def _gem_gap_median(times):
    gaps = [
        (current - previous).total_seconds()
        for previous, current in zip(times, times[1:])
        if current > previous
    ]
    return statistics.median(gaps) if gaps else None


def _gem_row_for_structure(row):
    record = dict(row)
    record["at"] = _gem_structure_datetime(record.get("fetched_at"))
    premium = _gem_number(record.get("premium_percent"))
    if premium is None:
        current = _gem_number(record.get("current_price"))
        fair_value = _gem_number(record.get("fair_value"))
        if current is not None and fair_value:
            premium = (current / fair_value - 1) * 100
    record["premium_percent"] = premium
    record["current_price"] = _gem_number(record.get("current_price"))
    record["fair_value"] = _gem_number(record.get("fair_value"))
    record["effective_sell_price"] = _gem_number(record.get("effective_sell_price"))
    return record


def _gem_structure_rows(conn):
    latest = conn.execute(
        "SELECT MAX(datetime(fetched_at)) AS fetched_at FROM gem_prices"
    ).fetchone()["fetched_at"]
    latest_at = _gem_structure_datetime(latest)
    if latest_at is None:
        return {}

    cutoff = latest_at - timedelta(days=GEM_STRUCTURE_LOOKBACK_DAYS)
    rows = conn.execute(
        """
        SELECT gem_type, fetched_at, current_price, fair_value, premium_percent,
               effective_sell_price, condition
        FROM gem_prices
        WHERE datetime(fetched_at) >= datetime(?)
        ORDER BY datetime(fetched_at), gem_type
        """,
        (cutoff.isoformat(),),
    ).fetchall()
    grouped = {}
    for row in rows:
        if not row["gem_type"]:
            continue
        record = _gem_row_for_structure(row)
        if record["at"] is not None:
            grouped.setdefault(row["gem_type"], []).append(record)
    return grouped


def _gem_structure_analysis_rows(rows):
    """Keep the latest record in each five-minute UTC bucket.

    Premium volatility deliberately receives the native sweep rows so its
    trailing hour stays meaningful. The longer-horizon calculations use a
    bounded cadence instead: that keeps the endpoint inexpensive and avoids
    giving a noisy high-frequency slice disproportionate statistical weight.
    """
    buckets = {}
    for row in rows:
        at = row["at"]
        bucket = at.replace(second=0, microsecond=0) - timedelta(minutes=at.minute % 5)
        buckets[bucket] = row
    return [buckets[bucket] for bucket in sorted(buckets)]


def _gem_structure_premium(rows):
    premiums = [row["premium_percent"] for row in rows]
    persistence_pairs = [
        (previous, current)
        for previous, current in zip(premiums, premiums[1:])
        if previous is not None and current is not None
    ]
    persistence = _gem_correlation(
        [previous for previous, _ in persistence_pairs],
        [current for _, current in persistence_pairs],
    )
    observations = len([value for value in premiums if value is not None])
    span = rows[-1]["at"] - rows[0]["at"] if len(rows) >= 2 else timedelta(0)
    ready = len(persistence_pairs) >= GEM_STRUCTURE_MIN_OBSERVATIONS and span >= timedelta(weeks=4)
    # Half-life from the lag-1 autocorrelation, treated as an AR(1)
    # decay coefficient (persistence in (0, 1) means the premium mean-
    # reverts; persistence outside that range has no meaningful half-life
    # -- either it isn't decaying, or the "decay" would be oscillatory).
    half_life_hours = None
    if persistence is not None and 0 < persistence < 1:
        bucket_hours = GEM_STRUCTURE_ANALYSIS_BUCKET.total_seconds() / 3600
        half_life_hours = math.log(0.5) / math.log(persistence) * bucket_hours
    return {
        "current_pct": premiums[-1] if premiums else None,
        "mean_pct": _gem_mean(premiums),
        "persistence": persistence,
        "half_life_hours": half_life_hours if ready else None,
        "observations": observations,
        "ready": ready,
    }


def _gem_structure_volatility(rows):
    latest_at = rows[-1]["at"] if rows else None
    values = [
        row["premium_percent"]
        for row in rows
        if latest_at is not None
        and latest_at - GEM_STRUCTURE_HOUR <= row["at"] <= latest_at
        and row["premium_percent"] is not None
    ]
    timestamps = [
        row["at"] for row in rows
        if latest_at is not None
        and latest_at - GEM_STRUCTURE_HOUR <= row["at"] <= latest_at
        and row["premium_percent"] is not None
    ]
    span = latest_at - min(timestamps) if timestamps else timedelta(0)
    return {
        "one_hour_std_pct": _gem_std(values),
        "observations": len(values),
        "ready": len(values) >= 2 and span >= GEM_STRUCTURE_HOUR,
    }


def _gem_structure_exit_cost(rows):
    costs = []
    for row in rows:
        current = row["current_price"]
        sell = row["effective_sell_price"]
        if current is not None and current != 0 and sell is not None:
            costs.append((current - sell) / current * 100)
    return {
        "current_pct": costs[-1] if costs else None,
        "mean_pct": _gem_mean(costs),
        "p95_pct": _gem_percentile(costs, 0.95),
        "observations": len(costs),
        "ready": bool(costs),
    }


def _gem_structure_drift(rows):
    paired = [
        row for row in rows
        if row["current_price"] is not None and row["fair_value"] is not None
    ]
    deviations = [
        (row["current_price"] / row["fair_value"] - 1) * 100
        for row in paired
        if row["fair_value"] != 0
    ]
    span = paired[-1]["at"] - paired[0]["at"] if len(paired) >= 2 else timedelta(0)
    return {
        "fair_value_per_day": _gem_slope_per_day(paired, "fair_value"),
        "current_price_per_day": _gem_slope_per_day(paired, "current_price"),
        "deviation_rmse_pct": (
            math.sqrt(statistics.fmean(value * value for value in deviations))
            if deviations else None
        ),
        "observations": len(paired),
        "ready": len(paired) >= GEM_STRUCTURE_MIN_OBSERVATIONS and span >= timedelta(weeks=4),
    }


def _gem_structure_condition(rows):
    current = rows[-1].get("condition") if rows else None
    transitions = {}
    observations = 0
    previous = None
    for row in rows:
        condition = row.get("condition")
        if condition is None:
            previous = None
            continue
        observations += 1
        if previous is not None and condition != previous:
            key = (previous, condition)
            transition = transitions.setdefault(key, {
                "from": previous, "to": condition, "count": 0,
                "last_at": row["fetched_at"],
            })
            transition["count"] += 1
            transition["last_at"] = row["fetched_at"]
        previous = condition
    return {
        "current": current,
        "transitions": [transitions[key] for key in sorted(transitions)],
        "observations": observations,
        "ready": current is not None and observations >= 2 and len({row.get("condition") for row in rows if row.get("condition")}) >= 2,
        "variation_observed": len({row.get("condition") for row in rows if row.get("condition")}) >= 2,
    }


def _gem_structure_weekday(rows):
    daily = {}
    for row in rows:
        if row["current_price"] is not None:
            daily[row["at"].date()] = row
    daily_rows = [daily[day] for day in sorted(daily)]
    returns = []
    for previous, current in zip(daily_rows, daily_rows[1:]):
        if (current["at"].date() - previous["at"].date()).days != 1:
            continue
        if previous["current_price"] and abs(previous["current_price"]) >= stats.DUST_PRICE_FLOOR:
            returns.append((current["at"], (current["current_price"] / previous["current_price"] - 1) * 100))
    grouped = {}
    for at, value in returns:
        weekday_num = at.weekday()
        grouped.setdefault(weekday_num, []).append(value)
    result = []
    for weekday_num in sorted(grouped):
        values = grouped[weekday_num]
        result.append({
            "weekday_num": weekday_num,
            "weekday": ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")[weekday_num],
            "observations": len(values),
            "mean_return_pct": _gem_mean(values),
            "median_return_pct": _gem_percentile(values, 0.5),
            "return_std_pct": _gem_std(values),
        })
    span = daily_rows[-1]["at"] - daily_rows[0]["at"] if len(daily_rows) >= 2 else timedelta(0)
    weekday_counts = {row["weekday_num"]: row["observations"] for row in result}
    ready = span >= timedelta(weeks=4) and all(weekday_counts.get(day, 0) >= 3 for day in range(7))
    return result, len(returns), ready


def _gem_structure_correlation(grouped):
    gem_types = sorted(grouped)
    if len(gem_types) < 2:
        return {"observations": 0, "ready": False, "pairs": []}

    by_timestamp = {}
    for gem_type in gem_types:
        for row in grouped[gem_type]:
            if row["current_price"] is not None:
                by_timestamp.setdefault(row["at"], {})[gem_type] = row["current_price"]
    complete = [
        (at, points) for at, points in sorted(by_timestamp.items())
        if set(points) == set(gem_types)
    ]
    median_gap = _gem_gap_median([at for at, _ in complete])
    returns = []
    for (previous_at, previous), (current_at, current) in zip(complete, complete[1:]):
        gap = (current_at - previous_at).total_seconds()
        if median_gap and gap > median_gap * 3:
            continue
        if any(abs(previous[gem_type]) < stats.DUST_PRICE_FLOOR for gem_type in gem_types):
            continue
        returns.append({
            gem_type: current[gem_type] / previous[gem_type] - 1
            for gem_type in gem_types
        })

    pairs = []
    for index, left in enumerate(gem_types):
        for right in gem_types[index + 1:]:
            pairs.append({
                "left": left,
                "right": right,
                "value": _gem_correlation(
                    [row[left] for row in returns],
                    [row[right] for row in returns],
                ),
                "observations": len(returns),
            })
    return {
        "observations": len(returns),
        "ready": len(returns) >= GEM_STRUCTURE_MIN_OBSERVATIONS and (
            max((row["at"] for rows in grouped.values() for row in rows), default=None)
            - min((row["at"] for rows in grouped.values() for row in rows), default=None)
            >= timedelta(weeks=4)
        ) if returns else False,
        "pairs": pairs,
    }


def gem_market_structure() -> dict:
    """Return bounded, aggregate gem-market metrics for the admin UI.

    This deliberately reads only ``gem_prices``. It mirrors the offline
    analysis gap rule: returns are aligned on timestamps reported by every
    gem, then any return spanning more than three times the median observed
    gap is excluded. No raw time series leaves the database layer.
    """
    with get_conn() as conn:
        grouped = _gem_structure_rows(conn)
    analysis_grouped = {
        gem_type: _gem_structure_analysis_rows(rows)
        for gem_type, rows in grouped.items()
    }

    gems = []
    for gem_type in sorted(analysis_grouped):
        rows = analysis_grouped[gem_type]
        weekday, _weekday_observations, weekday_ready = _gem_structure_weekday(rows)
        gems.append({
            "gem_type": gem_type,
            "premium": _gem_structure_premium(rows),
            "premium_volatility": _gem_structure_volatility(grouped[gem_type]),
            "exit_cost": _gem_structure_exit_cost(rows),
            "drift": _gem_structure_drift(rows),
            "condition": _gem_structure_condition(rows),
            "weekday": weekday,
            "weekday_ready": weekday_ready,
        })
    return {"gems": gems, "correlation": _gem_structure_correlation(analysis_grouped)}


GEM_RESERVE_IDENTITY_MIN_OBSERVATIONS = 20


def gem_reserve_ratio_identity() -> dict:
    """Validate the reserve-pool AMM identity price ~= reserve_cash /
    reserve_gems against gem_price_history's deep backfill (idea #1,
    the internal design notes).
    Unlike gem_market_structure(), this deliberately reads
    gem_price_history (the deep-backfilled table, up to months of
    history) rather than gem_prices (the live sweep table, only as deep
    as the current process has been running since its last restart) --
    gem_price_history carries reserve_cash/reserve_gems alongside price
    for every backfilled point, so it's the only table with enough span
    to make this check meaningful today. Returns the residual (percent
    gap between the observed price and the reserve ratio) distribution
    per gem type -- a small, stable residual supports treating the pool
    as a straightforward reserve-ratio AMM; a large or drifting one would
    mean price incorporates something the reserve columns don't capture
    (e.g. a fee or an additional pool)."""
    with get_conn() as conn:
        rows = conn.execute(
            """
            SELECT gem_type, timestamp, price, reserve_cash, reserve_gems
            FROM gem_price_history
            WHERE price IS NOT NULL AND reserve_cash IS NOT NULL AND reserve_gems IS NOT NULL
            ORDER BY gem_type, timestamp
            """
        ).fetchall()

    grouped: dict[str, list] = {}
    for row in rows:
        grouped.setdefault(row["gem_type"], []).append(row)

    gems = []
    for gem_type in sorted(grouped):
        residuals = []
        times = []
        for row in grouped[gem_type]:
            price = _gem_number(row["price"])
            reserve_cash = _gem_number(row["reserve_cash"])
            reserve_gems = _gem_number(row["reserve_gems"])
            if price is None or reserve_cash is None or not reserve_gems or price < stats.DUST_PRICE_FLOOR:
                continue
            implied = reserve_cash / reserve_gems
            residuals.append((implied / price - 1) * 100)
            times.append(row["timestamp"])
        span = None
        if len(times) >= 2:
            start, end = _gem_structure_datetime(times[0]), _gem_structure_datetime(times[-1])
            span = (end - start) if start and end else None
        gems.append({
            "gem_type": gem_type,
            "residual_mean_pct": _gem_mean(residuals),
            "residual_std_pct": _gem_std(residuals),
            "residual_max_abs_pct": max((abs(value) for value in residuals), default=None),
            "observations": len(residuals),
            "span_days": span.total_seconds() / 86400 if span else None,
            "ready": len(residuals) >= GEM_RESERVE_IDENTITY_MIN_OBSERVATIONS,
        })
    return {"gems": gems}


GEM_STOCK_LEAD_LAG_BUCKET_MINUTES = 5
GEM_STOCK_LEAD_LAG_MAX_LAG_BUCKETS = 6
GEM_STOCK_LEAD_LAG_MIN_OBSERVATIONS = 20


def gem_stock_sector_correlation() -> dict:
    """Cross-market lead-lag check: does the `gem_mining` stock sector
    lead, lag, or track the real gem economy (idea #23,
    the internal design notes)? Both
    stock_prices and gem_prices are live-sweep-only tables (not the deep
    backfill tables, which don't carry a comparable field for one of the
    two sides), so this is gated on however much aligned live history has
    accumulated -- per the source doc's resume checklist, a few days of
    aligned data is not meaningful; `ready` requires 4+ weeks aligned,
    same gate as gem_market_structure's cross-gem correlation. A positive
    `best_lag_buckets` means the stock sector leads the gem by that many
    5-minute buckets; negative means the gem leads the sector."""
    with get_conn() as conn:
        gem_rows = conn.execute(
            "SELECT gem_type, fetched_at, current_price FROM gem_prices WHERE current_price IS NOT NULL ORDER BY fetched_at"
        ).fetchall()
        stock_rows = conn.execute(
            "SELECT fetched_at, price FROM stock_prices WHERE sector = 'gem_mining' AND price IS NOT NULL ORDER BY fetched_at"
        ).fetchall()

    def bucket_of(value):
        at = _gem_structure_datetime(value)
        if at is None:
            return None
        return at.replace(minute=at.minute - at.minute % GEM_STOCK_LEAD_LAG_BUCKET_MINUTES, second=0, microsecond=0)

    gem_buckets: dict[str, dict] = {}
    for row in gem_rows:
        bucket = bucket_of(row["fetched_at"])
        if bucket is not None:
            gem_buckets.setdefault(row["gem_type"], {})[bucket] = _gem_number(row["current_price"])

    sector_sum: dict = {}
    sector_count: dict = {}
    for row in stock_rows:
        bucket = bucket_of(row["fetched_at"])
        price = _gem_number(row["price"])
        if bucket is None or price is None:
            continue
        sector_sum[bucket] = sector_sum.get(bucket, 0.0) + price
        sector_count[bucket] = sector_count.get(bucket, 0) + 1
    sector_avg = {bucket: sector_sum[bucket] / sector_count[bucket] for bucket in sector_sum}

    gems = []
    for gem_type in sorted(gem_buckets):
        common = sorted(set(gem_buckets[gem_type]) & set(sector_avg))
        gem_series = [gem_buckets[gem_type][bucket] for bucket in common]
        sector_series = [sector_avg[bucket] for bucket in common]
        lag_correlations = {}
        for lag in range(-GEM_STOCK_LEAD_LAG_MAX_LAG_BUCKETS, GEM_STOCK_LEAD_LAG_MAX_LAG_BUCKETS + 1):
            if lag == 0:
                left, right = gem_series, sector_series
            elif lag > 0:
                left, right = gem_series[lag:], sector_series[:-lag]
            else:
                left, right = gem_series[:lag], sector_series[-lag:]
            lag_correlations[lag] = _gem_correlation(left, right)
        best_lag, best_corr = 0, lag_correlations.get(0)
        for lag, corr in lag_correlations.items():
            if corr is not None and (best_corr is None or abs(corr) > abs(best_corr)):
                best_lag, best_corr = lag, corr
        span = (common[-1] - common[0]) if len(common) >= 2 else None
        gems.append({
            "gem_type": gem_type,
            "lag0_correlation": lag_correlations.get(0),
            "best_lag_buckets": best_lag,
            "best_lag_correlation": best_corr,
            "bucket_minutes": GEM_STOCK_LEAD_LAG_BUCKET_MINUTES,
            "observations": len(common),
            "ready": len(common) >= GEM_STOCK_LEAD_LAG_MIN_OBSERVATIONS and span is not None and span >= timedelta(weeks=4),
        })
    return {"gems": gems}


def gem_index_history() -> list[dict]:
    """Aggregate series behind the Gem Market dashboard's hero: an
    equal-weighted price_index (base 100, see price_index_for below) is
    now the hero series/value -- total_reserve_cash is kept alongside for
    the HIGH/LOW/24H VOL stat row and other pool-size consumers, but is no
    longer the headline metric since reserve_cash growth tracks AMM pool
    deposits on both sides (both reserve_cash and reserve_gems grow
    together) more than it tracks actual price appreciation -- confirmed
    against prod 2026-08-18, see gem_reserve_ratio_identity's docstring
    for the AMM identity this relies on. All 3 gem types share one
    `fetched_at` per sweep cycle (sweep_gem_prices() computes it once per
    call, same as stocks), so grouping gem_prices by fetched_at gives one
    row per sweep with no per-gem join needed, same shape as
    stock_index_history(). Deep history is reconstructed from
    gem_price_history: the terminal fetches each gem independently, so
    timestamps are aligned to the minute and incomplete buckets are dropped
    rather than silently understating the total. Unlike stock_price_history
    (a backfill-only table), sweep_gem_prices() writes every live sweep into
    gem_price_history too (see its docstring), so the backfill scan below is
    cut off at the earliest gem_prices timestamp -- otherwise ongoing sweeps
    would be double-counted as both a backfill bucket and an ongoing row.
    Downsampled via _downsample_points like stock_index_history, since
    gem_price_history now grows at GEM_SWEEP_SECONDS cadence same as
    stock_prices."""
    with get_conn() as conn:
        current_gem_types = {
            r["gem_type"]
            for r in conn.execute(
                """
                SELECT DISTINCT gem_type FROM gem_prices
                WHERE gem_type IS NOT NULL
                """
            ).fetchall()
        }
        history_gem_types = {
            r["gem_type"]
            for r in conn.execute(
                """
                SELECT DISTINCT gem_type FROM gem_price_history
                WHERE gem_type IS NOT NULL
                """
            ).fetchall()
        }
        gem_types = current_gem_types or history_gem_types

        live_cutoff = conn.execute(
            "SELECT substr(MIN(fetched_at), 1, 16) AS bucket FROM gem_prices"
        ).fetchone()["bucket"] or "9999"

        backfill_raw = conn.execute(
            """
            SELECT substr(timestamp, 1, 16) AS bucket, gem_type,
                   reserve_cash, volume, price
            FROM gem_price_history
            WHERE reserve_cash IS NOT NULL AND substr(timestamp, 1, 16) < ?
            ORDER BY bucket
            """,
            (live_cutoff,),
        ).fetchall()

        ongoing_raw = conn.execute(
            """
            SELECT fetched_at, gem_type, reserve_cash, volume_today, current_price
            FROM gem_prices
            ORDER BY fetched_at
            """
        ).fetchall()

    buckets: dict[str, dict[str, dict]] = {}
    for row in backfill_raw:
        buckets.setdefault(row["bucket"], {})[row["gem_type"]] = dict(row)

    # Equal-weighted price index (base 100 at the earliest complete bucket),
    # not a reserve-cash sum: reserve_cash tracks pool *size* (deposits on
    # both sides of the AMM), which grows even when price barely moves --
    # confirmed against prod 2026-08-18, reserve_cash rose ~5% in a week
    # while implied price moved <1%. An investor asking "is this market up"
    # wants price, not pool depth. Every gem type's price is normalized to
    # its own value at the first complete bucket so Diamond's much larger
    # unit price doesn't dominate a raw sum, same idea as a market index.
    base_prices: dict[str, float] = {}

    def price_index_for(points: dict[str, dict], price_field: str) -> float | None:
        prices = {gem_type: points[gem_type][price_field] for gem_type in gem_types}
        if any(price is None or price <= 0 for price in prices.values()):
            return None
        if not base_prices:
            base_prices.update(prices)
        return 100 * sum(prices[gem_type] / base_prices[gem_type] for gem_type in gem_types) / len(gem_types)

    backfill_points = []
    for bucket, points in sorted(buckets.items()):
        if not gem_types or points.keys() != gem_types:
            continue
        volumes = [point["volume"] for point in points.values() if point["volume"] is not None]
        backfill_points.append({
            # Keep reconstructed UTC buckets explicitly timezone-qualified.
            # Live rows include an offset; leaving this as a naive ISO string
            # makes browsers interpret the backfill segment in local time.
            "fetched_at": f"{bucket}:00Z",
            "total_reserve_cash": sum(point["reserve_cash"] for point in points.values()),
            "total_volume_today": sum(volumes) if volumes else None,
            "price_index": price_index_for(points, "price"),
        })

    ongoing_buckets: dict[str, dict[str, dict]] = {}
    for row in ongoing_raw:
        ongoing_buckets.setdefault(row["fetched_at"], {})[row["gem_type"]] = dict(row)

    ongoing_points = []
    for fetched_at, points in sorted(ongoing_buckets.items()):
        # A sweep that only stored a subset of gem types (upstream returned
        # a partial /gems/prices payload -- has happened before, see
        # overview's silently-dropped-sections history) must be skipped
        # rather than summed: a partial SUM understates the true total and
        # shows as a fake single-point crash that compresses the whole
        # chart's y-axis.
        if not gem_types or points.keys() != gem_types:
            continue
        volumes = [point["volume_today"] for point in points.values() if point["volume_today"] is not None]
        ongoing_points.append({
            "fetched_at": fetched_at,
            "total_reserve_cash": sum(point["reserve_cash"] for point in points.values()),
            "total_volume_today": sum(volumes) if volumes else None,
            "price_index": price_index_for(points, "current_price"),
        })

    combined = backfill_points + ongoing_points
    return _downsample_points(combined, "fetched_at")


def latest_gem_price_for(gem_type: str) -> dict | None:
    """Single most recent gem_prices row for one gem type, or None if
    that gem type has never been polled. Backs GET /api/admin/gems/<gem_type>,
    including its 404-on-unknown-type behavior."""
    with get_conn() as conn:
        row = conn.execute(
            "SELECT * FROM gem_prices WHERE gem_type = ? ORDER BY fetched_at DESC LIMIT 1",
            (gem_type,),
        ).fetchone()
    return dict(row) if row else None


def gem_price_history_for(gem_type: str) -> list[dict]:
    """Full stored history for one gem type, oldest first. Unlike
    stock_price_history_for, no UNION is needed -- gem_price_history is
    the only source, continuously topped up by
    gem_poller.sweep_gem_price_history()'s recurring re-poll of the
    upstream 1h rolling window -- widened from the original range=all
    design after range=all/6h/8h/12h/24h were all found frozen/stale
    upstream on 2026-08-11, only range=1h still live (INSERT OR IGNORE
    dedup, old rows never deleted -- see
    the internal design notes)."""
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT * FROM gem_price_history WHERE gem_type = ? ORDER BY timestamp",
            (gem_type,),
        ).fetchall()
    return [dict(r) for r in rows]


GEM_PREMIUM_CHANGE_THRESHOLD = 5.0
GEM_EXIT_COST_CHANGE_THRESHOLD = 0.10
GEM_RESERVE_CHANGE_THRESHOLD = 0.15


def gem_event_history_for(gem_type: str) -> list[dict]:
    """Return threshold-crossing events derived from consecutive gem snapshots."""
    with get_conn() as conn:
        rows = conn.execute(
            """
            SELECT fetched_at, condition, premium_percent, effective_sell_price,
                   reserve_cash, reserve_gems
            FROM gem_prices
            WHERE gem_type = ?
            ORDER BY fetched_at
            """,
            (gem_type,),
        ).fetchall()

    events = []
    previous = None
    for row in rows:
        current = dict(row)
        if previous is not None:
            fetched_at = current["fetched_at"]
            if fetched_at is not None:
                condition_before = previous["condition"]
                condition_after = current["condition"]
                if condition_before != condition_after:
                    events.append({
                        "kind": "condition", "fetched_at": fetched_at,
                        "from": condition_before or "Unknown", "to": condition_after or "Unknown",
                    })

                premium_before = previous["premium_percent"]
                premium_after = current["premium_percent"]
                if premium_before is not None and premium_after is not None and abs(premium_after - premium_before) >= GEM_PREMIUM_CHANGE_THRESHOLD:
                    events.append({
                        "kind": "gem-premium", "fetched_at": fetched_at,
                        "from": premium_before, "to": premium_after,
                    })

                exit_before = previous["effective_sell_price"]
                exit_after = current["effective_sell_price"]
                if exit_before is not None and exit_before != 0 and exit_after is not None and abs(exit_after - exit_before) / exit_before >= GEM_EXIT_COST_CHANGE_THRESHOLD:
                    events.append({
                        "kind": "gem-exit-cost", "fetched_at": fetched_at,
                        "from": exit_before, "to": exit_after,
                    })

                for field in ("reserve_cash", "reserve_gems"):
                    reserve_before = previous[field]
                    reserve_after = current[field]
                    if reserve_before is not None and reserve_before != 0 and reserve_after is not None and abs(reserve_after - reserve_before) / reserve_before >= GEM_RESERVE_CHANGE_THRESHOLD:
                        events.append({
                            "kind": "gem-reserve", "fetched_at": fetched_at, "field": field,
                            "from": reserve_before, "to": reserve_after,
                        })
        previous = current
    return events


def latest_stock_prices() -> list[dict]:
    """Most recent stock_prices row per symbol -- every ticker GET /prices
    has ever reported, unscoped (mirrors latest_token_detail()'s unscoped
    call from admin_tracking()). Backs GET /api/admin/stocks."""
    with get_conn() as conn:
        rows = conn.execute(
            """
            SELECT sp.* FROM stock_prices sp
            JOIN (
                SELECT symbol, MAX(fetched_at) AS m FROM stock_prices GROUP BY symbol
            ) latest ON sp.symbol = latest.symbol AND sp.fetched_at = latest.m
            ORDER BY sp.symbol
            """
        ).fetchall()
    return [dict(r) for r in rows]


def latest_stock_price_for(symbol: str) -> dict | None:
    """Single most recent stock_prices row for one symbol, or None if
    that symbol has never been polled. Backs GET /api/admin/stocks/<symbol>,
    including its 404-on-unknown-symbol behavior."""
    with get_conn() as conn:
        row = conn.execute(
            "SELECT * FROM stock_prices WHERE symbol = ? ORDER BY fetched_at DESC LIMIT 1",
            (symbol,),
        ).fetchone()
    return dict(row) if row else None


def stock_price_history_for(symbol: str) -> list[dict]:
    """Full history for one symbol: stock_price_history's backfilled rows
    (deep, frozen at backfill time) merged with stock_prices' own
    ongoing snapshots (shallow so far, but live), mapped into the same
    {timestamp, price, high, low, volume} shape (high/low <- day_high/
    day_low -- that day's cumulative high/low as of that poll, not a
    true OHLC candle for the interval; an accepted approximation -- see
    the internal design notes).

    stock_prices is polled every STOCK_SWEEP_SECONDS with no value-based
    dedup (its natural key includes fetched_at, which is always new), so
    like every other per-entity history query in this file this must go
    through _history_with_downsampled_tail rather than returning the raw
    table -- see that function's docstring for the incident history this
    repeats if skipped. Because this is a merge of two differently-shaped
    tables (not a single-table query _history_with_downsampled_tail can
    take directly), the downsampling is applied to each source
    independently (recent-window-full-resolution + older-downsampled) and
    the two already-downsampled results are merged and re-sorted, rather
    than downsampling an already-merged raw UNION.

    No range filtering beyond that: the frontend does client-side
    timeframe filtering (filterByTimeframe), same as TokenDetail already
    does."""
    with get_conn() as conn:
        backfill_rows = _history_with_downsampled_tail(
            conn, "stock_price_history", "timestamp",
            "timestamp, price, high, low, volume",
            "WHERE symbol = ?", (symbol,),
        )
        # No column aliasing here (unlike the shape this function returns) --
        # _downsampled's CTE re-uses select_cols verbatim in its outer SELECT/
        # ORDER BY, so an "AS" alias breaks it (the CTE only exposes the
        # aliased name, not the original column _downsampled still expects
        # for ORDER BY {time_col}). Select stock_prices' raw columns and
        # remap to the shared {timestamp, price, high, low, volume} shape
        # afterward instead.
        ongoing_raw = _history_with_downsampled_tail(
            conn, "stock_prices", "fetched_at",
            "fetched_at, price, day_high, day_low, volume",
            "WHERE symbol = ?", (symbol,),
        )
    ongoing_rows = [
        {
            "timestamp": r["fetched_at"],
            "price": r["price"],
            "high": r["day_high"],
            "low": r["day_low"],
            "volume": r["volume"],
        }
        for r in ongoing_raw
    ]
    return sorted(backfill_rows + ongoing_rows, key=lambda r: r["timestamp"])


def _downsample_points(rows: list[dict], time_key: str, recent_days: int = 7, max_older_points: int = 2000, max_recent_points: int = 2000) -> list[dict]:
    """Python-level counterpart to `_history_with_downsampled_tail` for a
    result that's already a plain ordered list (e.g. from a GROUP BY
    aggregate), not a literal table `_downsampled`'s SQL can point at.
    Same two-tier shape: full resolution for the most recent
    `recent_days` (itself capped at `max_recent_points`), evenly strided
    down to at most `max_older_points` for anything older. `rows` must
    already be ordered by `time_key` ascending -- this function does not
    re-sort."""
    if not rows:
        return []

    from datetime import datetime, timedelta, timezone

    cutoff = (datetime.now(timezone.utc) - timedelta(days=recent_days)).isoformat(timespec="milliseconds").replace("+00:00", "Z")

    older = [r for r in rows if r[time_key] < cutoff]
    recent = [r for r in rows if r[time_key] >= cutoff]

    def stride_to(points: list[dict], max_points: int) -> list[dict]:
        if len(points) <= max_points or max_points <= 0:
            return points
        stride = len(points) / max_points
        return [points[int(i * stride)] for i in range(max_points)]

    return stride_to(older, max_older_points) + stride_to(recent, max_recent_points)


# The 21 original game stocks (GET /prices `stocks`, checked 2026-12-09). The
# market index, total market cap, top-3 concentration and breadth use ONLY
# these: company stocks listed later (2.8 IPOs) are excluded and get their own
# tracking, and an extra symbol never makes a sweep look incomplete. A member
# delisted per detect_stock_index_delistings() leaves the index after its last
# price (stock_index_members() is the live set).
STOCK_INDEX_SYMBOLS = frozenset({
    "AMBR", "AUCT", "CRPT", "HOUS", "DBAY", "DMND", "DUST", "GEMX", "GLSS", "GOLD", "MUZO",
    "NEWZ", "OBSD", "PAWN", "SAFR", "SHFT", "SLVR", "SOCA", "SYNX", "VNTR", "WNST",
})
STOCK_DELIST_AFTER = timedelta(hours=24)


def stock_index_delistings() -> dict[str, dict]:
    """{symbol: {last_seen_at, detected_at}} for every delisted index member."""
    with get_conn() as conn:
        return {r["symbol"]: dict(r) for r in conn.execute("SELECT * FROM stock_index_delistings").fetchall()}


def stock_index_members() -> frozenset:
    """STOCK_INDEX_SYMBOLS minus delisted members: what the index covers now."""
    return STOCK_INDEX_SYMBOLS - stock_index_delistings().keys()


def detect_stock_index_delistings(sweep_at: str) -> tuple[list[dict], list[dict]]:
    """Run after each successful /prices sweep at `sweep_at`. An index member
    whose last stock_prices row is 24h+ older than this sweep (absent from
    every sweep since) is recorded as delisted as of that last row. A
    delisted member seen again is reported back but NOT re-added. A member
    never seen at all is left alone. Returns (new delistings, reappeared),
    each [{symbol, last_seen_at}]; one indexed MAX per member."""
    now = datetime.fromisoformat(sweep_at.replace("Z", "+00:00"))
    delisted = stock_index_delistings()
    new, back = [], []
    with get_conn() as conn:
        lasts = {
            symbol: conn.execute(
                "SELECT MAX(fetched_at) AS m FROM stock_prices WHERE symbol = ?", (symbol,)
            ).fetchone()["m"]
            for symbol in sorted(STOCK_INDEX_SYMBOLS)
        }
        # The member seen most recently stands in for "a sweep happened": the absence must be
        # OBSERVED across 24h of sweeps, so a stock merely missing from the first sweep after a
        # 24h+ outage of our own isn't dropped. Indexed (symbol, fetched_at) reads only.
        ref = max((s for s, m in lasts.items() if m), key=lambda s: lasts[s], default=None)
        for symbol, last in lasts.items():
            if last is None:
                continue
            if symbol in delisted:
                if last > delisted[symbol]["last_seen_at"]:
                    back.append({"symbol": symbol, "last_seen_at": delisted[symbol]["last_seen_at"]})
                continue
            if now - datetime.fromisoformat(last.replace("Z", "+00:00")) < STOCK_DELIST_AFTER:
                continue
            first_after = conn.execute(
                "SELECT MIN(fetched_at) AS m FROM stock_prices WHERE symbol = ? AND fetched_at > ?", (ref, last)
            ).fetchone()["m"]
            if first_after and now - datetime.fromisoformat(first_after.replace("Z", "+00:00")) >= STOCK_DELIST_AFTER:
                conn.execute(
                    "INSERT OR IGNORE INTO stock_index_delistings (symbol, last_seen_at, detected_at) VALUES (?, ?, ?)",
                    (symbol, last, sweep_at),
                )
                new.append({"symbol": symbol, "last_seen_at": last})
    return new, back


def stock_index_history() -> list[dict]:
    """Aggregate market-cap-over-time series behind the Stock dashboard's
    hero + chart. All tickers share one `fetched_at` per sweep cycle
    (sweep_stock_prices() computes it once per call), so grouping
    stock_prices by fetched_at gives one row per complete sweep. Incomplete
    groups are ignored because recovered/partial rows can otherwise create
    false market-cap dips.

    stock_price_history (the ~5-month backfill table) has no market_cap
    column -- upstream's own history endpoint never returned one -- but
    outstanding_shares is confirmed constant per symbol in every
    stock_prices row ever observed (checked directly against prod,
    2026-08-12), so `price * current outstanding_shares` is a reasonable
    reconstruction of historical market cap. That reconstructed series is
    prepended ahead of the live stock_prices-sourced series below. See
    the internal design notes.
    for the original accepted-limitation note this backfill supersedes.

    Backfill rows aren't synced across symbols the way stock_prices is
    (each symbol's history was fetched independently, timestamps differ
    by milliseconds -- exact-timestamp grouping finds zero shared rows
    across all 21 symbols). Bucketing by minute (substr to 16 chars)
    instead cleanly aligns ~98% of buckets across all symbols (confirmed
    against prod); a bucket missing any symbol is dropped rather than
    silently understating market cap. avg_change_percent has no backfill
    equivalent (change_percent isn't in stock_price_history either), so
    reconstructed points carry it as None -- the frontend already treats
    that field as nullable.

    Downsampled via _downsample_points -- stock_prices grows at
    STOCK_SWEEP_SECONDS cadence with no value-dedup, the same unbounded-
    growth shape this project has already had to retrofit downsampling
    onto twice.

    Only STOCK_INDEX_SYMBOLS count, in every part of this series. A delisted
    member (stock_index_delistings) counts up to and including its
    last_seen_at sweep and is neither expected nor summed after it."""
    index_symbols = tuple(sorted(STOCK_INDEX_SYMBOLS))
    index_ph = ",".join("?" for _ in index_symbols)
    with get_conn() as conn:
        latest_stock_rows = [r for r in conn.execute(
            """
            SELECT sp.symbol, sp.outstanding_shares FROM stock_prices sp
            JOIN (
                SELECT symbol, MAX(fetched_at) AS m FROM stock_prices GROUP BY symbol
            ) latest ON sp.symbol = latest.symbol AND sp.fetched_at = latest.m
            """
        ).fetchall() if r["symbol"] in STOCK_INDEX_SYMBOLS]
        expected_symbol_count = len(latest_stock_rows)
        shares = {
            r["symbol"]: r["outstanding_shares"]
            for r in latest_stock_rows
            if r["outstanding_shares"] is not None
        }

        backfill_raw = conn.execute(
            "SELECT substr(timestamp, 1, 16) AS bucket, symbol, price FROM stock_price_history ORDER BY bucket"
        ).fetchall()

        ongoing_rows = conn.execute(
            f"""
            SELECT fetched_at, SUM(market_cap) AS total_market_cap, AVG(change_percent) AS avg_change_percent
            FROM stock_prices sp
            WHERE +symbol IN ({index_ph})   -- unary +: a scan beats ~21 index walks here (~3x faster)
              AND NOT EXISTS (SELECT 1 FROM stock_index_delistings d
                              WHERE d.symbol = sp.symbol AND sp.fetched_at > d.last_seen_at)
            GROUP BY fetched_at
            HAVING COUNT(DISTINCT symbol) = ? - (SELECT COUNT(*) FROM stock_index_delistings d
                                                 WHERE d.last_seen_at < sp.fetched_at)
               AND COUNT(market_cap) = ? - (SELECT COUNT(*) FROM stock_index_delistings d
                                            WHERE d.last_seen_at < sp.fetched_at)
            ORDER BY fetched_at
            """,  # noqa: S608 - placeholders only, no interpolated user input
            (*index_symbols, expected_symbol_count, expected_symbol_count),
        ).fetchall()

    buckets: dict[str, dict[str, float]] = {}
    for r in backfill_raw:
        if r["symbol"] not in STOCK_INDEX_SYMBOLS:
            continue
        buckets.setdefault(r["bucket"], {})[r["symbol"]] = r["price"]

    backfill_points = [
        {
            # Keep reconstructed UTC buckets explicitly timezone-qualified.
            # Live rows include an offset; a naive value is parsed as local
            # time by the stock overview browser chart.
            "fetched_at": f"{bucket}:00Z",
            "total_market_cap": sum(price * shares[symbol] for symbol, price in prices.items()),
            "avg_change_percent": None,
        }
        for bucket, prices in sorted(buckets.items())
        if prices.keys() == shares.keys()
    ]

    for point in backfill_points:
        point["market_cap_source"] = "reconstructed_price_x_latest_shares"
    combined = backfill_points + [dict(r, market_cap_source="upstream") for r in ongoing_rows]
    return _downsample_points(combined, "fetched_at")


# ponytail: 180-day lookback bounds bulk analysis scans; add indexed archival
# or pre-aggregated history if the documented backfill grows past this ceiling.
STOCK_ANALYSIS_LOOKBACK_DAYS = 180
STOCK_ANALYSIS_HOUR_SECONDS = 3600
STOCK_ANALYSIS_MIN_BARS = 20


def _stock_fixed_bars(history: list[dict], interval_seconds: int) -> list[dict]:
    """Reduce a price history to the latest observation in each UTC bar."""
    bars = {}
    for row in history:
        if row.get("price") is None:
            continue
        try:
            at = datetime.fromisoformat(row["timestamp"].replace("Z", "+00:00")).astimezone(timezone.utc)
        except (AttributeError, ValueError):
            continue
        bucket = int(at.timestamp()) // interval_seconds
        bars[bucket] = {"bucket": bucket, "timestamp": row["timestamp"], "price": row["price"]}
    return [bars[key] for key in sorted(bars)]


def _stock_analysis_metadata(
    observed: int, expected: int, minimum: int, interval: str, warnings=None,
    window_start: str | None = None, window_end: str | None = None,
) -> dict:
    coverage = round(observed / expected * 100, 2) if expected else 0.0
    warnings = list(warnings or [])
    if observed < minimum:
        warnings.append(f"requires {minimum} independent intervals")
    ready = observed >= minimum
    elapsed_span_seconds = None
    if window_start and window_end:
        try:
            elapsed_span_seconds = max(0, int((
                datetime.fromisoformat(window_end.replace("Z", "+00:00"))
                - datetime.fromisoformat(window_start.replace("Z", "+00:00"))
            ).total_seconds()))
        except ValueError:
            pass
    return {
        "interval": interval,
        "sample_count": observed,
        "expected_intervals": expected,
        "coverage_pct": coverage,
        "as_of": window_end,
        "window_start": window_start,
        "window_end": window_end,
        "elapsed_span_seconds": elapsed_span_seconds,
        "readiness": "ready" if ready else "insufficient",
        "confidence_label": "observational" if ready else "insufficient",
        "warnings": warnings,
    }


def _stock_analysis_context() -> tuple[dict, dict[str, list[dict]]]:
    """Load the bounded, merged price history shared by Structure analyses."""
    with get_conn() as conn:
        sectors = {
            r["symbol"]: r["sector"]
            for r in conn.execute(
                """
                SELECT sp.symbol, sp.sector FROM stock_prices sp
                JOIN (
                    SELECT symbol, MAX(fetched_at) AS m FROM stock_prices GROUP BY symbol
                ) latest ON sp.symbol = latest.symbol AND sp.fetched_at = latest.m
                """
            ).fetchall()
        }
        symbols = sorted(sectors.keys(), key=lambda s: (sectors[s] or "", s))
        history_rows = []
        if symbols:
            now = datetime.now(timezone.utc)
            cutoff = (now - timedelta(days=7)).isoformat(timespec="milliseconds").replace("+00:00", "Z")
            lookback_cutoff = (now - timedelta(days=STOCK_ANALYSIS_LOOKBACK_DAYS)).isoformat(timespec="milliseconds").replace("+00:00", "Z")
            symbol_params = {f"symbol_{i}": symbol for i, symbol in enumerate(symbols)}
            symbol_placeholders = ", ".join(f":symbol_{i}" for i in range(len(symbols)))
            history_rows = conn.execute(
                f"""
                WITH all_rows AS (
                    SELECT symbol, timestamp AS observed_at, price, 0 AS source
                    FROM stock_price_history
                    WHERE symbol IN ({symbol_placeholders}) AND timestamp >= :lookback_cutoff
                    UNION ALL
                    SELECT symbol, fetched_at AS observed_at, price, 1 AS source
                    FROM stock_prices
                    WHERE symbol IN ({symbol_placeholders}) AND fetched_at >= :lookback_cutoff
                ), ranked AS (
                    SELECT symbol, observed_at, price, source,
                           ROW_NUMBER() OVER (
                               PARTITION BY symbol, source,
                                   CASE WHEN observed_at >= :cutoff THEN 1 ELSE 0 END
                               ORDER BY observed_at
                           ) AS _rn,
                           COUNT(*) OVER (
                               PARTITION BY symbol, source,
                                   CASE WHEN observed_at >= :cutoff THEN 1 ELSE 0 END
                           ) AS _n
                    FROM all_rows
                )
                SELECT symbol, observed_at AS timestamp, price, source
                FROM ranked
                WHERE (_rn - 1) % CASE
                    WHEN _n > 2000 THEN _n / 2000
                    ELSE 1
                END = 0
                """,  # noqa: S608
                {"lookback_cutoff": lookback_cutoff, "cutoff": cutoff, **symbol_params},
            ).fetchall()

    histories = {symbol: [] for symbol in symbols}
    for row in history_rows:
        histories[row["symbol"]].append(dict(row))
    for history in histories.values():
        # Current stock_prices rows win when both sources share a timestamp.
        history.sort(key=lambda row: (row["timestamp"], row["source"]))
    return sectors, histories


STOCK_CORRELATION_WINDOWS_DAYS = (7, 30, 90, STOCK_ANALYSIS_LOOKBACK_DAYS)


def stock_returns_correlation(
    _context=None, days: int | None = None, regime: str | None = None,
    interval_seconds: int = STOCK_ANALYSIS_HOUR_SECONDS,
) -> dict:
    """Pairwise Pearson correlation of period-over-period returns across
    every tracked stock ticker -- idea #4,
    the internal design notes ("do
    same-sector tickers actually co-move, or is sector just flavor
    text?"). Each pair's return series uses only the hourly buckets where
    BOTH of that pair have a price -- pairwise-complete, not requiring
    every OTHER tracked symbol to also have data in that hour. An earlier
    listwise-complete version (one shared bucket set for the whole
    matrix) understated real correlations once the 2026-08-16 corruption
    recovery restored months of stock_price_history backfill that isn't
    time-synced across symbols (see _stock_analysis_context): a handful
    of unrelated symbols' gaps collapsed the shared bucket set to ~10% of
    hours, even for pairs (e.g. GEMX/SAFR) that were themselves aligned
    on every single one of their own hours. Went unnoticed while tracked
    history was short/dense (recent sweep polling keeps every symbol in
    sync, so the listwise and pairwise bucket sets rarely differed).

    `interval_seconds` sets the bar width (hourly by default); the Obsidian
    Structure page passes a day to correlate daily bars (#472). `regime`
    is hourly-only."""
    # regime is an OPTIONAL extra bucket filter (calm/turbulent per symbol-hour);
    # an unrecognised value is treated as "no filter", never an error.
    regime = regime if regime in ("calm", "turbulent") else None
    sectors, histories = _context or _stock_analysis_context()
    symbols = sorted(sectors.keys(), key=lambda s: (sectors[s] or "", s))

    # `days` narrows the already-fetched STOCK_ANALYSIS_LOOKBACK_DAYS window
    # in Python rather than re-querying -- the context always holds the full
    # 180 days, so a shorter timeframe is just a bucket-cutoff filter.
    cutoff_bucket = None
    if days is not None:
        cutoff_bucket = int((datetime.now(timezone.utc) - timedelta(days=days)).timestamp()) // interval_seconds

    fixed_full = {
        symbol: _stock_fixed_bars(history, interval_seconds)
        for symbol, history in histories.items()
    }
    fixed = {
        symbol: [row for row in rows if cutoff_bucket is None or row["bucket"] >= cutoff_bucket]
        for symbol, rows in fixed_full.items()
    }

    # Per-symbol set of buckets that are in the requested regime. Computed from
    # the FULL (pre-`days`) bar series so a bucket near the start of a short
    # `days=` window still gets its proper trailing-30d regime baseline; the
    # `days` cutoff still applies because it only skips returns whose buckets
    # survived into `bucket_maps` below.
    regime_buckets: dict[str, set[int]] = {}
    if regime is not None:
        regime_buckets = {
            symbol: {b for b, flag in _stock_hourly_regime_flags(rows).items() if flag == regime}
            for symbol, rows in fixed_full.items()
        }
    bucket_maps = {
        symbol: {row["bucket"]: row["price"] for row in rows}
        for symbol, rows in fixed.items()
    }
    all_timestamps = {row["bucket"]: row["timestamp"] for rows in fixed.values() for row in rows}

    def pair_returns(a: str, b: str) -> tuple[list[float], list[float], int]:
        common = sorted(set(bucket_maps[a]) & set(bucket_maps[b]))
        ra: list[float] = []
        rb: list[float] = []
        gaps = 0
        for prev, cur in zip(common, common[1:]):
            if cur - prev != 1:
                gaps += cur - prev - 1
                continue
            # Regime filter layered on top of the untouched pairwise-complete
            # intersection: keep a return only when the hour it lands in is in
            # the requested regime for BOTH symbols. Non-regime buckets stay in
            # `common` (so they don't inflate the gap tally) but yield no return.
            if regime is not None and (cur not in regime_buckets[a] or cur not in regime_buckets[b]):
                continue
            pa0, pa1 = bucket_maps[a][prev], bucket_maps[a][cur]
            pb0, pb1 = bucket_maps[b][prev], bucket_maps[b][cur]
            ra.append((pa1 - pa0) / pa0 if pa0 else 0.0)
            rb.append((pb1 - pb0) / pb0 if pb0 else 0.0)
        return ra, rb, gaps

    # Each unordered pair is computed once and mirrored into both symmetric
    # cells (correlation(a,b) == correlation(b,a)) -- computing (a,b) and
    # (b,a) separately would double-count `missing`'s gap tally and the
    # sample-size metadata below for no benefit, since they're the exact
    # same bucket intersection either way.
    n = len(symbols)
    matrix: list[list[float | None]] = [[None] * n for _ in range(n)]
    pair_sample_sizes: list[int] = []
    missing = 0
    for i, a in enumerate(symbols):
        matrix[i][i] = 1.0
        for j in range(i + 1, n):
            b = symbols[j]
            ra, rb, gaps = pair_returns(a, b)
            missing += gaps
            pair_sample_sizes.append(len(ra))
            value = None
            if len(ra) >= STOCK_ANALYSIS_MIN_BARS:
                try:
                    value = round(statistics.correlation(ra, rb), 4)
                except statistics.StatisticsError:
                    value = None
            matrix[i][j] = value
            matrix[j][i] = value

    # _cluster_by_correlation already treats a None cell as max distance,
    # so clustering runs unconditionally rather than gating on overall
    # data sufficiency -- a pairwise-complete matrix has no single
    # "enough data" answer for the whole thing anymore.
    cluster_order, clusters = _cluster_by_correlation(symbols, matrix, k=len(set(sectors.values())) or 1)

    # No single bucket set to report a window/coverage over anymore --
    # the union of every symbol's own bars describes the overall data
    # span, and the median pair's sample size is a representative (not
    # worst-case-pessimistic, not best-case-optimistic) stand-in for
    # "how much data actually went into a typical cell".
    all_buckets = sorted(all_timestamps)
    representative_sample = int(statistics.median(pair_sample_sizes)) if pair_sample_sizes else 0
    expected = max(1, all_buckets[-1] - all_buckets[0]) if len(all_buckets) >= 2 else 0
    metadata = _stock_analysis_metadata(
        representative_sample, expected,
        STOCK_ANALYSIS_MIN_BARS, "1h" if interval_seconds == STOCK_ANALYSIS_HOUR_SECONDS else "1d",
        ["missing fixed bars"] if missing else [],
        all_timestamps[all_buckets[0]] if all_buckets else None,
        all_timestamps[all_buckets[-1]] if all_buckets else None,
    )
    metadata["missing_intervals"] = missing
    metadata["regime"] = regime
    return {
        "symbols": symbols, "sectors": sectors, "matrix": matrix,
        "cluster_order": cluster_order, "clusters": clusters,
        "metadata": metadata,
    }


def _cluster_by_correlation(symbols: list[str], matrix: list[list[float | None]], k: int) -> tuple[list[str], dict[str, int]]:
    """Stdlib-only average-linkage agglomerative clustering on 1-correlation
    distance -- idea #304, the internal design notes.
    ("do the labeled sectors reflect real correlation structure, or is
    sector just flavor text?"). Deliberately hand-rolled rather than
    reaching for scipy: stats.py is stdlib-only on purpose
    (heavier analysis stays in analysis/analysis_starter.py, off the live
    app), and this is small enough (n=21, O(n^3)) that a from-scratch
    implementation is simpler than adding a new prod dependency for one
    feature. Confirmed via a one-off run against real data 2026-08-12:
    only ~15% of same-labeled-sector ticker pairs land in the same
    data-driven cluster -- the answer to the question above is "mostly
    flavor text."

    Returns (cluster_order, clusters): cluster_order is `symbols`
    re-sorted into dendrogram leaf order (adjacent symbols are closer in
    the merge tree, not just alphabetically/by label) for a reordered
    matrix view; clusters maps each symbol to an integer cluster id, cut
    at `k` clusters (k = number of distinct labeled sectors, so the
    data-driven grouping is directly comparable to the sector grouping
    already shown). A missing correlation (None, e.g. a pair with too
    little overlapping history) is treated as maximum distance (1.0)
    rather than excluded, so every symbol still gets clustered."""
    n = len(symbols)
    if n <= 1:
        return list(symbols), {s: 0 for s in symbols}

    dist = [
        [0.0 if i == j else (1.0 - matrix[i][j] if matrix[i][j] is not None else 1.0) for j in range(n)]
        for i in range(n)
    ]

    nodes: dict[int, dict] = {i: {"members": [i], "children": None} for i in range(n)}
    active = list(range(n))
    next_id = n
    state_at_k: list[int] | None = None

    def avg_linkage(a: int, b: int) -> float:
        ma, mb = nodes[a]["members"], nodes[b]["members"]
        return sum(dist[i][j] for i in ma for j in mb) / (len(ma) * len(mb))

    while len(active) > 1:
        best_pair, best_dist = None, None
        for x in range(len(active)):
            for y in range(x + 1, len(active)):
                d = avg_linkage(active[x], active[y])
                if best_dist is None or d < best_dist:
                    best_dist, best_pair = d, (active[x], active[y])
        a, b = best_pair
        new_id = next_id
        next_id += 1
        nodes[new_id] = {"members": nodes[a]["members"] + nodes[b]["members"], "children": (a, b)}
        active.remove(a)
        active.remove(b)
        active.append(new_id)
        if len(active) == k and state_at_k is None:
            state_at_k = list(active)

    def leaves(node_id: int) -> list[int]:
        node = nodes[node_id]
        if node["children"] is None:
            return [node_id]
        a, b = node["children"]
        return leaves(a) + leaves(b)

    leaf_order = leaves(active[0])
    cluster_order = [symbols[i] for i in leaf_order]

    clusters: dict[str, int] = {}
    for cluster_num, node_id in enumerate(state_at_k or active):
        for idx in nodes[node_id]["members"]:
            clusters[symbols[idx]] = cluster_num

    return cluster_order, clusters


# A ratio at/above this flags "turbulent" -- single-threshold flat-cutoff,
# same idiom as theme.ts's heatmapGlow (one 0.05 cutoff for its own
# flat/non-flat read) rather than a multi-tier bucket system nothing else
# in this codebase uses.
VOLATILITY_TURBULENT_RATIO = 1.5
VOLATILITY_MIN_BARS = STOCK_ANALYSIS_MIN_BARS


def _stock_hourly_regime_flags(bars: list[dict]) -> dict[int, str]:
    """Classify EVERY hourly bucket in `bars` as "calm" or "turbulent":
    rolling 24h realized stdev of 1h returns vs the trailing 30d baseline,
    "turbulent" once that ratio reaches VOLATILITY_TURBULENT_RATIO.

    This is stock_volatility_regime()'s per-symbol classification generalised
    from "the single latest bucket" to "every bucket" -- same 24h/30d windows,
    same VOLATILITY_TURBULENT_RATIO / VOLATILITY_MIN_BARS gate. It is a
    deliberate mirror, not a shared call site: stock_volatility_regime() also
    builds detailed per-window _stock_analysis_metadata (window_start/end,
    sample_count, readiness) that its API response and tests depend on, and
    threading that through a {bucket: flag} helper would push window-metadata
    concerns into every caller. Keep the two in sync via the shared constants.
    The calm/turbulent rule is mirrored but the input series differ:
    stock_volatility_regime() reads stock_price_history_for()'s merged
    single-symbol series, this reads _stock_analysis_context()'s
    bucket-intersection bars.

    Consumed by stock_returns_correlation(regime=...). Buckets without both
    >= VOLATILITY_MIN_BARS recent and baseline returns are simply omitted
    (undecidable -- same as stock_volatility_regime() returning regime=None).

    Each bucket's decision only ever consults its own trailing 24h + 30d
    (<= 744 buckets); the classifier is O(bars) via a prefix sum/sumsq over
    the contiguous-return list (bisect for the window bounds), not the
    O(bars * returns_in_30d) rescan it replaced -- that made a full 180d
    dense series ~2s/symbol (FR3). Sample stdev via the computational
    formula rather than statistics.stdev; the ratio-vs-1.5 threshold has
    orders of magnitude of margin so the ~1e-12 float difference is inert.
    """
    returns: list[tuple[int, float]] = []
    for prev, cur in zip(bars, bars[1:]):
        if cur["bucket"] - prev["bucket"] != 1:
            continue
        if not prev["price"] or abs(prev["price"]) < stats.DUST_PRICE_FLOOR:
            continue
        returns.append((cur["bucket"], (cur["price"] - prev["price"]) / prev["price"]))

    r_buckets = [b for b, _ in returns]
    pref_s = [0.0]
    pref_ss = [0.0]
    for _, r in returns:
        pref_s.append(pref_s[-1] + r)
        pref_ss.append(pref_ss[-1] + r * r)

    def _window_stdev(lo_bucket: int, hi_bucket: int) -> tuple[int, float | None]:
        """(count, sample stdev) over returns whose bucket is in
        [lo_bucket, hi_bucket] inclusive. stdev is None below 2 points,
        0.0 for a (numerically) flat window."""
        lo = bisect.bisect_left(r_buckets, lo_bucket)
        hi = bisect.bisect_right(r_buckets, hi_bucket)
        n = hi - lo
        if n < 2:
            return n, None
        s = pref_s[hi] - pref_s[lo]
        ss = pref_ss[hi] - pref_ss[lo]
        var = (ss - s * s / n) / (n - 1)
        return n, math.sqrt(var) if var > 0 else 0.0

    flags: dict[int, str] = {}
    for bar in bars:
        k = bar["bucket"]
        recent_n, recent_stdev = _window_stdev(k - 24, k)
        baseline_n, baseline_stdev = _window_stdev(k - 30 * 24, k - 25)
        if min(recent_n, baseline_n) < VOLATILITY_MIN_BARS:
            continue
        if not baseline_stdev:
            continue
        ratio = recent_stdev / baseline_stdev
        flags[k] = "turbulent" if ratio >= VOLATILITY_TURBULENT_RATIO else "calm"
    return flags


def stock_volatility_regime(_context=None) -> list[dict]:
    """Rolling volatility (stdev of returns) per symbol, comparing a recent
    24h window against a 30-day baseline (the 29 days before that) to flag
    calm vs turbulent shifts -- idea #5,
    the internal design notes. Unlike
    stock_returns_correlation(), no cross-symbol alignment is needed here
    (volatility doesn't compare one symbol's series against another's), so
    this reuses stock_price_history_for()'s existing single-symbol merged
    backfill+ongoing+downsampled series directly -- the same one
    admin_stock_detail already serves -- rather than the correlation
    function's bucket-intersection approach.

    stats.basic_stats() is the "existing volatility primitive" the spec doc
    refers to (sample stdev via the stdlib statistics module); this just
    calls it once per window per symbol.

    Returns are normalized by sqrt(time-between-samples) before either
    window's stdev is taken (issue #312, confirmed live: every symbol
    came back "calm", never "turbulent"). stock_price_history_for()'s
    "recent" slice is dense (live polling, samples ~seconds apart) while
    its "older" slice -- which is what fills most of this function's
    29-day baseline window -- is downsampled to ~3 points/day. Raw
    consecutive-point returns are systematically smaller over a short gap
    than a long one even at identical underlying volatility (a random
    walk's step size grows with sqrt(time)), so comparing raw-return
    stdev across two windows sampled ~450x apart in density biased every
    ratio well below 1 regardless of real volatility -- confirmed by
    reproducing the always-calm result against production data, then
    confirming this sqrt(dt) normalization (the standard fix for
    comparing realized volatility across uneven sampling intervals)
    produces a mix of calm/turbulent again."""
    sectors, histories = _context or _stock_analysis_context()

    results = []
    for symbol, sector in sectors.items():
        bars = _stock_fixed_bars(histories[symbol], STOCK_ANALYSIS_HOUR_SECONDS)
        recent_returns: list[float] = []
        baseline_returns: list[float] = []
        recent_window: list[dict] = []
        baseline_window: list[dict] = []
        latest_bucket = bars[-1]["bucket"] if bars else None
        missing = 0
        for prev, cur in zip(bars, bars[1:]):
            if cur["bucket"] - prev["bucket"] != 1:
                missing += max(0, cur["bucket"] - prev["bucket"] - 1)
                continue
            if not prev["price"] or abs(prev["price"]) < stats.DUST_PRICE_FLOOR:
                continue
            r = (cur["price"] - prev["price"]) / prev["price"]
            if latest_bucket is not None and cur["bucket"] >= latest_bucket - 24:
                recent_returns.append(r)
                recent_window.extend((prev, cur))
            elif latest_bucket is not None and cur["bucket"] >= latest_bucket - 30 * 24:
                baseline_returns.append(r)
                baseline_window.extend((prev, cur))

        recent_stats = stats.basic_stats(recent_returns)
        baseline_stats = stats.basic_stats(baseline_returns)
        recent_stdev = recent_stats["stdev"] if recent_stats else None
        baseline_stdev = baseline_stats["stdev"] if baseline_stats else None
        ratio = recent_stdev / baseline_stdev if recent_stdev is not None and baseline_stdev else None
        # Same calm/turbulent call as _stock_hourly_regime_flags() makes for
        # every bucket (kept a deliberate mirror -- see that helper); both gate
        # on VOLATILITY_MIN_BARS and VOLATILITY_TURBULENT_RATIO.
        regime = None if ratio is None or min(len(recent_returns), len(baseline_returns)) < VOLATILITY_MIN_BARS else ("turbulent" if ratio >= VOLATILITY_TURBULENT_RATIO else "calm")
        recent_metadata = _stock_analysis_metadata(
            len(recent_returns), 24, VOLATILITY_MIN_BARS, "1h", ["missing fixed bars"] if missing else [],
            recent_window[0]["timestamp"] if recent_window else None,
            recent_window[-1]["timestamp"] if recent_window else None,
        )
        baseline_metadata = _stock_analysis_metadata(
            len(baseline_returns), 29 * 24, VOLATILITY_MIN_BARS, "1h", ["missing fixed bars"] if missing else [],
            baseline_window[0]["timestamp"] if baseline_window else None,
            baseline_window[-1]["timestamp"] if baseline_window else None,
        )

        results.append({
            "symbol": symbol,
            "sector": sector,
            "recent_stdev": recent_stdev,
            "baseline_stdev": baseline_stdev,
            "ratio": round(ratio, 4) if ratio is not None else None,
            "regime": regime,
            "metadata": {"recent": recent_metadata, "baseline": baseline_metadata},
        })

    results.sort(key=lambda r: (r["ratio"] is None, -(r["ratio"] or 0)))
    return results


def _order_flow_imbalance(buy_count: int, sell_count: int) -> float | None:
    """(buy-sell)/(buy+sell), bounded -1..1 -- a raw buy/sell ratio hits
    infinity whenever one side is zero (real player trade counts are tiny,
    so this happens often), and Python's json module would emit a literal
    `Infinity` token that isn't valid JSON and most JS JSON.parse
    implementations reject. This bounded form is always defined whenever
    there's at least one trade, and reuses theme.ts's existing
    divergingColor -1..1 scale directly (same one the correlation matrix
    uses) rather than needing a new color mapping."""
    total = buy_count + sell_count
    return None if total == 0 else round((buy_count - sell_count) / total, 4)


def stock_player_order_flow() -> dict:
    """Real-player buy/sell order flow -- idea #8,
    the internal design notes ("a sentiment
    gauge independent of price"). Restricted to db.PLAYER_TRADER_TYPES
    (excludes every AI persona and the liquidation edge case -- same filter
    stock_trade_feed_page()'s trader_class="player" already applies).

    Direction is read from the `side` column. An earlier version derived it
    from the sign of `price_after - price` on the belief that `side` was the
    house's perspective; re-verification against the chained price_after
    series showed the opposite -- `side` matches the real direction 100% for
    every trader type, while the per-row price->price_after gap is a
    sign-inverted slippage quote (and gets ~43% of price-moving short_close
    rows wrong). See the correction note in the spec doc's Findings section.

    Not time-windowed (unlike stock_volatility_regime()'s 24h/30d split) --
    real player trades are ~0.07% of this table's rows (confirmed against
    both local dev and the spec doc's own findings), so `trader_type IN
    (...)` is already index-driven and cheap regardless of the table's
    overall ~250-345k-rows/day growth (idx_stock_trade_feed_trader_type
    leads with trader_type); windowing an already-sparse signal would just
    manufacture more "not enough data" gaps."""
    placeholders = ",".join("?" * len(PLAYER_TRADER_TYPES))
    with get_conn() as conn:
        rows = conn.execute(
            f"""
            SELECT symbol, price, price_after, quantity, side, at FROM stock_trade_feed
            WHERE trader_type COLLATE NOCASE IN ({placeholders})
            ORDER BY at ASC
            """,
            PLAYER_TRADER_TYPES,
        ).fetchall()

    overall = {"buy_count": 0, "sell_count": 0, "buy_notional": 0.0, "sell_notional": 0.0}
    by_symbol: dict[str, dict] = {}
    since = None
    for r in rows:
        if r["price"] is None or r["price_after"] is None or r["price"] == r["price_after"]:
            continue
        direction = _persona_side(r)
        notional = (r["price"] or 0) * (r["quantity"] or 0)
        since = r["at"] if since is None else since

        overall[f"{direction}_count"] += 1
        overall[f"{direction}_notional"] += notional

        s = by_symbol.setdefault(r["symbol"], {
            "symbol": r["symbol"], "buy_count": 0, "sell_count": 0,
            "buy_notional": 0.0, "sell_notional": 0.0,
        })
        s[f"{direction}_count"] += 1
        s[f"{direction}_notional"] += notional

    for s in by_symbol.values():
        s["imbalance"] = _order_flow_imbalance(s["buy_count"], s["sell_count"])
        s["notional_imbalance"] = _order_flow_imbalance(s["buy_notional"], s["sell_notional"])

    by_symbol_list = sorted(by_symbol.values(), key=lambda s: s["buy_count"] + s["sell_count"], reverse=True)

    return {
        "overall": {
            **overall,
            "imbalance": _order_flow_imbalance(overall["buy_count"], overall["sell_count"]),
            "notional_imbalance": _order_flow_imbalance(overall["buy_notional"], overall["sell_notional"]),
        },
        "since": since,
        "by_symbol": by_symbol_list,
        "data_quality": stock_poll_quality("trades"),
    }


WHALE_TRADES_WINDOW_HOURS = 24
WHALE_TRADES_LIMIT = 20
# Floor on notional, not just top-20-by-rank -- the bare top-20 cutoff
# floats with whatever the market's smallest "biggest trade" of the day
# happens to be (as low as ~$49M some days), so a ticker with an active day
# could claim most of the top 20 and cluster a dozen-plus dots on its own
# chart (confirmed live on DMND). $75M is roughly the top-10 mark on a
# typical day (the internal design notes'
# whale-trade idea) -- high enough that a "whale trade" marker stays a
# genuinely rare event per ticker instead of routine large trading.
WHALE_TRADES_MIN_NOTIONAL = 75_000_000


def _latest_outstanding_shares() -> dict:
    """{symbol: outstanding_shares} from the latest stock_prices row per
    symbol. outstanding_shares is confirmed constant per symbol (see
    stock_index_history)."""
    with get_conn() as conn:
        rows = conn.execute(
            """
            SELECT sp.symbol, sp.outstanding_shares FROM stock_prices sp
            JOIN (SELECT symbol, MAX(fetched_at) AS m FROM stock_prices GROUP BY symbol) latest
              ON sp.symbol = latest.symbol AND sp.fetched_at = latest.m
            """
        ).fetchall()
    return {r["symbol"]: r["outstanding_shares"] for r in rows}


def _impact_law_fields(quantity, price_impact, outstanding_shares) -> dict:
    """`participation_pct` (quantity as a % of outstanding shares) and
    `impact_residual` (realized price_impact vs. the ~1:1 impact law
    `move ~= quantity/float`, so ~1.0 means the law held and >>1 means
    the trade punched above its size). None when float/quantity data is
    missing. See the 2026-09-08 pattern report, section 2."""
    participation = (quantity / outstanding_shares) if quantity and outstanding_shares else None
    return {
        "participation_pct": round(participation * 100, 4) if participation is not None else None,
        "impact_residual": (
            round(price_impact / participation, 3)
            if participation and price_impact is not None else None
        ),
    }


def stock_whale_trades() -> dict:
    """Trade size distribution / whale detection -- idea #10,
    the internal design notes. Unlike
    stock_player_order_flow() (restricted to db.PLAYER_TRADER_TYPES, ~0.07%
    of rows and cheap to filter via an index), this looks across every
    trader_type -- AI personas included -- since the point is the biggest
    trades in the whole market, not just player ones. There's no index on
    the computed `price * quantity` notional (SQLite can't index a
    generated expression this table doesn't declare), so an unscoped
    ORDER BY notional would force a full-table scan that gets linearly
    worse forever as this table grows (confirmed ~250-345k rows/day in
    production, docs/engineering-notes.md) -- mandatory WHALE_TRADES_WINDOW_HOURS bound
    keeps it to an index-assisted range scan on `at`
    (idx_stock_trade_feed_at) before the sort, same tradeoff
    stock_volatility_regime() already makes for its own windows.

    `price_impact` is used directly as a magnitude (confirmed upstream-
    supplied and always non-negative). `direction` is the `side` column:
    re-verification against the chained price_after series showed `side` is
    the real trade direction for every trader type, reversing #276's
    assumption that it was a house-perspective field to be replaced by
    sign(price_after - price)."""
    since = (datetime.now(timezone.utc) - timedelta(hours=WHALE_TRADES_WINDOW_HOURS)).isoformat(timespec="milliseconds").replace("+00:00", "Z")

    with get_conn() as conn:
        top_rows = conn.execute(
            """
            SELECT id, at, symbol, trader_name, trader_type, quantity, price, price_after, price_impact, side,
                   price * quantity AS notional
            FROM stock_trade_feed
            WHERE at >= ? AND price * quantity >= ?
            ORDER BY notional DESC
            LIMIT ?
            """,
            (since, WHALE_TRADES_MIN_NOTIONAL, WHALE_TRADES_LIMIT),
        ).fetchall()

        trader_rows = conn.execute(
            """
            SELECT trader_name, trader_type, COUNT(*) AS trade_count,
                   AVG(price * quantity) AS avg_notional, MAX(price * quantity) AS max_notional,
                   AVG(price_impact) AS avg_price_impact
            FROM stock_trade_feed
            WHERE at >= ? AND price * quantity >= ?
            GROUP BY trader_name, trader_type
            ORDER BY max_notional DESC
            LIMIT ?
            """,
            (since, WHALE_TRADES_MIN_NOTIONAL, WHALE_TRADES_LIMIT),
        ).fetchall()

    os_by_symbol = _latest_outstanding_shares()
    trades = []
    for r in top_rows:
        price, price_after = r["price"], r["price_after"]
        direction = r["side"] if r["side"] in ("buy", "sell") else None
        if direction is None and price is not None and price_after is not None and price != price_after:
            direction = "buy" if price_after > price else "sell"
        trades.append({
            "id": r["id"],
            "at": r["at"],
            "symbol": r["symbol"],
            "trader_name": r["trader_name"],
            "trader_type": r["trader_type"],
            "direction": direction,
            "quantity": r["quantity"],
            "price": price,
            "price_impact": r["price_impact"],
            "notional": r["notional"],
            **_impact_law_fields(r["quantity"], r["price_impact"], os_by_symbol.get(r["symbol"])),
        })

    return {
        "since": since,
        "trades": trades,
        "by_trader": [dict(r) for r in trader_rows],
        "data_quality": stock_poll_quality("trades"),
    }


WHALE_TRADES_PER_SYMBOL_LIMIT = 15


def stock_whale_trades_for(symbol: str) -> list[dict]:
    """Per-stock whale-trade markers for that stock's own detail-page
    chart -- deliberately a different shape than stock_whale_trades()
    above, which stays market-wide (biggest trades in the WHOLE market,
    Flow tab's own panel) and time-windowed. This is scoped to one symbol
    and has NO time bound: unlike the market-wide query, there's no
    unindexed notional expression forcing a full scan here --
    idx_stock_trade_feed_symbol_impact covers (symbol, price_impact)
    directly, so an unbounded per-symbol history stays index-assisted as
    the table keeps growing (confirmed live: nothing ever deletes
    stock_trade_feed rows).

    "Whale" here means "moved this stock's own price a lot", not "big
    dollar amount" -- a flat percentage threshold doesn't work across
    tickers of wildly different volatility (confirmed live: one ticker's
    single biggest-ever trade moved price 6%, another's topped out at
    0.17% after thousands of trades). Threshold is therefore relative to
    the ticker's own history: its own biggest trades by price_impact
    magnitude, ever.

    A FIXED count (WHALE_TRADES_PER_SYMBOL_LIMIT), not a percentage of the
    ticker's trade count -- an earlier version used "top 1%", which sounds
    rare but isn't: the table's total keeps growing forever (nothing
    prunes stock_trade_feed), so 1% of an ever-growing number is itself
    ever-growing (confirmed live: already 30-53 markers per ticker after
    just 9 days). A flat top-15-ever stays bounded regardless of how long
    the app runs."""
    with get_conn() as conn:
        rows = conn.execute(
            """
            SELECT id, at, symbol, trader_name, trader_type, quantity, price, price_after, price_impact, side,
                   price * quantity AS notional
            FROM stock_trade_feed
            WHERE symbol = ? AND price_impact IS NOT NULL
            ORDER BY price_impact DESC
            LIMIT ?
            """,
            (symbol, WHALE_TRADES_PER_SYMBOL_LIMIT),
        ).fetchall()

    latest = latest_stock_price_for(symbol)
    shares = latest["outstanding_shares"] if latest else None
    trades = []
    for r in rows:
        price, price_after = r["price"], r["price_after"]
        direction = r["side"] if r["side"] in ("buy", "sell") else None
        if direction is None and price is not None and price_after is not None and price != price_after:
            direction = "buy" if price_after > price else "sell"
        trades.append({
            "id": r["id"],
            "at": r["at"],
            "symbol": r["symbol"],
            "trader_name": r["trader_name"],
            "trader_type": r["trader_type"],
            "direction": direction,
            "quantity": r["quantity"],
            "price": price,
            "price_impact": r["price_impact"],
            "notional": r["notional"],
            **_impact_law_fields(r["quantity"], r["price_impact"], shares),
        })
    return trades


IMPACT_PERSISTENCE_WINDOW_HOURS = WHALE_TRADES_WINDOW_HOURS
IMPACT_PERSISTENCE_N_FORWARD = 10
IMPACT_PERSISTENCE_MIN_MOVE_PCT = 0.05


def stock_impact_persistence() -> dict:
    """Price-impact decay -- idea #298. For each symbol's top-1%-notional
    ("big") trades in the last IMPACT_PERSISTENCE_WINDOW_HOURS, checks
    whether the price move that trade caused (price -> price_after) is
    still held IMPACT_PERSISTENCE_N_FORWARD trades later on that same
    symbol (across ALL trader types, not just this persona's own next
    trade), or has reverted. `frac_retained` = (price at +10 - pre-trade
    price) / (initial move) -- 1.0 means the move fully held, 0 means it
    fully reverted, negative means an overshoot into reversal, >1 means
    the price kept moving the same direction (continuation).

    A single SQLite window-function query (LEAD/PERCENT_RANK, needs
    3.25+, confirmed available) computes "price 10 trades later in this
    symbol's full sequence" and "this trade's notional percentile within
    its symbol" in one indexed pass over the bounded time window
    (idx_stock_trade_feed_at) -- no per-row Python loop over the whole
    window like the ad-hoc analysis this was prototyped from. Only the
    ~1% of rows that both qualify as big AND have a full forward window
    come back to Python, so the median/aggregation below is cheap.

    Excludes moves smaller than IMPACT_PERSISTENCE_MIN_MOVE_PCT (a tiny
    initial move makes frac_retained blow up from dividing by near-zero
    -- confirmed against real data during prototyping). Uses `price`/
    `price_after` (not the raw `side` column) for direction, same
    correction #276 already established. Backs GET
    /api/admin/stocks/traders' `impact_persistence` per-persona stat."""
    since = (datetime.now(timezone.utc) - timedelta(hours=IMPACT_PERSISTENCE_WINDOW_HOURS)).isoformat(timespec="milliseconds").replace("+00:00", "Z")

    with get_conn() as conn:
        rows = conn.execute(
            """
            WITH seq AS (
                SELECT id, at, symbol, trader_name, trader_type, price, price_after,
                       price * quantity AS notional,
                       LEAD(price, ?) OVER (PARTITION BY symbol ORDER BY at, id) AS price_fwd
                FROM stock_trade_feed
                WHERE at >= ?
            ),
            ranked AS (
                SELECT *, PERCENT_RANK() OVER (PARTITION BY symbol ORDER BY notional) AS notional_pctile
                FROM seq
            )
            SELECT trader_type, trader_name, price, price_after, price_fwd
            FROM ranked
            WHERE notional_pctile >= 0.99 AND price_fwd IS NOT NULL
            """,
            (IMPACT_PERSISTENCE_N_FORWARD, since),
        ).fetchall()

    by_trader: dict[str, dict] = {}
    for r in rows:
        price, price_after, price_fwd = r["price"], r["price_after"], r["price_fwd"]
        if not price:
            continue
        move_pct = (price_after - price) / price * 100
        if abs(move_pct) < IMPACT_PERSISTENCE_MIN_MOVE_PCT:
            continue
        frac_retained = ((price_fwd - price) / price * 100) / move_pct
        entry = by_trader.setdefault(r["trader_type"], {
            "trader_type": r["trader_type"], "trader_name": r["trader_name"], "fracs": [],
        })
        entry["fracs"].append(frac_retained)

    by_trader_list = []
    for entry in by_trader.values():
        fracs = entry.pop("fracs")
        entry["event_count"] = len(fracs)
        entry["median_frac_retained"] = statistics.median(fracs) if fracs else None
        by_trader_list.append(entry)
    by_trader_list.sort(key=lambda e: (e["median_frac_retained"] is None, e["median_frac_retained"] or 0))

    return {
        "since": since,
        "n_forward": IMPACT_PERSISTENCE_N_FORWARD,
        "by_trader": by_trader_list,
        "data_quality": stock_poll_quality("trades"),
    }


SHORT_INTEREST_TYPES = ("short_open", "short_close")


def stock_short_interest() -> dict:
    """Observed short activity -- idea #9,
    the internal design notes. Restricted to
    SHORT_INTEREST_TYPES, the two db.PLAYER_TRADER_TYPES members that mark
    an open/close of a short position specifically (excludes the plain
    "player" type stock_player_order_flow() covers). Not time-windowed --
    same reasoning as stock_player_order_flow(): trader_type IN (...) is
    already index-driven via idx_stock_trade_feed_trader_type, and this
    slice is even sparser (~0.03% of rows locally, vs. ~0.07% for all of
    PLAYER_TRADER_TYPES).

    Deliberately does NOT attempt a running net-position figure -- open/close
    events for the same symbol don't reliably pair up
    in this data (confirmed: no clean 1:1 open->close correspondence per
    symbol/trader in the ~20 events observed so far), so a cumulative
    open-minus-close running total would silently assume a completeness
    the data doesn't have. This returns simple open/close event counts
    and notional instead, the same descriptive-first approach the spec
    doc takes elsewhere (e.g. its own earnings-reaction section, "n=2 is
    only anecdote, not a validated correlation"). The idea's second half
    ("whether it precedes down-moves") is deferred for the same reason --
    correlating ~20 sparse events against subsequent price movement isn't
    meaningful yet; revisit once more history accumulates.

    This reads `trader_type` itself as the event ("short_open" /
    "short_close"), never a derived direction, so it is unaffected by the
    direction-signal question entirely. (For the record: `side` is the
    real direction here as everywhere -- every short_open row is
    side="sell", every short_close row is side="buy" -- while the per-row
    price->price_after gap is unreliable, agreeing with side on only ~57%
    of price-moving short_close rows.)"""
    placeholders = ",".join("?" * len(SHORT_INTEREST_TYPES))
    with get_conn() as conn:
        rows = conn.execute(
            f"""
            SELECT symbol, trader_type, price, quantity, at FROM stock_trade_feed
            WHERE trader_type COLLATE NOCASE IN ({placeholders})
            ORDER BY at ASC
            """,
            SHORT_INTEREST_TYPES,
        ).fetchall()

    overall = {"open_count": 0, "close_count": 0, "open_notional": 0.0, "close_notional": 0.0}
    by_symbol: dict[str, dict] = {}
    since = None
    for r in rows:
        event = "open" if r["trader_type"] == "short_open" else "close"
        notional = (r["price"] or 0) * (r["quantity"] or 0)
        since = r["at"] if since is None else since

        overall[f"{event}_count"] += 1
        overall[f"{event}_notional"] += notional

        s = by_symbol.setdefault(r["symbol"], {"symbol": r["symbol"], "open_count": 0, "close_count": 0})
        s[f"{event}_count"] += 1

    for s in by_symbol.values():
        s["event_imbalance"] = _order_flow_imbalance(s["close_count"], s["open_count"])

    by_symbol_list = sorted(by_symbol.values(), key=lambda s: s["open_count"] + s["close_count"], reverse=True)

    return {
        "overall": {**overall, "event_imbalance": _order_flow_imbalance(overall["close_count"], overall["open_count"])},
        "since": since,
        "by_symbol": by_symbol_list,
        "data_quality": stock_poll_quality("trades"),
    }


TREND_AUTOCORR_THRESHOLD = 0.3
TREND_MIN_DAYS = 20


def stock_trend_classification(_context=None) -> list[dict]:
    """Mean reversion vs. momentum classification -- idea #7,
    the internal design notes. This
    repeats that doc's own "Trend analysis" section (already run once
    manually against production data, see that section for the real
    results this reproduces) as a live, repeatable feature: per symbol,
    a least-squares trend slope/R^2 of log(price) against time (how
    straight-line/persistent the path is, independent of direction), and
    lag-1 daily-return autocorrelation to classify momentum vs.
    mean-reversion.

    stock_price_history_for()'s merged series is NOT naturally daily --
    the backfill tier is roughly-daily but the live stock_prices tail is
    poll-interval resolution. Computing returns directly off adjacent
    rows (the way stock_volatility_regime() does) would measure
    autocorrelation of poll-interval returns, a different and noisier
    signal than the "daily-return" one this idea specifically wants -- so
    this explicitly buckets by calendar day first (keeping each day's
    last observed price), same bucket-then-align idea
    stock_returns_correlation() uses at fixed-hour granularity.

    TREND_AUTOCORR_THRESHOLD=0.3 is a single flat-cutoff threshold, same
    idiom as VOLATILITY_TURBULENT_RATIO -- the spec doc's own manual run
    only classified qualitatively, but its weakest value labeled
    "strongly" mean-reverting was -0.30 (PAWN), so 0.3 matches the doc's
    own implicit line. TREND_MIN_DAYS=20 guards against a regression/
    autocorrelation computed off too few points to mean anything --
    `trend_class` is None (not "random-walk") specifically when there
    isn't enough history yet, keeping that distinct from an actual
    computed "no persistent structure" result."""
    sectors, histories = _context or _stock_analysis_context()

    results = []
    for symbol, sector in sectors.items():
        history = histories[symbol]
        daily: dict[str, float] = {}
        daily_timestamps: dict[str, str] = {}
        for row in history:
            if row["price"] is not None and row["price"] > 0:
                day = row["timestamp"][:10]
                daily[day] = row["price"]
                daily_timestamps[day] = row["timestamp"]
        days_sorted = sorted(daily.keys())
        daily_prices = [daily[d] for d in days_sorted]
        segments: list[list[float]] = []
        segment_days: list[list[str]] = []
        current_segment: list[float] = [daily_prices[0]] if daily_prices else []
        current_segment_days: list[str] = [days_sorted[0]] if days_sorted else []
        missing_days = 0
        for previous_day, current_day, price in zip(days_sorted, days_sorted[1:], daily_prices[1:]):
            previous = datetime.fromisoformat(previous_day).date()
            current = datetime.fromisoformat(current_day).date()
            if (current - previous).days == 1:
                current_segment.append(price)
                current_segment_days.append(current_day)
            else:
                segments.append(current_segment)
                segment_days.append(current_segment_days)
                current_segment = [price]
                current_segment_days = [current_day]
                missing_days += (current - previous).days - 1
        if current_segment:
            segments.append(current_segment)
            segment_days.append(current_segment_days)
        # Analyze one contiguous segment only. On a tie, prefer the latest
        # segment so a stale earlier run cannot dominate the current state.
        selected_segment = max(enumerate(segments), key=lambda item: (len(item[1]), item[0])) if segments else None
        daily_prices = selected_segment[1] if selected_segment else []
        selected_days = segment_days[selected_segment[0]] if selected_segment else []
        window_start = daily_timestamps[selected_days[0]] if selected_days else None
        window_end = daily_timestamps[selected_days[-1]] if selected_days else None

        if len(daily_prices) < TREND_MIN_DAYS:
            results.append({
                "symbol": symbol, "sector": sector, "days": len(daily_prices),
                "slope": None, "r_squared": None, "autocorr": None, "trend_class": None,
                "metadata": _stock_analysis_metadata(len(daily_prices), max(1, len(daily_prices) + missing_days), TREND_MIN_DAYS, "1d", ["missing calendar days"] if missing_days else [], window_start, window_end),
            })
            continue

        trend = stats.trend_regression([math.log(p) for p in daily_prices])
        returns = [(b - a) / a for a, b in zip(daily_prices, daily_prices[1:])]
        autocorr = None
        if len(returns) >= 2:
            try:
                autocorr = statistics.correlation(returns[:-1], returns[1:])
            except statistics.StatisticsError:
                autocorr = None

        trend_class = None
        if autocorr is not None:
            if autocorr >= TREND_AUTOCORR_THRESHOLD:
                trend_class = "trending"
            elif autocorr <= -TREND_AUTOCORR_THRESHOLD:
                trend_class = "mean-reverting"
            else:
                trend_class = "random-walk"

        results.append({
            "symbol": symbol,
            "sector": sector,
            "days": len(daily_prices),
            "slope": round(trend["slope"], 6) if trend else None,
            "r_squared": round(trend["r_squared"], 4) if trend else None,
            "autocorr": round(autocorr, 4) if autocorr is not None else None,
            "trend_class": trend_class,
            "metadata": _stock_analysis_metadata(len(daily_prices), max(1, len(daily_prices) + missing_days), TREND_MIN_DAYS, "1d", ["missing calendar days"] if missing_days else [], window_start, window_end),
        })

    results.sort(key=lambda r: (r["autocorr"] is None, -abs(r["autocorr"] or 0)))
    return results


# Hourly-return lag-1 autocorrelation regime, distinct from
# stock_trend_classification()'s daily version: the tradeable
# fade-vs-ride signal in the 2026-09-08 pattern report lives at hourly
# frequency (16 of 21 names negative, -0.09..-0.29; the penny cohort
# positive, up to SHFT +0.46) and is much less contaminated by the
# 5-month price trend than the daily measurement. The threshold is
# lower than TREND_AUTOCORR_THRESHOLD because hourly rho_1 is a
# lower-magnitude, far-higher-n signal. REVERSION_MIN_HOURS guards a
# correlation computed off too few hourly bars.
REVERSION_AUTOCORR_THRESHOLD = 0.10
REVERSION_MIN_HOURS = 120


def stock_reversion_regime(_context=None) -> list[dict]:
    """Per-ticker lag-1 autocorrelation of HOURLY returns, classified
    mean_reverting / momentum / neutral against
    REVERSION_AUTOCORR_THRESHOLD. Reuses _stock_fixed_bars() at
    STOCK_ANALYSIS_HOUR_SECONDS -- the same hourly-bar reduction
    stock_returns_correlation() and stock_volatility_regime() use.
    Sorted most-negative-first (strongest fade candidates lead; momentum
    names trail; un-computable last). Part of the
    /api/admin/stocks/structure response."""
    sectors, histories = _context or _stock_analysis_context()

    results = []
    for symbol, sector in sectors.items():
        bars = _stock_fixed_bars(histories[symbol], STOCK_ANALYSIS_HOUR_SECONDS)
        prices = [b["price"] for b in bars if b["price"] and b["price"] > 0]
        returns = [(b - a) / a for a, b in zip(prices, prices[1:]) if a]
        window_start = bars[0]["timestamp"] if bars else None
        window_end = bars[-1]["timestamp"] if bars else None

        autocorr = None
        if len(returns) >= REVERSION_MIN_HOURS:
            try:
                autocorr = statistics.correlation(returns[:-1], returns[1:])
            except statistics.StatisticsError:
                autocorr = None

        regime = None
        if autocorr is not None:
            if autocorr <= -REVERSION_AUTOCORR_THRESHOLD:
                regime = "mean_reverting"
            elif autocorr >= REVERSION_AUTOCORR_THRESHOLD:
                regime = "momentum"
            else:
                regime = "neutral"

        results.append({
            "symbol": symbol,
            "sector": sector,
            "autocorr_hourly": round(autocorr, 4) if autocorr is not None else None,
            "n": len(returns),
            "regime": regime,
            "metadata": _stock_analysis_metadata(
                len(returns), max(1, len(returns)), REVERSION_MIN_HOURS, "1h", [],
                window_start, window_end,
            ),
        })

    results.sort(key=lambda r: (r["autocorr_hourly"] is None, r["autocorr_hourly"] if r["autocorr_hourly"] is not None else 0.0))
    return results


ANOMALY_MIN_BASELINE_DAYS = 10
ANOMALY_Z_THRESHOLD = 2.5


def stock_price_anomalies(_context=None) -> list[dict]:
    """Automatic price/volume anomaly detection per ticker -- idea #303,
    the internal design notes ("surface
    'something unusual happened' days automatically instead of relying on
    manual inspection"). Same daily-close bucketing as
    stock_trend_classification() (comment there explains why: the merged
    backfill+ongoing series isn't naturally daily, so bucketing by
    calendar day first avoids measuring poll-interval noise instead of a
    real daily move). "Volume" isn't included despite the idea's title --
    stock_trade_feed only covers a rolling ~2-3 days (docs/engineering-notes.md), nowhere
    near enough for a trailing-30-day baseline, while stock_price_history
    has 5+ months; scoped to price for now, volume would need its own
    design once trade-feed history is long enough.

    Flags the most recent day's return as anomalous when it's
    ANOMALY_Z_THRESHOLD standard deviations from the mean of the
    preceding (up to 30) days' returns -- a plain z-score, not a rolling
    scan of the whole history, since the ask is "what's unusual right
    now," matching stock_volatility_regime()'s "current state" framing
    rather than a historical event log. ANOMALY_MIN_BASELINE_DAYS=10
    guards against a z-score computed off too few baseline points to mean
    anything, same idiom as TREND_MIN_DAYS -- `is_anomaly`/`z_score` are
    None (not False/0) when there isn't enough baseline yet."""
    sectors, histories = _context or _stock_analysis_context()

    results = []
    for symbol, sector in sectors.items():
        history = histories[symbol]
        daily: dict[str, float] = {}
        daily_timestamps: dict[str, str] = {}
        for row in history:
            if row["price"] is not None and row["price"] > 0:
                day = row["timestamp"][:10]
                daily[day] = row["price"]
                daily_timestamps[day] = row["timestamp"]
        days_sorted = sorted(daily.keys())
        daily_prices = [daily[d] for d in days_sorted]
        window_start = daily_timestamps[days_sorted[0]] if days_sorted else None
        window_end = daily_timestamps[days_sorted[-1]] if days_sorted else None
        returns = []
        missing_days = 0
        for previous_day, current_day, previous, current in zip(days_sorted, days_sorted[1:], daily_prices, daily_prices[1:]):
            gap = (datetime.fromisoformat(current_day).date() - datetime.fromisoformat(previous_day).date()).days
            if gap != 1:
                missing_days += max(0, gap - 1)
                continue
            if previous and abs(previous) >= stats.DUST_PRICE_FLOOR:
                returns.append((current - previous) / previous)

        # Only test the latest day when its preceding calendar day exists;
        # otherwise the latest point is a gap, not a zero-return observation.
        latest_adjacent = (
            len(days_sorted) >= 2
            and (datetime.fromisoformat(days_sorted[-1]).date() - datetime.fromisoformat(days_sorted[-2]).date()).days == 1
            and bool(daily_prices[-2])
        )
        latest_return = returns[-1] if returns and latest_adjacent else None
        baseline_returns = returns[:-1][-30:] if latest_return is not None else returns[-30:]
        z_score = None
        if latest_return is not None and len(baseline_returns) >= ANOMALY_MIN_BASELINE_DAYS:
            base_stats = stats.basic_stats(baseline_returns)
            if base_stats and base_stats["stdev"]:
                z_score = round((latest_return - base_stats["avg"]) / base_stats["stdev"], 3)

        results.append({
            "symbol": symbol,
            "sector": sector,
            "date": days_sorted[-1] if days_sorted else None,
            "latest_return": round(latest_return, 5) if latest_return is not None else None,
            "z_score": z_score,
            "is_anomaly": None if z_score is None else abs(z_score) >= ANOMALY_Z_THRESHOLD,
            "metadata": _stock_analysis_metadata(len(baseline_returns), max(1, len(baseline_returns) + missing_days), ANOMALY_MIN_BASELINE_DAYS, "1d", ["missing calendar days"] if missing_days else [], window_start, window_end),
        })

    results.sort(key=lambda r: (r["z_score"] is None, -abs(r["z_score"] or 0)))
    return results


def stock_price_anomaly_history_for(symbol: str) -> list[dict]:
    """Return only historical anomalous daily returns for one stock."""
    _, histories = _stock_analysis_context()
    history = histories.get(symbol, [])
    daily: dict[str, float] = {}
    daily_timestamps: dict[str, str] = {}
    for row in history:
        if row["price"] is not None and row["price"] > 0:
            day = row["timestamp"][:10]
            daily[day] = row["price"]
            daily_timestamps[day] = row["timestamp"]
    days_sorted = sorted(daily.keys())
    daily_prices = [daily[d] for d in days_sorted]
    returns = []
    return_dates = []
    for previous_day, current_day, previous, current in zip(days_sorted, days_sorted[1:], daily_prices, daily_prices[1:]):
        gap = (datetime.fromisoformat(current_day).date() - datetime.fromisoformat(previous_day).date()).days
        if gap != 1:
            continue
        if previous and abs(previous) >= stats.DUST_PRICE_FLOOR:
            returns.append((current - previous) / previous)
            return_dates.append(current_day)

    results = []
    for j in range(len(returns)):
        baseline_returns = returns[max(0, j - 30):j]
        if len(baseline_returns) < ANOMALY_MIN_BASELINE_DAYS:
            continue
        base_stats = stats.basic_stats(baseline_returns)
        if not base_stats or not base_stats["stdev"]:
            continue
        z_score = round((returns[j] - base_stats["avg"]) / base_stats["stdev"], 3)
        if abs(z_score) >= ANOMALY_Z_THRESHOLD:
            results.append({
                "date": return_dates[j],
                "z_score": z_score,
                "is_anomaly": True,
                "latest_return": round(returns[j], 5),
            })
    return results


# Effective bid/ask spread as a fraction of price, above which a taker
# can't reasonably transact at quote. The stored liquidity_healthy/
# warning/critical flags have never fired and are blind to this (e.g.
# GLSS and NEWZ quote 60-125% wide while every other ticker sits at a
# 0.2 absolute spread) -- see the 2026-09-08 pattern report, section 2.
QUOTE_SPREAD_WIDE_PCT = 0.05
QUOTE_SPREAD_UNTRADEABLE_PCT = 0.25


def stock_quote_health() -> list[dict]:
    """Per-ticker effective bid/ask spread from the latest stock_prices
    row, classified against QUOTE_SPREAD_WIDE_PCT / _UNTRADEABLE_PCT.
    `flag` is None when the row has no usable bid/ask/price quote.
    Sorted worst-first (eff_spread desc, un-quoted last), matching
    stock_price_anomalies()'s most-extreme-first ordering. Part of the
    /api/admin/stocks/structure response."""
    results = []
    for row in latest_stock_prices():
        bid, ask, price = row.get("bid"), row.get("ask"), row.get("price")
        abs_spread = None if bid is None or ask is None else ask - bid
        eff_spread = None
        flag = None
        if abs_spread is not None and price:
            # magnitude: a crossed quote (ask < bid) is also untradeable
            eff_spread = abs(abs_spread) / price
            if eff_spread >= QUOTE_SPREAD_UNTRADEABLE_PCT:
                flag = "untradeable"
            elif eff_spread >= QUOTE_SPREAD_WIDE_PCT:
                flag = "wide"
            else:
                flag = "ok"
        results.append({
            "symbol": row["symbol"],
            "sector": row.get("sector"),
            "bid": bid,
            "ask": ask,
            "price": price,
            "abs_spread": None if abs_spread is None else round(abs_spread, 6),
            "eff_spread": None if eff_spread is None else round(eff_spread, 6),
            "flag": flag,
        })
    results.sort(key=lambda r: (r["eff_spread"] is None, -(r["eff_spread"] or 0.0)))
    return results


# --- Baselines / SPC -------------------------------------------------------
# the internal design notes.

# Bucket A: game constants observed to hold with ~zero variance for five
# weeks (2026-09-08 pattern report, sections 2/3/5/9). These bands are
# frozen permanently -- more data doesn't move a constant, it only confirms
# it. Re-set only on a deliberate, confirmed upstream change.
_BASELINE_INVARIANTS = {
    ("slippage.abs_pct", "market"): (0.00250, 0.00291),
    ("persona.buy_share", "noise"): (0.494, 0.514),
    ("persona.buy_share", "dayTrader"): (0.489, 0.509),
    ("quote.standard_spread_share", "market"): (0.85, 1.0),
    ("pool.pinned_share", "market"): (0.85, 1.0),
    ("impact.law_slope", "market"): (0.85, 1.15),
}
# Bucket C: non-stationary by nature -- the level and its rate of change ARE
# the signal, so these get a rolling reference band and never alarm.
_BASELINE_ROLLING_METRICS = {"persona.buy_share", "market.total_cap", "market.breadth_up_share"}

BASELINE_TRADE_WINDOW_DAYS = 7
BASELINE_MIN_SAMPLES = 4
BASELINE_SEED_BAND_PCT = 0.25
BASELINE_SAMPLE_LIMIT = 90
BASELINE_WARN_RATIO = 1.0
BASELINE_BREACH_RATIO = 1.5
# Minimum non-penny directional trades before a buy-share observation is
# trustworthy -- same spirit as stock_persona_daily_activity()'s n>=20 gate,
# raised because this window is 7 days rather than one.
BASELINE_MIN_DIRECTIONAL = 100


def _baseline_bucket(metric: str, scope: str) -> str:
    if (metric, scope) in _BASELINE_INVARIANTS:
        return "A"
    return "C" if metric in _BASELINE_ROLLING_METRICS else "B"


def _baseline_mode(metric: str, scope: str) -> str:
    return "rolling" if _baseline_bucket(metric, scope) == "C" else "frozen"


def _baseline_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def stock_baseline_observations(_context=None) -> list[dict]:
    """Current value of every tracked metric, as
    [{metric, scope, bucket, mode, observed}]. One 7-day aggregate over
    stock_trade_feed covers every persona/short/slippage figure (index-driven
    range scan on idx_stock_trade_feed_at, collapsed to ~15 group rows before
    Python sees them); the rest reuses the helpers that already back the
    Structure/Overview panels rather than inventing a second query strategy.

    Directions come from the `side` column throughout -- never
    sign(price_after - price), which is a sign-inverted slippage quote (#453).
    """
    now = datetime.now(timezone.utc)
    since = (now - timedelta(days=BASELINE_TRADE_WINDOW_DAYS)) \
        .isoformat(timespec="milliseconds").replace("+00:00", "Z")
    day_ago = (now - timedelta(days=1)).isoformat(timespec="milliseconds").replace("+00:00", "Z")
    penny = tuple(sorted(STOCK_PENNY_SYMBOLS))
    penny_ph = ",".join("?" for _ in penny)

    with get_conn() as conn:
        rows_24h = conn.execute(
            "SELECT COUNT(*) AS c FROM stock_trade_feed WHERE at >= ?", (day_ago,)
        ).fetchone()["c"]
        agg = conn.execute(
            f"""
            SELECT trader_type,
                   COUNT(*) AS n,
                   SUM(CASE WHEN symbol NOT IN ({penny_ph}) AND side IN ('buy','sell')
                            THEN 1 ELSE 0 END) AS dir_n,
                   SUM(CASE WHEN symbol NOT IN ({penny_ph}) AND side = 'buy'
                            THEN 1 ELSE 0 END) AS buy_n,
                   AVG(CASE WHEN price > 0 AND price_after IS NOT NULL
                            THEN ABS(price_after - price) / price END) AS slip
            FROM stock_trade_feed
            WHERE at >= ?
            GROUP BY trader_type
            """,  # noqa: S608 - placeholders only, no interpolated user input
            (*penny, *penny, since),
        ).fetchall()

    by_type = {r["trader_type"]: r for r in agg}
    out: list[dict] = []

    def add(metric: str, scope: str, observed):
        out.append({
            "metric": metric,
            "scope": scope,
            "bucket": _baseline_bucket(metric, scope),
            "mode": _baseline_mode(metric, scope),
            "observed": None if observed is None else float(observed),
        })

    # --- feed quality first: everything below is only trustworthy if this is
    add("feed.rows_per_day", "market", rows_24h)
    add("feed.poll_coverage_pct", "trades", stock_poll_quality("trades").get("coverage_pct"))

    # --- execution slippage (bucket A): notional-free, row-weighted mean of
    # |price_after - price| / price across every AI persona fill.
    slip_num = sum((by_type[t]["slip"] or 0) * by_type[t]["n"] for t in AI_PERSONA_TRADER_TYPES if t in by_type)
    slip_den = sum(by_type[t]["n"] for t in AI_PERSONA_TRADER_TYPES if t in by_type)
    add("slippage.abs_pct", "market", (slip_num / slip_den) if slip_den else None)

    # --- per-persona behaviour
    for persona in AI_PERSONA_TRADER_TYPES:
        r = by_type.get(persona)
        add("persona.trades_per_day", persona, (r["n"] / BASELINE_TRADE_WINDOW_DAYS) if r else None)
        share = None
        if r and (r["dir_n"] or 0) >= BASELINE_MIN_DIRECTIONAL:
            share = r["buy_n"] / r["dir_n"]
        add("persona.buy_share", persona, share)

    for event, metric in (("short_open", "short.opens_per_day"), ("short_close", "short.closes_per_day")):
        r = by_type.get(event)
        add(metric, "market", (r["n"] / BASELINE_TRADE_WINDOW_DAYS) if r else None)

    add("flow.player_imbalance", "market", stock_player_order_flow()["overall"]["imbalance"])

    # --- quote / pool invariants and market-level trend signals
    latest = latest_stock_prices()
    if latest:
        add("quote.standard_spread_share", "market",
            sum(1 for r in latest if r.get("spread") == 0.2) / len(latest))
        add("pool.pinned_share", "market",
            sum(1 for r in latest if r.get("liquidity_percent") == 100.0
                and r.get("token_reserve_percent") == 100.0) / len(latest))
    members = stock_index_members()
    index_latest = [r for r in latest if r["symbol"] in members]   # market.* = the index stocks only
    if index_latest:
        add("market.total_cap", "market", sum(r.get("market_cap") or 0 for r in index_latest))
        add("market.breadth_up_share", "market",
            sum(1 for r in index_latest if (r.get("change_percent") or 0) > 0) / len(index_latest))

    # --- impact law: median realized impact / participation over the current
    # whale window (the ~1:1 law from #458's _impact_law_fields).
    residuals = [t["impact_residual"] for t in stock_whale_trades()["trades"] if t.get("impact_residual")]
    add("impact.law_slope", "market", statistics.median(residuals) if residuals else None)

    # --- per-symbol statistical baselines, from one shared history snapshot
    context = _context or _stock_analysis_context()
    for r in stock_volatility_regime(context):
        add("vol.realized_pct_hr", r["symbol"],
            None if r["recent_stdev"] is None else r["recent_stdev"] * 100)
    for r in stock_reversion_regime(context):
        add("reversion.autocorr_hourly", r["symbol"], r["autocorr_hourly"])

    return out


def _baseline_band(values: list[float]) -> tuple[float, float, float]:
    """(center, lower, upper) from past clean observations. Under
    BASELINE_MIN_SAMPLES there isn't enough to estimate spread, so seed a
    +/-25% band; above it, mean +/- 3 sigma with sigma floored at 1% of the
    mean so a perfectly constant metric still gets a usable band."""
    center = sum(values) / len(values)
    floor = max(abs(center) * 0.01, 1e-9)
    if len(values) >= BASELINE_MIN_SAMPLES:
        half = 3 * max(statistics.stdev(values), floor)
    else:
        half = max(abs(center) * BASELINE_SEED_BAND_PCT, floor)
    return center, center - half, center + half


def _latest_baselines(conn) -> dict:
    rows = conn.execute(
        """
        SELECT b.* FROM stock_baselines b
        JOIN (
            SELECT metric, scope, MAX(computed_at) AS m FROM stock_baselines GROUP BY metric, scope
        ) latest ON b.metric = latest.metric AND b.scope = latest.scope AND b.computed_at = latest.m
        """
    ).fetchall()
    return {(r["metric"], r["scope"]): dict(r) for r in rows}


def stock_baseline_recompute(now: str | None = None, _observations=None) -> int:
    """Weekly job: re-estimate every bucket-B and bucket-C baseline from the
    metric's own past check observations and APPEND a new stock_baselines row.
    Bucket A is untouched -- those are game constants, not estimates.

    Two guards keep a baseline from blinding itself: rows already flagged
    `breach` are excluded from the sample (otherwise an anomaly slowly drags
    the baseline onto itself and stops being an anomaly), and one recompute
    may not move baseline_value further than 1 sigma from the previous row.

    Returns the number of baseline rows appended."""
    now = now or _baseline_now()
    observations = _observations if _observations is not None else stock_baseline_observations()
    appended = 0
    with get_conn() as conn:
        previous = _latest_baselines(conn)
        for obs in observations:
            metric, scope = obs["metric"], obs["scope"]
            if (metric, scope) in _BASELINE_INVARIANTS:
                continue
            samples = conn.execute(
                """
                SELECT observed, checked_at FROM baseline_checks
                WHERE metric = ? AND scope = ? AND status != 'breach' AND observed IS NOT NULL
                ORDER BY checked_at DESC LIMIT ?
                """,
                (metric, scope, BASELINE_SAMPLE_LIMIT),
            ).fetchall()
            values = [r["observed"] for r in samples]
            window_start = min((r["checked_at"] for r in samples), default=now)
            window_end = max((r["checked_at"] for r in samples), default=now)
            if not values:
                if obs["observed"] is None:
                    continue
                values, window_start, window_end = [obs["observed"]], now, now

            center, lower, upper = _baseline_band(values)
            prev = previous.get((metric, scope))
            if prev and prev["baseline_value"] is not None and len(values) >= BASELINE_MIN_SAMPLES:
                # hysteresis: cap one recompute's move at ~1 stdev
                step = max(statistics.stdev(values), abs(center) * 0.01, 1e-9)
                clamped = min(max(center, prev["baseline_value"] - step), prev["baseline_value"] + step)
                lower, upper = lower + (clamped - center), upper + (clamped - center)
                center = clamped

            conn.execute(
                """
                INSERT OR IGNORE INTO stock_baselines
                (metric, scope, computed_at, baseline_value, lower, upper,
                 window_start, window_end, mode, sample_n)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (metric, scope, now, center, lower, upper,
                 window_start, window_end, obs["mode"], len(values)),
            )
            appended += 1
    return appended


def _baseline_status(observed, baseline: dict) -> tuple[float | None, str]:
    """(ratio, status) for one observation against its baseline row. ratio is
    the observation's distance from the baseline in half-bands, so 1.0 is
    exactly the band edge regardless of whether the band came from a frozen
    constant or an estimated sigma."""
    if observed is None or baseline is None or baseline.get("baseline_value") is None:
        return None, "ok"
    half = ((baseline["upper"] or 0) - (baseline["lower"] or 0)) / 2
    if not half:
        return None, "ok"
    ratio = (observed - baseline["baseline_value"]) / half
    if baseline["mode"] == "rolling":
        # bucket C: the value IS the signal, the band is context only
        return ratio, "ok"
    magnitude = abs(ratio)
    if magnitude <= BASELINE_WARN_RATIO:
        return ratio, "ok"
    return ratio, "warn" if magnitude <= BASELINE_BREACH_RATIO else "breach"


def stock_baseline_check(now: str | None = None, _observations=None) -> list[dict]:
    """Daily job: observe every metric, compare it against the baseline row
    that is live right now, and append a baseline_checks row. Bucket-A
    baselines are materialized here on first sight so a frozen constant is
    auditable in stock_baselines like any estimated band.

    A metric with no baseline yet records status 'ok' with a NULL ratio --
    that first check is exactly what seeds the first recompute."""
    now = now or _baseline_now()
    observations = _observations if _observations is not None else stock_baseline_observations()
    results = []
    with get_conn() as conn:
        baselines = _latest_baselines(conn)
        for obs in observations:
            key = (obs["metric"], obs["scope"])
            if key in _BASELINE_INVARIANTS and key not in baselines:
                lower, upper = _BASELINE_INVARIANTS[key]
                conn.execute(
                    """
                    INSERT OR IGNORE INTO stock_baselines
                    (metric, scope, computed_at, baseline_value, lower, upper,
                     window_start, window_end, mode, sample_n)
                    VALUES (?, ?, ?, ?, ?, ?, NULL, NULL, 'frozen', 0)
                    """,
                    (*key, now, (lower + upper) / 2, lower, upper),
                )
                baselines[key] = {
                    "metric": key[0], "scope": key[1], "computed_at": now,
                    "baseline_value": (lower + upper) / 2, "lower": lower, "upper": upper,
                    "window_start": None, "window_end": None, "mode": "frozen", "sample_n": 0,
                }
            baseline = baselines.get(key)
            ratio, status = _baseline_status(obs["observed"], baseline)
            conn.execute(
                """
                INSERT OR IGNORE INTO baseline_checks
                (metric, scope, checked_at, observed, baseline, z_or_ratio, status)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (*key, now, obs["observed"],
                 baseline["baseline_value"] if baseline else None, ratio, status),
            )
            results.append({**obs, "checked_at": now, "z_or_ratio": ratio, "status": status,
                            "baseline": baseline["baseline_value"] if baseline else None})
    return results


_BASELINE_STATUS_ORDER = {"breach": 0, "warn": 1, "ok": 2}


def stock_baselines_status() -> dict:
    """Latest check per (metric, scope) joined to the baseline it was checked
    against -- backs GET /api/admin/stocks/health and the Health tab's
    Baselines panel. Sorted worst-first (breach, warn, ok), matching
    stock_quote_health()/stock_price_anomalies()' most-extreme-first ordering.
    Reads only the two SPC tables; it does NOT recompute anything, so the
    route stays cheap."""
    with get_conn() as conn:
        checks = conn.execute(
            """
            SELECT c.* FROM baseline_checks c
            JOIN (
                SELECT metric, scope, MAX(checked_at) AS m FROM baseline_checks GROUP BY metric, scope
            ) latest ON c.metric = latest.metric AND c.scope = latest.scope AND c.checked_at = latest.m
            """
        ).fetchall()
        baselines = _latest_baselines(conn)
        # Trailing sparkline history. One check per metric per day over ~20
        # metrics, so a full scan + Python slice is cheaper than an index.
        history: dict[tuple[str, str], list[float]] = {}
        for h in conn.execute(
            "SELECT metric, scope, observed FROM baseline_checks "
            "WHERE observed IS NOT NULL ORDER BY checked_at ASC"
        ):
            history.setdefault((h["metric"], h["scope"]), []).append(h["observed"])

    rows = []
    for c in checks:
        key = (c["metric"], c["scope"])
        b = baselines.get(key) or {}
        rows.append({
            "metric": c["metric"],
            "scope": c["scope"],
            "bucket": _baseline_bucket(*key),
            "mode": b.get("mode") or _baseline_mode(*key),
            "observed": c["observed"],
            "baseline": c["baseline"],
            "lower": b.get("lower"),
            "upper": b.get("upper"),
            "ratio": c["z_or_ratio"],
            "history": history.get(key, [])[-30:],
            "status": c["status"],
            "sample_n": b.get("sample_n"),
            "checked_at": c["checked_at"],
            "computed_at": b.get("computed_at"),
        })
    rows.sort(key=lambda r: (
        _BASELINE_STATUS_ORDER.get(r["status"], 3),
        -abs(r["ratio"]) if r["ratio"] is not None else 0.0,
        r["metric"], r["scope"],
    ))
    return {
        "as_of": max((r["checked_at"] for r in rows), default=None),
        "breach_count": sum(1 for r in rows if r["status"] == "breach"),
        "warn_count": sum(1 for r in rows if r["status"] == "warn"),
        "rows": rows,
    }


def stock_structure() -> dict:
    """Compute all Structure panels from one shared history snapshot."""
    context = _stock_analysis_context()
    return {
        "correlation": stock_returns_correlation(context),
        "volatility": stock_volatility_regime(context),
        "trend": stock_trend_classification(context),
        "reversion": stock_reversion_regime(context),
        "anomalies": stock_price_anomalies(context),
    }


def stock_health() -> dict:
    """Everything the Stock Terminal's Health tab shows -- the "is anything
    broken" panels, split out of stock_structure()'s analysis panels."""
    return {
        "quote_health": stock_quote_health(),
        "baselines": stock_baselines_status(),
    }


def stock_market_situation() -> dict:
    """One-screen market-situation summary for the Stock Terminal overview:
    breadth, volatility regime, quote-health alert count, short-interest
    posture, market-cap level/trend, top-3 concentration, and a rule-based
    verdict. Composed entirely from the helpers that already back the
    individual Structure/Overview panels -- no new query strategy. Breadth
    reuses stock_market_heatmap() rather than a bespoke 2-window query; if
    that ever shows up in profiling, a focused query is the swap. Backs
    /api/admin/stocks/situation. Breadth, market cap and concentration
    cover the current index members (stock_index_members()) only."""
    members = stock_index_members()
    heatmap = [t for t in stock_market_heatmap() if t["ticker"] in members]
    vol = stock_volatility_regime()
    quote = stock_quote_health()
    shorts = stock_short_interest()["overall"]
    index = stock_index_history()
    latest = [r for r in latest_stock_prices() if r["symbol"] in members]

    # --- breadth ---
    def _count_dir(key: str) -> tuple[int, int]:
        up = sum(1 for t in heatmap if (t.get(key) or 0) > 0)
        down = sum(1 for t in heatmap if (t.get(key) or 0) < 0)
        return up, down

    adv30, dec30 = _count_dir("pct_change_30d")
    adv7, dec7 = _count_dir("pct_change_7d")

    latest_price_by_symbol = {r["symbol"]: r["price"] for r in latest}
    cutoff = (datetime.now(timezone.utc) - timedelta(days=30)).isoformat(timespec="milliseconds").replace("+00:00", "Z")
    with get_conn() as conn:
        mean_rows = conn.execute(
            "SELECT symbol, AVG(price) AS mean_price FROM stock_prices "
            "WHERE fetched_at >= ? AND price IS NOT NULL GROUP BY symbol",
            (cutoff,),
        ).fetchall()
    above_mean = sum(
        1 for r in mean_rows
        if r["mean_price"]
        and (lp := latest_price_by_symbol.get(r["symbol"])) is not None
        and lp > r["mean_price"]
    )
    breadth = {
        "total": len(heatmap),
        "advancers_30d": adv30, "decliners_30d": dec30,
        "advancers_7d": adv7, "decliners_7d": dec7,
        "above_30d_mean": above_mean,
    }

    # --- volatility regime (market-wide) ---
    turbulent = sum(1 for v in vol if v.get("regime") == "turbulent")
    calm = sum(1 for v in vol if v.get("regime") == "calm")
    vol_label = "turbulent" if turbulent >= 3 else "elevated" if turbulent >= 1 else "calm"
    volatility = {"turbulent_count": turbulent, "calm_count": calm, "label": vol_label}

    # --- quote-health alerts (from stock_quote_health) ---
    flagged = [q for q in quote if q.get("flag") in ("wide", "untradeable")]
    quote_alerts = {"count": len(flagged), "symbols": [q["symbol"] for q in flagged]}

    # --- short-interest posture ---
    imb = shorts.get("event_imbalance")
    si_label = (
        "balanced" if imb is None or abs(imb) < 0.1
        else "net covering" if imb > 0
        else "net opening"
    )
    short_interest = {
        "open_count": shorts.get("open_count", 0),
        "close_count": shorts.get("close_count", 0),
        "event_imbalance": imb,
        "label": si_label,
    }

    # --- market cap level + 30d change ---
    points = [p for p in index if p.get("total_market_cap")]
    mc_latest = mc_change = mc_as_of = None
    if points:
        last = points[-1]
        mc_latest, mc_as_of = last["total_market_cap"], last["fetched_at"]
        target = datetime.fromisoformat(last["fetched_at"].replace("Z", "+00:00")) - timedelta(days=30)
        prior = points[0]
        for p in points:
            if datetime.fromisoformat(p["fetched_at"].replace("Z", "+00:00")) <= target:
                prior = p
            else:
                break
        if prior["total_market_cap"]:
            mc_change = (mc_latest - prior["total_market_cap"]) / prior["total_market_cap"] * 100
    market_cap = {
        "latest": mc_latest,
        "change_30d_pct": round(mc_change, 2) if mc_change is not None else None,
        "as_of": mc_as_of,
    }

    # --- top-3 market-cap concentration ---
    ranked = sorted(latest, key=lambda r: r.get("market_cap") or 0.0, reverse=True)
    total_cap = sum(r.get("market_cap") or 0.0 for r in latest)
    top3_cap = sum(r.get("market_cap") or 0.0 for r in ranked[:3])
    concentration = {
        "top3_pct": round(top3_cap / total_cap * 100, 1) if total_cap else None,
        "top3_symbols": [r["symbol"] for r in ranked[:3]],
    }

    # --- rule-based verdict ---
    drivers_bull: list[str] = []
    drivers_bear: list[str] = []
    bull = bear = 0
    if adv30 > dec30:
        bull += 1
        drivers_bull.append(f"breadth positive ({adv30} up / {dec30} down, 30d)")
    elif dec30 > adv30:
        bear += 1
        drivers_bear.append(f"breadth negative ({adv30} up / {dec30} down, 30d)")
    if mc_change is not None and mc_change >= 2:
        bull += 1
        drivers_bull.append(f"market cap +{mc_change:.1f}% / 30d")
    elif mc_change is not None and mc_change <= -2:
        bear += 1
        drivers_bear.append(f"market cap {mc_change:.1f}% / 30d")
    if vol_label == "calm":
        bull += 1
        drivers_bull.append("volatility calm")
    elif vol_label == "turbulent":
        bear += 1
        drivers_bear.append("volatility turbulent")
    if imb is not None and imb <= -0.15:
        bear += 1
        drivers_bear.append("short interest net opening")
    elif si_label == "balanced":
        drivers_bull.append("short interest light")  # context only, unscored

    score = bull - bear
    stance = (
        "Bullish" if score >= 2
        else "Bearish" if score <= -2
        else "Cautious" if score == -1
        else "Neutral"
    )

    watch: list[str] = []
    if quote_alerts["count"]:
        n = quote_alerts["count"]
        watch.append(f"{n} quote-broken ticker{'' if n == 1 else 's'} ({', '.join(quote_alerts['symbols'])})")
    if concentration["top3_pct"] and concentration["top3_pct"] >= 50:
        watch.append(f"top 3 names = {concentration['top3_pct']:.0f}% of market cap")

    lead = drivers_bear if score < 0 else drivers_bull
    off = drivers_bull if score < 0 else drivers_bear
    parts = []
    if lead:
        parts.append("; ".join(lead[:3]).capitalize())
    if off:
        parts.append("Offsetting: " + "; ".join(off[:2]))
    if watch:
        parts.append("Watch: " + "; ".join(watch))
    rationale = (". ".join(p.rstrip(".") for p in parts) + ".") if parts else "Not enough data for a verdict yet."

    return {
        "breadth": breadth,
        "volatility": volatility,
        "quote_alerts": quote_alerts,
        "short_interest": short_interest,
        "market_cap": market_cap,
        "concentration": concentration,
        "verdict": {"stance": stance, "rationale": rationale, "score": score},
    }


def _latest_price_in_table(conn, table: str, time_col: str, at_or_before: str | None = None) -> dict:
    """Latest {symbol: (at, price)} within a single table, using that
    table's own (symbol, time_col) index -- see stock_market_heatmap()'s
    docstring for why this replaced a UNION-then-subquery approach."""
    where_sql = f"WHERE {time_col} <= ?" if at_or_before is not None else ""
    params = (at_or_before,) if at_or_before is not None else ()
    rows = conn.execute(
        f"""
        SELECT t.symbol, t.{time_col} AS at, t.price
        FROM {table} t
        JOIN (
            SELECT symbol, MAX({time_col}) AS m FROM {table} {where_sql} GROUP BY symbol
        ) latest ON t.symbol = latest.symbol AND t.{time_col} = latest.m
        """,  # noqa: S608 - table/time_col/where_sql are fixed literals, not user input
        params,
    ).fetchall()
    return {r["symbol"]: (r["at"], r["price"]) for r in rows}


def _first_price_in_table(conn, table: str, time_col: str) -> dict:
    """Earliest {symbol: (at, price)} within a single table -- counterpart
    to _latest_price_in_table above."""
    rows = conn.execute(
        f"""
        SELECT t.symbol, t.{time_col} AS at, t.price
        FROM {table} t
        JOIN (
            SELECT symbol, MIN({time_col}) AS m FROM {table} GROUP BY symbol
        ) first ON t.symbol = first.symbol AND t.{time_col} = first.m
        """  # noqa: S608 - table/time_col are fixed literals, not user input
    ).fetchall()
    return {r["symbol"]: (r["at"], r["price"]) for r in rows}


def _merge_latest(*sources: dict) -> dict:
    """Merge several {symbol: (at, price)} dicts, keeping whichever entry
    has the latest `at` per symbol (string comparison, same ISO-ish
    timestamp convention used throughout this file)."""
    merged: dict = {}
    for source in sources:
        for symbol, (at, price) in source.items():
            if symbol not in merged or at > merged[symbol][0]:
                merged[symbol] = (at, price)
    return merged


def stock_market_heatmap() -> list[dict]:
    """Real MarketHeatmap parity for the Stock dashboard -- same
    batched-per-window query strategy as market_heatmap() (one query per
    timeframe window across every ticker, not one query per ticker per
    window -- see issue #172, the same mistake already fixed once for the
    token version). Two differences from market_heatmap():

    - Source is stock_price_history merged with stock_prices (each queried
      separately via _latest_price_in_table/_first_price_in_table below,
      then combined in Python -- NOT a SQL UNION, which would force SQLite
      to materialize a temp b-tree before it could use either table's
      index; confirmed via EXPLAIN QUERY PLAN and a ~7x slowdown at real
      scale, the same incident shape as issues #172/#184/#157) -- the
      7D/30D windows need the backfilled depth, which only
      stock_price_history has (stock_prices alone is only as deep as
      ongoing polling).
    - Tile size uses market_cap (populated into HeatmapTile's existing
      liquidity_elix field/key -- no new frontend type needed), not
      liquidity_elix in the literal token sense. Arguably more correct
      for a stock heatmap than the crypto side's liquidity-based sizing
      -- real stock-market heatmaps (Finviz etc.) size by market cap."""
    now = datetime.now(timezone.utc)

    # float hours, not int: the 10MIN/30MIN windows aren't whole hours and
    # timedelta already takes a float, so widening the annotation is the
    # entire change -- no second helper, no churn on the twelve whole-hour
    # calls below.
    def cutoff(hours: float) -> str:
        return (now - timedelta(hours=hours)).isoformat(timespec="milliseconds").replace("+00:00", "Z")

    # Day counts must match frontend/src/lib/timeframe.ts's windowMs values
    # exactly (3M = 90d, 6M = 182d, 1Y = 365d), so a heatmap tile and a price
    # chart on the same key cover the same span.
    windows = [
        ("pct_change_10min", cutoff(10 / 60)),
        ("pct_change_30min", cutoff(30 / 60)),
        ("pct_change_1h", cutoff(1)),
        ("pct_change_3h", cutoff(3)),
        ("pct_change_6h", cutoff(6)),
        ("pct_change_12h", cutoff(12)),
        ("pct_change_1d", cutoff(24)),
        ("pct_change_7d", cutoff(24 * 7)),
        ("pct_change_30d", cutoff(24 * 30)),
        ("pct_change_60d", cutoff(24 * 60)),
        ("pct_change_3m", cutoff(24 * 90)),
        ("pct_change_6m", cutoff(24 * 182)),
        ("pct_change_1y", cutoff(24 * 365)),
    ]

    def latest_price_by_symbol(conn, at_or_before: str | None = None) -> dict:
        history = _latest_price_in_table(conn, "stock_price_history", "timestamp", at_or_before)
        prices = _latest_price_in_table(conn, "stock_prices", "fetched_at", at_or_before)
        return _merge_latest(history, prices)

    def first_price_by_symbol(conn) -> dict:
        history = _first_price_in_table(conn, "stock_price_history", "timestamp")
        prices = _first_price_in_table(conn, "stock_prices", "fetched_at")
        # First-ever price per symbol: keep whichever table's row is
        # OLDER (earliest `at`), the opposite tiebreak from _merge_latest --
        # stock_price_history is deep backfilled history, so its point is
        # almost always the true first one, but this stays correct even if
        # stock_prices somehow has an earlier row for a given symbol.
        merged: dict = {}
        for source in (history, prices):
            for symbol, (at, price) in source.items():
                if symbol not in merged or at < merged[symbol][0]:
                    merged[symbol] = (at, price)
        return merged

    with get_conn() as conn:
        latest_snapshot = conn.execute(
            """
            SELECT sp.symbol, sp.name, sp.price, sp.market_cap AS liquidity_elix
            FROM stock_prices sp
            JOIN (
                SELECT symbol, MAX(fetched_at) AS m FROM stock_prices GROUP BY symbol
            ) l ON sp.symbol = l.symbol AND sp.fetched_at = l.m
            """
        ).fetchall()

        current_by_symbol = latest_price_by_symbol(conn)
        window_by_symbol = {key: latest_price_by_symbol(conn, c) for key, c in windows}
        first_by_symbol = first_price_by_symbol(conn)

        def window_pct_change(symbol: str, key: str) -> float | None:
            current = current_by_symbol.get(symbol)
            then = window_by_symbol[key].get(symbol)
            if not current or not then or current[0] == then[0]:
                return None
            return stats.pct_change([then[1], current[1]])

        def all_time_pct_change(symbol: str) -> float | None:
            current = current_by_symbol.get(symbol)
            first = first_by_symbol.get(symbol)
            if not current or not first:
                return None
            return stats.pct_change([first[1], current[1]])

        result = []
        for row in latest_snapshot:
            symbol = row["symbol"]
            entry = {
                "ticker": symbol,
                "name": row["name"] or symbol,
                "price": row["price"],
                "liquidity_elix": row["liquidity_elix"],
            }
            for key, _ in windows:
                entry[key] = window_pct_change(symbol, key)
            entry["pct_change_all"] = all_time_pct_change(symbol)
            result.append(entry)
    return result


def token_creation_events(limit: int = 200) -> list[dict]:
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT * FROM token_creation_events ORDER BY created_at DESC LIMIT ?", (limit,)
        ).fetchall()
    return [dict(r) for r in rows]


def latest_token_detail(tickers: list[str] | None = None) -> list[dict]:
    """Most recent token_detail row per ticker. Pass `tickers` (e.g.
    config.WATCHED_TOKENS) to scope this to a specific list -- the
    /api/watchlist/tokens route this was originally added for is gone;
    nothing currently calls this with a `tickers` filter, but the scoping
    behavior is kept for any future caller that wants less than the full
    universe. Omit (or pass an empty list) to get every ticker ever
    swept -- that's what /api/admin/tracking's admin_tracking() route
    calls this for, and it's also what db.market_heatmap() wants, though
    market_heatmap() does not call this function itself."""
    with get_conn() as conn:
        if tickers:
            placeholders = ",".join("?" for _ in tickers)
            rows = conn.execute(
                f"""
                SELECT td.* FROM token_detail td
                JOIN (
                    SELECT ticker, MAX(fetched_at) AS m FROM token_detail
                    WHERE ticker IN ({placeholders})
                    GROUP BY ticker
                ) latest ON td.ticker = latest.ticker AND td.fetched_at = latest.m
                ORDER BY td.pool_elix DESC
                """,  # noqa: S608 - placeholders are bound params, not interpolated values
                tickers,
            ).fetchall()
        else:
            rows = conn.execute(
                """
                SELECT td.* FROM token_detail td
                JOIN (
                    SELECT ticker, MAX(fetched_at) AS m FROM token_detail GROUP BY ticker
                ) latest ON td.ticker = latest.ticker AND td.fetched_at = latest.m
                ORDER BY td.pool_elix DESC
                """
            ).fetchall()
    return [dict(r) for r in rows]


def latest_token_detail_for(ticker: str) -> dict | None:
    """Full latest token_detail row (every column) for one ticker, for the
    /token/<ticker> detail page."""
    with get_conn() as conn:
        row = conn.execute(
            "SELECT * FROM token_detail WHERE ticker = ? ORDER BY fetched_at DESC LIMIT 1",
            (ticker,),
        ).fetchone()
    return dict(row) if row else None


def dex_trades_for_ticker(ticker: str, limit: int = 500) -> list[dict]:
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT * FROM dex_feed WHERE ticker = ? ORDER BY at DESC LIMIT ?",
            (ticker, limit),
        ).fetchall()
    return [dict(r) for r in rows]


def dex_trades_for_ticker_and_trader(ticker: str, trader: str, limit: int = 2000) -> list[dict]:
    # DESC + LIMIT then reverse -- not ORDER BY at LIMIT -- so a
    # heavy-trading owner over the app's whole collection window gets the
    # most recent `limit` rows, not silently truncated to the oldest ones
    # once their trade count exceeds `limit` (found in review of #373).
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT * FROM dex_feed WHERE ticker = ? AND trader = ? COLLATE NOCASE ORDER BY at DESC LIMIT ?",
            (ticker, trader, limit),
        ).fetchall()
    return [dict(r) for r in reversed(rows)]


def dex_trades_for_ticker_buyback(ticker: str, limit: int = 2000) -> list[dict]:
    # Same DESC-then-reverse fix as dex_trades_for_ticker_and_trader above.
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT * FROM dex_feed WHERE ticker = ? AND buyback = 1 ORDER BY at DESC LIMIT ?",
            (ticker, limit),
        ).fetchall()
    return [dict(r) for r in reversed(rows)]


def earliest_dex_trade_at(ticker: str) -> str | None:
    with get_conn() as conn:
        row = conn.execute("SELECT MIN(at) AS m FROM dex_feed WHERE ticker = ?", (ticker,)).fetchone()
    return row["m"] if row else None


def dex_trades_for_trader(trader: str, limit: int = 500) -> list[dict]:
    where, params = alias_where(alias_set(trader), "trader", "at")
    with get_conn() as conn:
        rows = conn.execute(
            f"SELECT * FROM dex_feed WHERE {where} ORDER BY at DESC LIMIT ?",
            (*params, limit),
        ).fetchall()
    return [dict(r) for r in rows]


def elix_trades_for_trader(trader: str, limit: int = 500) -> list[dict]:
    where, params = alias_where(alias_set(trader), "trader", "at")
    with get_conn() as conn:
        rows = conn.execute(
            f"SELECT * FROM elix_feed WHERE {where} ORDER BY at DESC LIMIT ?",
            (*params, limit),
        ).fetchall()
    return [dict(r) for r in rows]


def feed_page(
    ticker: str | None,
    trader: str | None,
    page: int,
    limit: int,
    since: str | None = None,
    until: str | None = None,
) -> tuple[list[dict], int]:
    """Paginated, filterable merge of dex_feed + elix_feed + token_creation_events
    for the /feed page, newest first. `ticker="ELIX"` (case-insensitive) selects
    elix_feed rows only -- ELIX is filterable exactly like any other
    ticker, it just happens to only exist in that one table. Any other
    `ticker` selects dex_feed + token_creation_events rows for that ticker
    only. No `ticker` selects all three, merged. `trader` (case-insensitive
    exact match) narrows to that trader's rows in whichever table(s)
    `ticker` already selected -- token_creation_events rows have no
    trader, so they're excluded entirely whenever a `trader` filter is
    active. `since`/`until` (optional ISO8601 strings) narrow to
    `at >= since` / `at <= until` -- safe as plain string comparison since
    every `at` value is written as `datetime...isoformat()`-style UTC (see
    poller.py), which sorts lexicographically same as chronologically.
    Returns (rows, total_matching_rows) so the caller can paginate without
    a second round trip. `page`/`limit` must already be validated by the
    caller (page >= 1, limit within an allowed range)."""
    include_dex = ticker is None or ticker.upper() != "ELIX"
    include_elix = ticker is None or ticker.upper() == "ELIX"
    # token_creation_events rows have no trader -- a trader filter can
    # never match them, so skip the source entirely rather than emit a
    # WHERE clause that always excludes everything.
    include_creation = trader is None and (ticker is None or ticker.upper() != "ELIX")

    # Expand the trader filter across an approved rename alias set, same as
    # dex_trades_for_trader / elix_trades_for_trader.
    trader_sql, trader_params = (
        alias_where(alias_set(trader), "trader", "at") if trader is not None else (None, [])
    )

    dex_where, dex_params = [], []
    if ticker is not None and include_dex:
        dex_where.append("ticker = ? COLLATE NOCASE")
        dex_params.append(ticker)
    if trader_sql is not None:
        dex_where.append(trader_sql)
        dex_params.extend(trader_params)
    if since is not None:
        dex_where.append("at >= ?")
        dex_params.append(since)
    if until is not None:
        dex_where.append("at <= ?")
        dex_params.append(until)
    dex_where_sql = ("WHERE " + " AND ".join(dex_where)) if dex_where else ""

    elix_where, elix_params = [], []
    if trader_sql is not None:
        elix_where.append(trader_sql)
        elix_params.extend(trader_params)
    if since is not None:
        elix_where.append("at >= ?")
        elix_params.append(since)
    if until is not None:
        elix_where.append("at <= ?")
        elix_params.append(until)
    elix_where_sql = ("WHERE " + " AND ".join(elix_where)) if elix_where else ""

    creation_where, creation_params = [], []
    if ticker is not None and include_creation:
        creation_where.append("ticker = ? COLLATE NOCASE")
        creation_params.append(ticker)
    if since is not None:
        creation_where.append("created_at >= ?")
        creation_params.append(since)
    if until is not None:
        creation_where.append("created_at <= ?")
        creation_params.append(until)
    creation_where_sql = ("WHERE " + " AND ".join(creation_where)) if creation_where else ""

    dex_select = (
        "SELECT at, trader, side, ticker, token_amount, elix_amount, price, "
        "anonymous, buyback, NULL AS elix, NULL AS cash, 'dex' AS kind "
        f"FROM dex_feed {dex_where_sql}"
    )
    elix_select = (
        "SELECT at, trader, side, 'ELIX' AS ticker, NULL AS token_amount, NULL AS elix_amount, NULL AS price, "
        "0 AS anonymous, 0 AS buyback, elix, cash, 'elix' AS kind "
        f"FROM elix_feed {elix_where_sql}"
    )
    creation_select = (
        "SELECT created_at AS at, NULL AS trader, NULL AS side, ticker, NULL AS token_amount, "
        "NULL AS elix_amount, NULL AS price, 0 AS anonymous, 0 AS buyback, NULL AS elix, NULL AS cash, "
        f"'creation' AS kind FROM token_creation_events {creation_where_sql}"
    )

    selects = []
    if include_dex:
        selects.append((dex_select, dex_params))
    if include_elix:
        selects.append((elix_select, elix_params))
    if include_creation:
        selects.append((creation_select, creation_params))

    union_sql = " UNION ALL ".join(sql for sql, _ in selects)
    union_params = [p for _, params in selects for p in params]

    offset = (page - 1) * limit
    with get_conn() as conn:
        total = conn.execute(
            f"SELECT COUNT(*) AS c FROM ({union_sql})", union_params  # noqa: S608 - no user input interpolated, only bound params
        ).fetchone()["c"]
        rows = conn.execute(
            f"SELECT * FROM ({union_sql}) ORDER BY at DESC LIMIT ? OFFSET ?",  # noqa: S608
            union_params + [limit, offset],
        ).fetchall()
    return attribute_anonymous_buybacks([dict(r) for r in rows]), total


def anonymous_trades_page(page: int, limit: int) -> tuple[list[dict], int]:
    """Paginated dex_feed rows where anonymous = 1, newest first -- same
    (rows, total) contract as feed_page(), for the owner-only
    /admin/anonymous-trades page. `page`/`limit` must already be
    validated by the caller (page >= 1, limit within an allowed range)."""
    offset = (page - 1) * limit
    with get_conn() as conn:
        total = conn.execute("SELECT COUNT(*) AS c FROM dex_feed WHERE anonymous = 1").fetchone()["c"]
        rows = conn.execute(
            "SELECT at, side, ticker, token_amount, elix_amount, price FROM dex_feed "
            "WHERE anonymous = 1 ORDER BY at DESC LIMIT ? OFFSET ?",
            (limit, offset),
        ).fetchall()
    return [dict(r) for r in rows], total


def _dex_latest_price_by_ticker(conn, at_or_before: str | None = None) -> dict[str, tuple[str, float]]:
    """One row per ticker: its most recent dex_feed trade (optionally
    restricted to at/before `at_or_before`), as {ticker: (at, price)}.
    Powers market_heatmap() with one batched query per window instead of
    one query per ticker per window -- confirmed live as a real production
    bottleneck (18+ seconds for the heatmap alone, even split back into its
    own independent request, on ~dozens of tickers x 7 windows x 2 queries
    each via the older per-ticker helpers below). Semantics must stay
    identical to _dex_window_pct_change/_dex_all_time_pct_change, which
    remain as the tested single-ticker reference behavior.

    A GROUP BY MAX(at) + self-join, not the PARTITION BY ROW_NUMBER() this
    used to be (issue #172): the window-function form can't use the
    (ticker, at) index to avoid touching every row -- EXPLAIN QUERY PLAN
    showed a full covering-index scan *plus* "USE TEMP B-TREE FOR LAST
    TERM OF ORDER BY" regardless, i.e. still O(every dex_feed row) per
    call, called up to 8x per market_heatmap() request. This form scans
    the (ticker, at) covering index once with no sort, then does one
    indexed point-lookup per ticker -- confirmed via EXPLAIN QUERY PLAN and
    ~100x faster in benchmarking against a 2.6M-row synthetic table
    (30s -> ~1.5s for all 8 calls combined). On a tie (two trades for the
    same ticker at the identical `at`), this may pick either one, same as
    the window-function version's tie-breaking was never guaranteed
    either -- not a behavior change."""
    where_sql = "WHERE at <= ?" if at_or_before is not None else ""
    params = (at_or_before,) if at_or_before is not None else ()
    rows = conn.execute(
        f"""
        SELECT d.ticker, d.at, d.price
        FROM dex_feed d
        JOIN (
            SELECT ticker, MAX(at) AS at FROM dex_feed {where_sql} GROUP BY ticker
        ) latest ON d.ticker = latest.ticker AND d.at = latest.at
        """,  # noqa: S608 - where_sql is a fixed literal, not user input
        params,
    ).fetchall()
    return {r["ticker"]: (r["at"], r["price"]) for r in rows}


def _dex_first_price_by_ticker(conn) -> dict[str, tuple[str, float]]:
    """One row per ticker: its earliest-ever dex_feed trade, as
    {ticker: (at, price)}. Same batching rationale, and same GROUP
    BY MIN(at) + self-join rewrite (issue #172), as
    _dex_latest_price_by_ticker above."""
    rows = conn.execute(
        """
        SELECT d.ticker, d.at, d.price
        FROM dex_feed d
        JOIN (
            SELECT ticker, MIN(at) AS at FROM dex_feed GROUP BY ticker
        ) first ON d.ticker = first.ticker AND d.at = first.at
        """
    ).fetchall()
    return {r["ticker"]: (r["at"], r["price"]) for r in rows}


def market_heatmap() -> list[dict]:
    """One row per ticker with at least one token_detail snapshot (i.e.
    swept at least once via poller.sweep_token_details): latest
    price/liquidity for the dashboard heatmap's tile size, plus price %
    change over the same window set the price chart's own timeframe pills
    use (10MIN through 1Y, plus ALL -- see TIMEFRAMES in
    frontend/src/lib/timeframe.ts) for tile color. A ticker known only from
    dex_feed/top_tokens but never swept has no reliable liquidity figure to
    size a tile with, so it's simply absent until its first sweep."""
    now = datetime.now(timezone.utc)

    # float hours, not int: the 10MIN/30MIN windows aren't whole hours and
    # timedelta already takes a float, so widening the annotation is the
    # entire change -- no second helper, no churn on the twelve whole-hour
    # calls below.
    def cutoff(hours: float) -> str:
        return (now - timedelta(hours=hours)).isoformat(timespec="milliseconds").replace("+00:00", "Z")

    # Day counts must match frontend/src/lib/timeframe.ts's windowMs values
    # exactly (3M = 90d, 6M = 182d, 1Y = 365d), so a heatmap tile and a price
    # chart on the same key cover the same span.
    windows = [
        ("pct_change_10min", cutoff(10 / 60)),
        ("pct_change_30min", cutoff(30 / 60)),
        ("pct_change_1h", cutoff(1)),
        ("pct_change_3h", cutoff(3)),
        ("pct_change_6h", cutoff(6)),
        ("pct_change_12h", cutoff(12)),
        ("pct_change_1d", cutoff(24)),
        ("pct_change_7d", cutoff(24 * 7)),
        ("pct_change_30d", cutoff(24 * 30)),
        ("pct_change_60d", cutoff(24 * 60)),
        ("pct_change_3m", cutoff(24 * 90)),
        ("pct_change_6m", cutoff(24 * 182)),
        ("pct_change_1y", cutoff(24 * 365)),
    ]

    with get_conn() as conn:
        latest = conn.execute(
            """
            SELECT td.ticker, td.price, td.pool_elix AS liquidity_elix
            FROM token_detail td
            JOIN (
                SELECT ticker, MAX(fetched_at) AS m FROM token_detail GROUP BY ticker
            ) l ON td.ticker = l.ticker AND td.fetched_at = l.m
            """
        ).fetchall()
        names = {
            r["ticker"]: r["name"]
            for r in conn.execute(
                """
                SELECT tt.ticker, tt.name
                FROM top_tokens tt
                JOIN (
                    SELECT ticker, MAX(snapshot_at) AS m FROM top_tokens GROUP BY ticker
                ) l ON tt.ticker = l.ticker AND tt.snapshot_at = l.m
                """
            ).fetchall()
        }

        current_by_ticker = _dex_latest_price_by_ticker(conn)
        window_by_ticker = {key: _dex_latest_price_by_ticker(conn, c) for key, c in windows}
        first_by_ticker = _dex_first_price_by_ticker(conn)

        def window_pct_change(ticker: str, key: str) -> float | None:
            current = current_by_ticker.get(ticker)
            then = window_by_ticker[key].get(ticker)
            if not current or not then or current[0] == then[0]:
                return None
            return stats.pct_change([then[1], current[1]])

        def all_time_pct_change(ticker: str) -> float | None:
            current = current_by_ticker.get(ticker)
            first = first_by_ticker.get(ticker)
            if not current or not first:
                return None
            return stats.pct_change([first[1], current[1]])

        result = []
        for row in latest:
            ticker = row["ticker"]
            entry = {
                "ticker": ticker,
                "name": names.get(ticker) or ticker,
                "price": row["price"],
                "liquidity_elix": row["liquidity_elix"],
            }
            for key, _ in windows:
                entry[key] = window_pct_change(ticker, key)
            entry["pct_change_all"] = all_time_pct_change(ticker)
            result.append(entry)
    return result


def obsidian_market_breadth(heatmap: list[dict] | None = None) -> dict:
    """Advance/decline breadth over the token universe, from the same
    pct_change_1d values market_heatmap() already computes -- mirrors
    stock_market_situation()'s _count_dir helper (db.py:6543). A tile with
    pct_change_1d exactly 0.0 counts as unchanged, not a decliner;
    pct_change_1d None (no 24h-ago trade) is excluded from every count and
    from the median. Backs the `breadth` field on GET /api/market/heatmap.
    Accepts an already-fetched heatmap list to avoid recomputing the
    (expensive) market_heatmap() query -- the route passes in its cached
    copy; falls back to computing it when called with no arg."""
    heatmap = market_heatmap() if heatmap is None else heatmap
    moves = [t["pct_change_1d"] for t in heatmap if t.get("pct_change_1d") is not None]
    return {
        "advancers_1d": sum(1 for m in moves if m > 0),
        "decliners_1d": sum(1 for m in moves if m < 0),
        "unchanged_1d": sum(1 for m in moves if m == 0),
        "median_move_1d": statistics.median(moves) if moves else None,
        "total": len(heatmap),
    }


def create_login_request(transfer_request_id: str, nonce: str, created_at: str):
    with get_conn() as conn:
        conn.execute(
            "INSERT INTO login_requests (transfer_request_id, nonce, status, created_at) "
            "VALUES (?, ?, 'pending', ?)",
            (transfer_request_id, nonce, created_at),
        )


def get_login_request_by_nonce(nonce: str) -> dict | None:
    with get_conn() as conn:
        row = conn.execute(
            "SELECT * FROM login_requests WHERE nonce = ?", (nonce,)
        ).fetchone()
    return dict(row) if row else None


def update_login_request_status(transfer_request_id: str, status: str, playfab_id: str | None, resolved_at: str):
    with get_conn() as conn:
        conn.execute(
            "UPDATE login_requests SET status = ?, playfab_id = ?, resolved_at = ? WHERE transfer_request_id = ?",
            (status, playfab_id, resolved_at, transfer_request_id),
        )


def claim_login_request(transfer_request_id: str, status: str, playfab_id: str | None, resolved_at: str) -> bool:
    """Same effect as update_login_request_status, but only applies if the
    row is still 'pending' -- returns True iff this call won the race and
    performed the transition, False if another concurrent call already
    claimed it. SQLite serializes writers, so this UPDATE...WHERE is a
    correct compare-and-set across threads/connections."""
    with get_conn() as conn:
        cursor = conn.execute(
            "UPDATE login_requests SET status = ?, playfab_id = ?, resolved_at = ? "
            "WHERE transfer_request_id = ? AND status = 'pending'",
            (status, playfab_id, resolved_at, transfer_request_id),
        )
        return cursor.rowcount == 1


def set_refund_status(transfer_request_id: str, refund_status: str, refund_attempts: int):
    with get_conn() as conn:
        conn.execute(
            "UPDATE login_requests SET refund_status = ?, refund_attempts = ? WHERE transfer_request_id = ?",
            (refund_status, refund_attempts, transfer_request_id),
        )


def pending_refunds(max_attempts: int) -> list[dict]:
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT * FROM login_requests WHERE refund_status IN ('pending', 'retrying') AND refund_attempts < ?",
            (max_attempts,),
        ).fetchall()
    return [dict(r) for r in rows]


def refund_health() -> dict:
    """Counts for /api/status: refunds still pending/retrying (not yet a
    problem, just in flight) vs. permanently failed (a real, if tiny, ELIX
    liability -- see auth.retry_pending_refunds)."""
    with get_conn() as conn:
        row = conn.execute(
            "SELECT "
            "SUM(CASE WHEN refund_status IN ('pending', 'retrying') THEN 1 ELSE 0 END) AS in_flight, "
            "SUM(CASE WHEN refund_status = 'failed' THEN 1 ELSE 0 END) AS failed "
            "FROM login_requests"
        ).fetchone()
    return {
        "refunds_in_flight": row["in_flight"] or 0,
        "refunds_failed": row["failed"] or 0,
    }


def stale_pending_logins(cutoff: str) -> list[dict]:
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT * FROM login_requests WHERE status = 'pending' AND created_at < ?",
            (cutoff,),
        ).fetchall()
    return [dict(r) for r in rows]


def prune_old_login_requests(resolved_before: str) -> int:
    """Delete login_requests that reached a terminal state (anything but
    'pending') before `resolved_before` -- see issue #131. Never touches
    still-pending rows; reconcile_stale_pending_logins() is what resolves
    those, so a row is only ever eligible here after it already has a
    resolved_at. Returns the number of rows deleted."""
    with get_conn() as conn:
        cursor = conn.execute(
            "DELETE FROM login_requests WHERE status != 'pending' AND resolved_at < ?",
            (resolved_before,),
        )
        return cursor.rowcount


def prune_expired_sessions(now_iso: str) -> int:
    """Delete auth_sessions rows past their own expiry -- see issue #131.
    get_session() already treats an expired row as logically absent, so
    deleting it is pure housekeeping, not a behavior change. Uses
    idx_auth_sessions_expires, which otherwise sat unused."""
    with get_conn() as conn:
        cursor = conn.execute("DELETE FROM auth_sessions WHERE expires_at < ?", (now_iso,))
        return cursor.rowcount


def create_session(session_id: str, playfab_id: str, is_owner: bool, created_at: str, expires_at: str):
    with get_conn() as conn:
        conn.execute(
            "INSERT INTO auth_sessions (session_id, playfab_id, is_owner, created_at, expires_at) "
            "VALUES (?, ?, ?, ?, ?)",
            (session_id, playfab_id, int(is_owner), created_at, expires_at),
        )


def get_session(session_id: str) -> dict | None:
    with get_conn() as conn:
        row = conn.execute(
            "SELECT * FROM auth_sessions WHERE session_id = ?", (session_id,)
        ).fetchone()
    return dict(row) if row else None


def set_session_view_as_demo(session_id: str, on: bool) -> None:
    with get_conn() as conn:
        conn.execute(
            "UPDATE auth_sessions SET view_as_demo = ? WHERE session_id = ?",
            (1 if on else 0, session_id),
        )


def ensure_demo_login_event(playfab_id: str, now_iso: str) -> None:
    """Insert the single login_events row for the demo account so it shows up
    in registered_accounts() (whose universe is login_events). Idempotent --
    never one row per toggle, which would pollute the owner-only login audit.
    playfab_id is passed in (not hard-coded) because db.py must not import
    auth, which owns the DEMO_SESSION_PLAYFAB_ID constant."""
    with get_conn() as conn:
        conn.execute(
            """
            INSERT INTO login_events (playfab_id, is_owner, method, created_at)
            SELECT ?, 0, 'demo', ?
            WHERE NOT EXISTS (SELECT 1 FROM login_events WHERE playfab_id = ?)
            """,
            (playfab_id, now_iso, playfab_id),
        )


def delete_session(session_id: str):
    with get_conn() as conn:
        conn.execute("DELETE FROM auth_sessions WHERE session_id = ?", (session_id,))


def record_login_event(playfab_id: str, is_owner: bool, method: str, at: str):
    with get_conn() as conn:
        conn.execute(
            "INSERT INTO login_events (playfab_id, is_owner, method, created_at) VALUES (?, ?, ?, ?)",
            (playfab_id, int(is_owner), method, at),
        )


def recent_login_events(limit: int = 200) -> list[dict]:
    with get_conn() as conn:
        events = [
            dict(r) for r in conn.execute(
                "SELECT playfab_id, is_owner, method, created_at FROM login_events "
                "ORDER BY created_at DESC, id DESC LIMIT ?",
                (limit,),
            ).fetchall()
        ]

        playfab_ids = sorted({e["playfab_id"] for e in events})
        names_by_playfab: dict[str, list[str]] = {}
        if playfab_ids:
            placeholders = ",".join("?" for _ in playfab_ids)
            rows = conn.execute(
                f"SELECT playfab_id, display_name FROM player_display_names "
                f"WHERE playfab_id IN ({placeholders}) ORDER BY set_at ASC, rowid ASC",
                tuple(playfab_ids),
            ).fetchall()
            for r in rows:
                names_by_playfab.setdefault(r["playfab_id"], []).append(r["display_name"])

    for e in events:
        e["is_owner"] = bool(e["is_owner"])
        names = names_by_playfab.get(e["playfab_id"], [])
        e["display_name"] = names[-1] if names else None
        e["aka"] = names[:-1] if names else []
    return events


def record_action(
    playfab_id: str, real_playfab_id: str | None, is_owner: bool,
    method: str, path: str, status_code: int, at: str,
):
    with get_conn() as conn:
        conn.execute(
            "INSERT INTO action_log (playfab_id, real_playfab_id, is_owner, method, path, status_code, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            (playfab_id, real_playfab_id, int(is_owner), method, path, status_code, at),
        )


def recent_action_log(limit: int = 200) -> list[dict]:
    with get_conn() as conn:
        events = [
            dict(r) for r in conn.execute(
                "SELECT playfab_id, real_playfab_id, is_owner, method, path, status_code, created_at "
                "FROM action_log ORDER BY created_at DESC, id DESC LIMIT ?",
                (limit,),
            ).fetchall()
        ]

        playfab_ids = sorted({e["playfab_id"] for e in events})
        names_by_playfab: dict[str, str] = {}
        if playfab_ids:
            placeholders = ",".join("?" for _ in playfab_ids)
            rows = conn.execute(
                f"SELECT playfab_id, display_name FROM player_display_names "
                f"WHERE playfab_id IN ({placeholders}) ORDER BY set_at ASC, rowid ASC",
                tuple(playfab_ids),
            ).fetchall()
            for r in rows:
                names_by_playfab[r["playfab_id"]] = r["display_name"]

    for e in events:
        e["is_owner"] = bool(e["is_owner"])
        e["display_name"] = names_by_playfab.get(e["playfab_id"])
    return events


def grant_admin(playfab_id: str, granted_by: str, granted_at: str):
    with get_conn() as conn:
        conn.execute(
            "INSERT OR REPLACE INTO admin_grants (playfab_id, granted_at, granted_by) "
            "VALUES (?, ?, ?)",
            (playfab_id, granted_at, granted_by),
        )


def revoke_admin(playfab_id: str):
    with get_conn() as conn:
        conn.execute("DELETE FROM admin_grants WHERE playfab_id = ?", (playfab_id,))


def is_admin(playfab_id: str) -> bool:
    with get_conn() as conn:
        row = conn.execute(
            "SELECT 1 FROM admin_grants WHERE playfab_id = ?", (playfab_id,)
        ).fetchone()
    return row is not None


def _parse_iso(ts: str) -> datetime:
    # Repo timestamps are always "...Z"; fromisoformat needs "+00:00".
    return datetime.fromisoformat(ts.replace("Z", "+00:00"))


def _fmt_iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def pro_subscription_expires_at(playfab_id: str) -> str | None:
    with get_conn() as conn:
        row = conn.execute(
            "SELECT expires_at FROM pro_subscriptions WHERE playfab_id = ?", (playfab_id,)
        ).fetchone()
    return row["expires_at"] if row else None


def pro_subscription_active(playfab_id: str, now_iso: str) -> bool:
    exp = pro_subscription_expires_at(playfab_id)
    return exp is not None and now_iso < exp


def extend_pro_subscription(playfab_id: str, days: int, now_iso: str) -> str:
    current = pro_subscription_expires_at(playfab_id)
    base = _parse_iso(current) if current and current > now_iso else _parse_iso(now_iso)
    new_exp = _fmt_iso(base + timedelta(days=days))
    with get_conn() as conn:
        conn.execute(
            "INSERT INTO pro_subscriptions (playfab_id, expires_at, updated_at) VALUES (?, ?, ?) "
            "ON CONFLICT(playfab_id) DO UPDATE SET expires_at = excluded.expires_at, updated_at = excluded.updated_at",
            (playfab_id, new_exp, now_iso),
        )
    return new_exp


def reduce_pro_subscription(playfab_id: str, days: int, now_iso: str) -> str | None:
    current = pro_subscription_expires_at(playfab_id)
    if current is None:
        return None
    new_exp = _fmt_iso(_parse_iso(current) - timedelta(days=days))
    if new_exp <= now_iso:
        revoke_pro_subscription(playfab_id)
        return None
    with get_conn() as conn:
        conn.execute(
            "UPDATE pro_subscriptions SET expires_at = ?, updated_at = ? WHERE playfab_id = ?",
            (new_exp, now_iso, playfab_id),
        )
    return new_exp


def revoke_pro_subscription(playfab_id: str) -> None:
    with get_conn() as conn:
        conn.execute("DELETE FROM pro_subscriptions WHERE playfab_id = ?", (playfab_id,))


def create_pro_purchase(transfer_request_id, playfab_id, plan, amount_elix, now_iso,
                        cash_anchor=None, elix_price_used=None):
    with get_conn() as conn:
        conn.execute(
            "INSERT OR IGNORE INTO pro_purchases (transfer_request_id, playfab_id, plan, amount_elix, status, "
            "created_at, cash_anchor, elix_price_used) VALUES (?, ?, ?, ?, 'pending', ?, ?, ?)",
            (transfer_request_id, playfab_id, plan, amount_elix, now_iso, cash_anchor, elix_price_used),
        )


def latest_elix_price():
    """(at, elix_price) of the newest snapshot that has a price, or None."""
    with get_conn() as conn:
        row = conn.execute(
            "SELECT at, elix_price FROM snapshots WHERE elix_price IS NOT NULL ORDER BY at DESC LIMIT 1"
        ).fetchone()
    return (row["at"], row["elix_price"]) if row else None


def elix_prices_since(since_iso) -> list[float]:
    with get_conn() as conn:
        return [r["elix_price"] for r in conn.execute(
            "SELECT elix_price FROM snapshots WHERE elix_price IS NOT NULL AND at >= ?", (since_iso,))]


def get_pro_purchase(transfer_request_id):
    with get_conn() as conn:
        row = conn.execute(
            "SELECT * FROM pro_purchases WHERE transfer_request_id = ?", (transfer_request_id,)
        ).fetchone()
    return dict(row) if row else None


def confirm_pro_purchase(transfer_request_id, now_iso) -> bool:
    with get_conn() as conn:
        cur = conn.execute(
            "UPDATE pro_purchases SET status = 'confirmed', confirmed_at = ? "
            "WHERE transfer_request_id = ? AND status = 'pending'",
            (now_iso, transfer_request_id),
        )
        return cur.rowcount == 1


def set_pro_purchase_status(transfer_request_id, status):
    with get_conn() as conn:
        conn.execute(
            "UPDATE pro_purchases SET status = ? WHERE transfer_request_id = ? AND status = 'pending'",
            (status, transfer_request_id),
        )


def pending_pro_purchases(older_than_iso):
    with get_conn() as conn:
        return [
            dict(r) for r in conn.execute(
                "SELECT * FROM pro_purchases WHERE status = 'pending' AND created_at < ?",
                (older_than_iso,),
            )
        ]


def log_pro_grant(playfab_id, delta_days, actor, now_iso, note):
    with get_conn() as conn:
        conn.execute(
            "INSERT INTO pro_grant_log (playfab_id, delta_days, actor, at, note) VALUES (?, ?, ?, ?, ?)",
            (playfab_id, delta_days, actor, now_iso, note),
        )


def claim_owner_alert(alert_key: str, recipient: str, now_iso: str) -> bool:
    """True the first time (alert_key, recipient) is claimed, False ever after."""
    with get_conn() as conn:
        return conn.execute(
            "INSERT OR IGNORE INTO owner_alerts_sent (alert_key, recipient, sent_at) VALUES (?, ?, ?)",
            (alert_key, recipient, now_iso),
        ).rowcount == 1


def create_notification(playfab_id: str, type: str, message: str, now_iso: str) -> None:
    with get_conn() as conn:
        conn.execute(
            "INSERT INTO notifications (playfab_id, type, message, created_at) VALUES (?, ?, ?, ?)",
            (playfab_id, type, message, now_iso),
        )


def list_notifications(playfab_id: str, limit: int = 20) -> list[dict]:
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT id, type, message, created_at, read_at FROM notifications "
            "WHERE playfab_id = ? ORDER BY id DESC LIMIT ?",
            (playfab_id, limit),
        ).fetchall()
    return [dict(r) for r in rows]


def unread_notification_count(playfab_id: str) -> int:
    with get_conn() as conn:
        row = conn.execute(
            "SELECT COUNT(*) AS n FROM notifications WHERE playfab_id = ? AND read_at IS NULL",
            (playfab_id,),
        ).fetchone()
    return row["n"]


def mark_notification_read(playfab_id: str, notification_id: int, now_iso: str) -> bool:
    with get_conn() as conn:
        cur = conn.execute(
            "UPDATE notifications SET read_at = ? WHERE id = ? AND playfab_id = ? AND read_at IS NULL",
            (now_iso, notification_id, playfab_id),
        )
        return cur.rowcount == 1


def mark_all_notifications_read(playfab_id: str, now_iso: str) -> None:
    with get_conn() as conn:
        conn.execute(
            "UPDATE notifications SET read_at = ? WHERE playfab_id = ? AND read_at IS NULL",
            (now_iso, playfab_id),
        )


def has_pro_expiring_notification_for(playfab_id: str, expires_at: str) -> bool:
    with get_conn() as conn:
        row = conn.execute(
            "SELECT 1 FROM notifications WHERE playfab_id = ? AND type = 'pro_expiring' "
            "AND message LIKE '%' || ? || '%'",
            (playfab_id, expires_at),
        ).fetchone()
    return row is not None


def notifications_page(playfab_id: str, page: int, limit: int) -> tuple[list[dict], int]:
    """Paginated notifications for a user, newest first -- same (rows, total)
    contract as feed_page()/anonymous_trades_page(), backing the /notifications
    page. `page`/`limit` must already be validated by the caller."""
    offset = (page - 1) * limit
    with get_conn() as conn:
        total = conn.execute(
            "SELECT COUNT(*) AS c FROM notifications WHERE playfab_id = ?", (playfab_id,)
        ).fetchone()["c"]
        rows = conn.execute(
            "SELECT id, type, message, created_at, read_at FROM notifications "
            "WHERE playfab_id = ? ORDER BY id DESC LIMIT ? OFFSET ?",
            (playfab_id, limit, offset),
        ).fetchall()
    return [dict(r) for r in rows], total


def pro_subscriptions_expiring_soon(now_iso: str, cutoff_iso: str) -> list[dict]:
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT playfab_id, expires_at FROM pro_subscriptions "
            "WHERE expires_at > ? AND expires_at <= ?",
            (now_iso, cutoff_iso),
        ).fetchall()
    return [dict(r) for r in rows]


_RAW_RESPONSE_MAX = 4096


def _txn_settled_at(status: str, now_iso: str) -> str | None:
    return None if status == "created" else now_iso


def record_payment_transaction(*, direction, purpose, kind, amount, ticker, transfer_request_id,
                           external_ref, playfab_id, memo, status, raw_response, now_iso) -> None:
    rr = raw_response[:_RAW_RESPONSE_MAX] if raw_response is not None else None
    with get_conn() as conn:
        conn.execute(
            "INSERT OR IGNORE INTO payment_transactions "
            "(direction, purpose, kind, amount, ticker, transfer_request_id, external_ref, playfab_id, "
            " memo, status, raw_response, created_at, settled_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (direction, purpose, kind, amount, ticker, transfer_request_id, external_ref, playfab_id,
             memo, status, rr, now_iso, _txn_settled_at(status, now_iso)),
        )


def settle_payment_transaction(transfer_request_id, status, playfab_id, raw_response, now_iso) -> None:
    rr = raw_response[:_RAW_RESPONSE_MAX] if raw_response is not None else None
    with get_conn() as conn:
        cur = conn.execute(
            "UPDATE payment_transactions "
            "SET status = ?, playfab_id = COALESCE(?, playfab_id), raw_response = ?, settled_at = ? "
            "WHERE transfer_request_id = ? AND status = 'created'",
            (status, playfab_id, rr, now_iso, transfer_request_id),
        )
        if cur.rowcount:
            return
        existing = conn.execute(
            "SELECT status FROM payment_transactions WHERE transfer_request_id = ? AND direction = 'in'",
            (transfer_request_id,),
        ).fetchone()
        if existing is not None and existing["status"] == status:
            return  # a repeat poll of an already-settled request
        conflict_ref = f"recovered:{transfer_request_id}"
        if existing is not None and conn.execute(
            "SELECT 1 FROM payment_transactions WHERE external_ref = ? AND status = ?", (conflict_ref, status),
        ).fetchone():
            return
    # No matching 'created' row -- the create-time INSERT was lost to a swallowed
    # error (or never happened). Write a recovery row so a confirmed payment is
    # never invisible in the ledger. If the request already settled to a
    # *different* terminal status (e.g. expired, then confirmed), the partial
    # unique index would swallow a row keyed on the request id, so the
    # contradicting settlement is recorded unkeyed, the id in external_ref.
    record_payment_transaction(
        direction="in", purpose="unknown", kind="elix", amount=0, ticker=None,
        transfer_request_id=None if existing is not None else transfer_request_id,
        external_ref=conflict_ref if existing is not None else None, playfab_id=playfab_id, memo=None,
        status=status, raw_response=f"[recovered] {raw_response or ''}", now_iso=now_iso,
    )


def payment_transactions_page(*, page, limit, direction=None, purpose=None, playfab_id=None):
    where = []
    params = []
    if direction is not None:
        where.append("t.direction = ?"); params.append(direction)
    if purpose is not None:
        where.append("t.purpose = ?"); params.append(purpose)
    if playfab_id is not None:
        where.append("t.playfab_id = ?"); params.append(playfab_id)
    clause = ("WHERE " + " AND ".join(where)) if where else ""
    offset = (page - 1) * limit
    with get_conn() as conn:
        total = conn.execute(f"SELECT COUNT(*) AS c FROM payment_transactions t {clause}", params).fetchone()["c"]
        rows = conn.execute(
            f"SELECT t.*, "
            f"(SELECT display_name FROM player_display_names p WHERE p.playfab_id = t.playfab_id "
            f" ORDER BY set_at DESC, rowid DESC LIMIT 1) AS display_name "
            f"FROM payment_transactions t {clause} "
            f"ORDER BY t.created_at DESC, t.id DESC LIMIT ? OFFSET ?",
            (*params, limit, offset),
        ).fetchall()
    return [dict(r) for r in rows], total


def grant_stock_access(playfab_id: str, granted_by: str, granted_at: str):
    with get_conn() as conn:
        conn.execute(
            "INSERT OR REPLACE INTO stock_access_grants (playfab_id, granted_at, granted_by) "
            "VALUES (?, ?, ?)",
            (playfab_id, granted_at, granted_by),
        )


def revoke_stock_access(playfab_id: str):
    with get_conn() as conn:
        conn.execute("DELETE FROM stock_access_grants WHERE playfab_id = ?", (playfab_id,))


def has_stock_access(playfab_id: str) -> bool:
    with get_conn() as conn:
        row = conn.execute(
            "SELECT 1 FROM stock_access_grants WHERE playfab_id = ?", (playfab_id,)
        ).fetchone()
    return row is not None


def grant_gem_access(playfab_id: str, granted_by: str, granted_at: str):
    with get_conn() as conn:
        conn.execute(
            "INSERT OR REPLACE INTO gem_access_grants (playfab_id, granted_at, granted_by) "
            "VALUES (?, ?, ?)",
            (playfab_id, granted_at, granted_by),
        )


def revoke_gem_access(playfab_id: str):
    with get_conn() as conn:
        conn.execute("DELETE FROM gem_access_grants WHERE playfab_id = ?", (playfab_id,))


def has_gem_access(playfab_id: str) -> bool:
    with get_conn() as conn:
        row = conn.execute(
            "SELECT 1 FROM gem_access_grants WHERE playfab_id = ?", (playfab_id,)
        ).fetchone()
    return row is not None


def grant_secret_access(playfab_id: str, granted_by: str, granted_at: str):
    with get_conn() as conn:
        conn.execute(
            "INSERT OR REPLACE INTO secret_access_grants (playfab_id, granted_at, granted_by) "
            "VALUES (?, ?, ?)",
            (playfab_id, granted_at, granted_by),
        )


def revoke_secret_access(playfab_id: str):
    with get_conn() as conn:
        conn.execute("DELETE FROM secret_access_grants WHERE playfab_id = ?", (playfab_id,))


def has_secret_access(playfab_id: str) -> bool:
    with get_conn() as conn:
        row = conn.execute(
            "SELECT 1 FROM secret_access_grants WHERE playfab_id = ?", (playfab_id,)
        ).fetchone()
    return row is not None


# The seven windows that ship enabled for every account -- mirrors
# TIMEFRAMES' own defaultEnabled flags (frontend/src/lib/timeframe.ts).
DEFAULT_ENABLED_CHART_TIMEFRAMES = ("1H", "6H", "12H", "1D", "7D", "30D", "ALL")


def _parse_enabled_timeframes(stored: str | None) -> list[str]:
    """Stored as a JSON array of timeframe keys. Falls back to the default
    seven on NULL, unparseable text, a non-list, or an empty list -- a
    corrupt row must not 500 the settings page, and an empty set is
    rejected at the route anyway."""
    if stored is None:
        return list(DEFAULT_ENABLED_CHART_TIMEFRAMES)
    try:
        parsed = json.loads(stored)
    except (json.JSONDecodeError, TypeError):
        return list(DEFAULT_ENABLED_CHART_TIMEFRAMES)
    if not isinstance(parsed, list) or not parsed:
        return list(DEFAULT_ENABLED_CHART_TIMEFRAMES)
    return [str(key) for key in parsed]


def get_user_settings(playfab_id: str) -> dict:
    with get_conn() as conn:
        row = conn.execute(
            "SELECT default_mode, default_chart_timeframe, show_event_markers, enabled_chart_timeframes "
            "FROM user_settings WHERE playfab_id = ?",
            (playfab_id,),
        ).fetchone()
    if row is None:
        return {
            "default_mode": None,
            "default_chart_timeframe": None,
            "show_event_markers": None,
            "enabled_chart_timeframes": list(DEFAULT_ENABLED_CHART_TIMEFRAMES),
        }
    return {
        "default_mode": row["default_mode"],
        "default_chart_timeframe": row["default_chart_timeframe"],
        # Stored as 0/1 (SQLite has no native boolean); NULL (unset,
        # defaults to off client-side) stays None rather than becoming
        # bool(None) == False, so the frontend can tell "never set" apart
        # from "explicitly turned off" if that distinction ever matters.
        "show_event_markers": bool(row["show_event_markers"]) if row["show_event_markers"] is not None else None,
        # Deliberately NOT null-preserving like show_event_markers above: an
        # empty set is rejected at the route, so "never set" and "set to the
        # defaults" are behaviourally identical here, and the client is
        # simpler for always receiving a usable list.
        "enabled_chart_timeframes": _parse_enabled_timeframes(row["enabled_chart_timeframes"]),
    }


def update_user_settings(
    playfab_id: str, updated_at: str, default_mode: str | None = None, default_chart_timeframe: str | None = None,
    show_event_markers: bool | None = None, enabled_chart_timeframes: list[str] | None = None,
):
    """Partial update via upsert -- a None argument leaves that column
    unchanged on an existing row (COALESCE against the pre-existing value),
    not nulled out. On first insert for a playfab_id, an omitted field is
    simply None, same as get_user_settings' own unset default."""
    with get_conn() as conn:
        conn.execute(
            "INSERT INTO user_settings "
            "(playfab_id, default_mode, default_chart_timeframe, show_event_markers, enabled_chart_timeframes, updated_at) "
            "VALUES (?, ?, ?, ?, ?, ?) "
            "ON CONFLICT(playfab_id) DO UPDATE SET "
            "default_mode = COALESCE(excluded.default_mode, user_settings.default_mode), "
            "default_chart_timeframe = COALESCE(excluded.default_chart_timeframe, user_settings.default_chart_timeframe), "
            "show_event_markers = COALESCE(excluded.show_event_markers, user_settings.show_event_markers), "
            "enabled_chart_timeframes = COALESCE(excluded.enabled_chart_timeframes, user_settings.enabled_chart_timeframes), "
            "updated_at = excluded.updated_at",
            (
                playfab_id, default_mode, default_chart_timeframe,
                None if show_event_markers is None else int(show_event_markers),
                None if enabled_chart_timeframes is None else json.dumps(enabled_chart_timeframes),
                updated_at,
            ),
        )


def registered_accounts() -> list[dict]:
    """Every distinct playfab_id that has ever appeared in login_events --
    the same universe recent_login_events() draws from -- joined with
    current display name/aka, admin_grants status, page-access grants, and secret_access_grants
    status. Backs the owner-only /admin/users management page. Does NOT
    include an is_owner key: owner
    identity depends on auth.ADMIN_SESSION_PLAYFAB_ID, which this module
    must not import (auth.py already imports db.py). See
    the internal design notes."""
    with get_conn() as conn:
        accounts = [
            dict(r) for r in conn.execute(
                "SELECT playfab_id, MAX(created_at) AS last_login_at "
                "FROM login_events GROUP BY playfab_id"
            ).fetchall()
        ]

        playfab_ids = [a["playfab_id"] for a in accounts]
        names_by_playfab: dict[str, list[str]] = {}
        if playfab_ids:
            placeholders = ",".join("?" for _ in playfab_ids)
            name_rows = conn.execute(
                f"SELECT playfab_id, display_name FROM player_display_names "
                f"WHERE playfab_id IN ({placeholders}) ORDER BY set_at ASC, rowid ASC",
                tuple(playfab_ids),
            ).fetchall()
            for r in name_rows:
                names_by_playfab.setdefault(r["playfab_id"], []).append(r["display_name"])

        admin_ids = {
            r["playfab_id"] for r in conn.execute("SELECT playfab_id FROM admin_grants").fetchall()
        }
        secret_access_ids = {
            r["playfab_id"] for r in conn.execute("SELECT playfab_id FROM secret_access_grants").fetchall()
        }
        stock_access_ids = {
            r["playfab_id"] for r in conn.execute("SELECT playfab_id FROM stock_access_grants").fetchall()
        }
        gem_access_ids = {
            r["playfab_id"] for r in conn.execute("SELECT playfab_id FROM gem_access_grants").fetchall()
        }
        pro_expiry_by_id = {
            r["playfab_id"]: r["expires_at"]
            for r in conn.execute("SELECT playfab_id, expires_at FROM pro_subscriptions").fetchall()
        }

    for a in accounts:
        names = names_by_playfab.get(a["playfab_id"], [])
        a["display_name"] = names[-1] if names else None
        a["aka"] = names[:-1] if names else []
        a["is_admin"] = a["playfab_id"] in admin_ids
        a["has_stock_access"] = a["playfab_id"] in stock_access_ids
        a["has_gem_access"] = a["playfab_id"] in gem_access_ids
        a["has_secret_access"] = a["playfab_id"] in secret_access_ids
        a["pro_expires_at"] = pro_expiry_by_id.get(a["playfab_id"])

    accounts.sort(key=lambda a: a["last_login_at"], reverse=True)
    return accounts


def current_display_name(playfab_id: str) -> str | None:
    with get_conn() as conn:
        row = conn.execute(
            "SELECT display_name FROM player_display_names "
            "WHERE playfab_id = ? ORDER BY set_at DESC, rowid DESC LIMIT 1",
            (playfab_id,),
        ).fetchone()
    return row["display_name"] if row else None


def display_name_last_changed_at(playfab_id: str) -> str | None:
    with get_conn() as conn:
        row = conn.execute(
            "SELECT set_at FROM player_display_names "
            "WHERE playfab_id = ? ORDER BY set_at DESC, rowid DESC LIMIT 1",
            (playfab_id,),
        ).fetchone()
    return row["set_at"] if row else None


def claim_display_name(playfab_id: str, display_name: str, now_iso: str, cooldown_cutoff_iso: str) -> str:
    """Attempt to claim display_name for playfab_id. Returns one of
    'claimed', 'unchanged', 'taken', 'rate_limited' -- see
    the internal design notes.
    for the full claim logic (display_name is itself a globally unique,
    case-insensitive primary key -- once claimed, a name is reserved for
    that playfab_id forever, even after they move to a different one).
    Case-insensitivity is ASCII-only (SQLite's COLLATE NOCASE) -- two
    non-ASCII names differing only by case (e.g. accented characters) are
    NOT deduplicated against each other, unlike the plain .lower() check
    used elsewhere in this function for the same-owner reclaim path."""
    with get_conn() as conn:
        conn.execute("BEGIN IMMEDIATE")
        existing = conn.execute(
            "SELECT playfab_id FROM player_display_names WHERE display_name = ?",
            (display_name,),
        ).fetchone()

        if existing is not None and existing["playfab_id"] != playfab_id:
            return "taken"

        current = conn.execute(
            "SELECT display_name, set_at FROM player_display_names "
            "WHERE playfab_id = ? ORDER BY set_at DESC, rowid DESC LIMIT 1",
            (playfab_id,),
        ).fetchone()

        if current is not None and current["display_name"].lower() == display_name.lower():
            return "unchanged"

        if current is not None and current["set_at"] > cooldown_cutoff_iso:
            return "rate_limited"

        if existing is not None:
            # existing["playfab_id"] == playfab_id (checked above) --
            # reclaiming one of this player's own old names.
            conn.execute(
                "UPDATE player_display_names SET set_at = ? WHERE display_name = ?",
                (now_iso, display_name),
            )
            return "claimed"

        try:
            conn.execute(
                "INSERT INTO player_display_names (display_name, playfab_id, set_at) VALUES (?, ?, ?)",
                (display_name, playfab_id, now_iso),
            )
        except sqlite3.IntegrityError:
            return "taken"  # lost a race to a concurrent INSERT of the same name
        return "claimed"


def add_starred(playfab_id: str, kind: str, ref: str, added_at: str) -> None:
    with get_conn() as conn:
        conn.execute(
            "INSERT OR IGNORE INTO starred (playfab_id, kind, ref, added_at) VALUES (?, ?, ?, ?)",
            (playfab_id, kind, ref, added_at),
        )


def remove_starred(playfab_id: str, kind: str, ref: str) -> None:
    """For players, deletes by the full alias set of ref's canonical name,
    not just the exact stored ref -- a star may still be stored under a
    pre-rename username (list_starred re-maps it to canonical on read, but
    never rewrites the row), so a caller unstarring by the *displayed*
    canonical name must still hit that stale row. Tokens have no alias
    concept, so they stay an exact-match delete."""
    if kind == "player":
        # names + cut-over "after" names only: a "before" name (a name reused by a
        # different player) is not this player's, so a star on it is left alone.
        a = alias_set(canonical_username(ref))
        refs = list(dict.fromkeys([*a.names, *(n for n, _ in a.after)]))
    else:
        refs = [ref]
    with get_conn() as conn:
        conn.execute(
            f"DELETE FROM starred WHERE playfab_id = ? AND kind = ? AND ref IN "
            f"({','.join('?' for _ in refs)})",
            (playfab_id, kind, *refs),
        )


def list_starred(playfab_id: str) -> list[dict]:
    """Player refs are re-mapped through canonical_username() on every read
    so a star survives an approved rename instead of staying pinned to a
    since-renamed-away username. Deduped by (kind, ref) after
    canonicalizing -- two old aliases starred before a merge would otherwise
    collapse to the same canonical ref and appear twice."""
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT kind, ref, added_at FROM starred WHERE playfab_id = ? ORDER BY added_at",
            (playfab_id,),
        ).fetchall()
    result = []
    seen = set()
    for r in rows:
        row = dict(r)
        if row["kind"] == "player":
            row["ref"] = canonical_username(row["ref"])
        key = (row["kind"], row["ref"])
        if key in seen:
            continue
        seen.add(key)
        result.append(row)
    return result
