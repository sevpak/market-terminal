"""All environment-variable reads live here, so there's one place to check
when adding a new config knob or tracing where a setting comes from."""

import os

DB_PATH = os.environ.get("DB_PATH", "data.db")
PORT = int(os.environ.get("PORT", "8080"))

# Scheduled data.db snapshots (scripts/backup_db.py) -- default is a SIBLING of
# the repo directory, not a subdirectory inside it. The repo directory is
# rsync --delete'd on every deploy; a subdirectory here would need its own
# permanent exclude entry to survive, and forgetting one is exactly what
# deleted the 2026-08-16 incident's recovery output (see
# docs/incident-report-2026-08-16-db-corruption.md). Living outside the
# deploy target sidesteps that whole class of mistake.
BACKUP_DIR = os.environ.get("BACKUP_DIR", "../backups")
BACKUP_RETENTION_DAYS = int(os.environ.get("BACKUP_RETENTION_DAYS", "7"))

POLL_SECONDS = int(os.environ.get("POLL_SECONDS", "30"))
# 300s (was 60s) -- req/min tuning: both sweeps hit every known ticker/player
# once per interval, so req/min scales directly with 1/interval. Verified
# safe against the busiest observed ticker/player's trade bursts before
# picking this value: each sweep's per-entity trade list is capped at 50
# upstream (confirmed live), and the worst historical 60-minute trade count
# for the single busiest ticker/player stayed under 40/50 -- real margin
# starts collapsing past ~60-90min, so 300s leaves a comfortable multiple of
# headroom. Price moves stay time-accurate regardless of this interval since
# db.token_price_history() reads dex_feed trade timestamps directly, not
# sweep snapshots.
TOKEN_SWEEP_SECONDS = int(os.environ.get("TOKEN_SWEEP_SECONDS", "300"))
PLAYER_SWEEP_SECONDS = int(os.environ.get("PLAYER_SWEEP_SECONDS", "300"))
STOCK_SWEEP_SECONDS = int(os.environ.get("STOCK_SWEEP_SECONDS", "60"))
STOCK_TRADE_SWEEP_SECONDS = int(os.environ.get("STOCK_TRADE_SWEEP_SECONDS", "5"))
GEM_SWEEP_SECONDS = int(os.environ.get("GEM_SWEEP_SECONDS", "30"))
EARNINGS_SWEEP_SECONDS = int(os.environ.get("EARNINGS_SWEEP_SECONDS", "3600"))
# /terminal/commodities and /terminal/economy are upstream-computed summary
# endpoints (24h/7d/30d changes, macro aggregates), not a trade tape --
# 5 minutes is plenty of resolution and far cheaper than GEM_SWEEP_SECONDS.
TERMINAL_SWEEP_SECONDS = int(os.environ.get("TERMINAL_SWEEP_SECONDS", "300"))
# GET /obsidian/tokens/tokens is a single-call directory of the whole live
# token universe (holder/health/momentum fields the free API can't give
# us). One request per cycle regardless of universe size, so 5 minutes is
# ample resolution -- see token_owner.sweep_token_universe().
TOKEN_UNIVERSE_SWEEP_SECONDS = int(os.environ.get("TOKEN_UNIVERSE_SWEEP_SECONDS", "300"))
# Hourly sweep of the authed per-token owner/tokenomics endpoint over every
# known ticker -- builds token_owner_snapshot history (vesting, buybacks,
# creator burn, swap/burn bps). See token_owner.sweep_token_owner_snapshots().
TOKEN_OWNER_SWEEP_SECONDS = int(os.environ.get("TOKEN_OWNER_SWEEP_SECONDS", "3600"))

# Statistical process control over the stock economy -- see
# the internal design notes. The check
# job observes every tracked metric and scores it against the live baseline
# (daily); the recompute job re-estimates the statistical/trend baselines from
# past clean observations (weekly). Neither hits upstream -- they read data
# already collected -- so the cadence is about how many samples a control
# chart needs, not about politeness.
STOCK_BASELINE_CHECK_SECONDS = int(os.environ.get("STOCK_BASELINE_CHECK_SECONDS", "86400"))
STOCK_BASELINE_RECOMPUTE_SECONDS = int(os.environ.get("STOCK_BASELINE_RECOMPUTE_SECONDS", "604800"))

# Live-forward check for frozen stock-signal baselines (db.py's
# stock_signal_forward_check) -- reads only data already collected, daily
# like the baseline check above.
STOCK_SIGNAL_CHECK_SECONDS = int(os.environ.get("STOCK_SIGNAL_CHECK_SECONDS", "86400"))

# How many entities to fetch concurrently in the full-population sweeps
# (sweep_token_details/sweep_player_details, poller.py). Bounded on purpose
# -- stays polite to the upstream API and avoids just shifting the
# bottleneck. See the internal design notes.
SWEEP_FETCH_WORKERS = int(os.environ.get("SWEEP_FETCH_WORKERS", "8"))

# Base URL of the game's public and partner API (explorer, stocks, gems,
# terminal and /api/v1 partner routes). Every upstream client builds on it.
UPSTREAM_BASE_URL = os.environ.get("UPSTREAM_BASE_URL", "https://game-api.example.com").rstrip("/")

# Shared pacing for background calls on the game's per-IP public budget (1000/60s;
# upstream_budget.py). RPS caps background public GETs process-wide; they pause
# while fewer than RESERVE requests are left, keeping room for page lookups
# and payments. UPSTREAM_BUDGET_RPS=0 turns pacing off (the rollback knob).
UPSTREAM_BUDGET_RPS = float(os.environ.get("UPSTREAM_BUDGET_RPS", "8"))
UPSTREAM_BUDGET_RESERVE = int(os.environ.get("UPSTREAM_BUDGET_RESERVE", "300"))

# Comma-separated lists, e.g. WATCHED_PLAYERS="owner,someinvestor"
WATCHED_PLAYERS = [u.strip() for u in os.environ.get("WATCHED_PLAYERS", "").split(",") if u.strip()]
WATCHED_TOKENS = [t.strip().upper() for t in os.environ.get("WATCHED_TOKENS", "").split(",") if t.strip()]

# Partner API credentials -- never sent to the dashboard's HTML/JS, server-side only.
PARTNER_APP_KEY = os.environ.get("PARTNER_APP_KEY")
PARTNER_APP_SECRET = os.environ.get("PARTNER_APP_SECRET")

# The tracker's own player -- set once, manually, after first logging in
# through the new game account-link flow and copying the playFabId it shows.
OWNER_PLAYFAB_ID = os.environ.get("OWNER_PLAYFAB_ID", "")

# TOTP secret for the owner-only admin-login bypass (see
# the internal design notes). Empty by
# default -- the admin-login endpoint always rejects while unset. Generated
# once via scripts/generate_admin_totp_secret.py, set by hand in .env.
ADMIN_TOTP_SECRET = os.environ.get("ADMIN_TOTP_SECRET", "")

# Hash of the owner's password, required alongside the TOTP code for admin
# login (a werkzeug scrypt hash, never the plain password). Empty = admin
# login always rejects. Generate via scripts/generate_admin_password_hash.py.
ADMIN_PASSWORD_HASH = os.environ.get("ADMIN_PASSWORD_HASH", "")

# CustomId for the persistent PlayFab login (LoginWithCustomID) used to
# reach PlayFab-authed endpoints server-side (gems/raw-inventory, and any
# future PlayFab-authed endpoint) -- see
# the internal design notes. Treat as a
# standing credential, same handling as ADMIN_TOTP_SECRET: never logged,
# never printed, never committed. Empty by default -- playfab_auth.get_session()
# always raises while unset.
PLAYFAB_CUSTOM_ID = os.environ.get("PLAYFAB_CUSTOM_ID", "")

# PlayFab title the game runs on (LoginWithCustomID's TitleId and API host).
PLAYFAB_TITLE_ID = os.environ.get("PLAYFAB_TITLE_ID", "")

# Controls the Secure flag on the login session cookie. Stays false for
# local dev (plain http://localhost); the VM's .env sets this true once
# Caddy/TLS is live (see README.md).
COOKIE_SECURE = os.environ.get("COOKIE_SECURE", "false").lower() == "true"

# Pro purchase plans: plan key -> (cash, days). Cash-anchored: the
# site charges the ELIX equivalent at checkout (pro_pricing.quote). A plain module constant, not an
# env var -- editing requires a redeploy.
PRO_PLANS = {"day": (2_000_000, 1), "week": (12_000_000, 7), "month": (40_000_000, 30)}

# Obsidian Network boards (names.elix / relay.elix), served from their own
# host. NETWORK_POLLING_ENABLED is a kill switch for all network jobs.
NETWORK_API_BASE = os.environ.get("NETWORK_API_BASE", "https://names-api.example.com").rstrip("/")
NAMES_POLL_SECONDS = int(os.environ.get("NAMES_POLL_SECONDS", "60"))
NETWORK_POLLING_ENABLED = os.environ.get("NETWORK_POLLING_ENABLED", "true").lower() in ("1", "true", "yes", "on")
