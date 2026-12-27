#!/usr/bin/env bash
#
# market-terminal VM setup script
# ============================
# Run this ON the VM (Oracle Cloud / Google Cloud / any Ubuntu box) after
# you've SSH'd in and copied this project over. Sets up a Python venv,
# installs dependencies, and configures the tracker to run as a systemd
# service -- so it survives reboots and keeps polling even when nobody's
# looking at the dashboard.
#
# Usage:
#   1. Copy the project to the VM (see README.md for scp/git instructions)
#   2. cd into the project directory
#   3. chmod +x setup_vm.sh && ./setup_vm.sh
#
# Safe to re-run -- it won't duplicate the systemd service or clobber an
# existing .env file with watchlist settings you've already configured.

set -euo pipefail

PROJECT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SERVICE_NAME="market-terminal"
RUN_USER="$(whoami)"
PORT="${PORT:-8080}"

# Once a Caddy/TLS hostname is configured (CADDY_HOSTNAME set below), the
# plain gunicorn port must not be reachable from outside anymore -- a
# session cookie marked Secure (COOKIE_SECURE=true) is silently dropped by
# browsers over plain HTTP, so leaving that path open once login ships
# would let a real in-game transfer request get created with no way to ever
# complete or refund it (see README.md). Binding to loopback
# only means the plain port is only reachable through Caddy's own local
# reverse-proxy hop.
BIND_ADDR="0.0.0.0"
if [ -n "${CADDY_HOSTNAME:-}" ]; then
    BIND_ADDR="127.0.0.1"
fi

echo "== market-terminal VM setup =="
echo "Project directory: $PROJECT_DIR"
echo "Running as user:   $RUN_USER"
echo

# --- 1. System packages -----------------------------------------------
echo "-- Installing system packages (python3, venv, pip) --"
sudo apt-get update -y
sudo apt-get install -y python3 python3-venv python3-pip

# --- 2. Python virtual environment --------------------------------------
echo "-- Setting up virtual environment --"
if [ ! -d "$PROJECT_DIR/venv" ]; then
    python3 -m venv "$PROJECT_DIR/venv"
fi
source "$PROJECT_DIR/venv/bin/activate"
pip install --upgrade pip -q
pip install -r "$PROJECT_DIR/requirements.txt" -q
echo "Dependencies installed."

# --- 3. Environment file -------------------------------------------------
ENV_FILE="$PROJECT_DIR/.env"
if [ ! -f "$ENV_FILE" ]; then
    echo "-- Creating .env (edit this to add WATCHED_PLAYERS / WATCHED_TOKENS / PARTNER_APP_KEY etc.) --"
    cat > "$ENV_FILE" << EOF
# Where the SQLite file lives. On a real VM this is a normal persistent path --
# no volume-mounting workarounds needed like on Railway/Render.
DB_PATH=$PROJECT_DIR/data.db

# How often to poll the free public API (seconds). Its own cache refreshes
# every 15s, so there's no benefit polling faster than that.
POLL_SECONDS=30

# How often to sweep every known ticker (not just WATCHED_TOKENS) through
# the free /token/:ticker endpoint for the market heatmap's liquidity data.
# Separate from POLL_SECONDS -- sweeping 40+ tickers serially every 30s
# would risk the poll cycle taking longer than the interval itself.
TOKEN_SWEEP_SECONDS=60

# How often to sweep every known player (not just WATCHED_PLAYERS) through
# the free /player/:username endpoint for the admin tracking page.
# Separate from POLL_SECONDS -- sweeping a growing player population
# serially every 30s would risk the poll cycle taking longer than the
# interval itself.
PLAYER_SWEEP_SECONDS=60

# How often to poll GET /prices (all 21 stock tickers in one call, no auth
# needed) for the separate stock-economy market feed. Cheap regardless of
# cadence since it's a single request, not a per-ticker sweep. Matches every
# other sweep's cadence (60s) rather than polling more aggressively.
STOCK_SWEEP_SECONDS=60

# How often to poll GET /trades/recent (a fixed-size rolling window of
# stock trades across all tickers, no auth needed -- requested at
# limit=100, confirmed live to actually serve up to 100 rows even though
# the code once requested 50). This is NOT a cursor -- there's no
# since/offset param, so trades between polls beyond the window are
# permanently lost. Live-sampled trade velocity on 2026-08-10: ~4
# trades/sec sustained average, bursts to ~9 trades/sec (100 rows fill in
# as little as ~11.2s at peak). 5s now leaves a much larger safety margin
# than the original 50-row window's ~1s -- tune down further if
# drop-detection warnings (see stock_poller.sweep_stock_trades) show up
# in the logs.
# The endpoint's own rate limit (1000 req / 60s, confirmed via response
# headers) is nowhere near a constraint at this cadence.
STOCK_TRADE_SWEEP_SECONDS=5

# How often to poll GET /gems/prices (all 3 gem types in one call, no auth
# needed) for the gem-market feed -- this is now the sole ongoing source of
# both the hero price (gem_prices table) AND the price-history graph
# (gem_price_history table); see gem_poller.sweep_gem_prices(). There's no
# separate GEM_HISTORY_SWEEP_SECONDS anymore: GET
# /gems/prices/history/{gemType}?range=1h is only ever called once, at
# process startup, as a gap-recovery backfill (gem_poller.sweep_gem_price_history()).
GEM_SWEEP_SECONDS=30

# Directory poll of the whole Obsidian token universe (one authed call).
# See token_owner.sweep_token_universe().
TOKEN_UNIVERSE_SWEEP_SECONDS=300

# Hourly per-token owner/tokenomics snapshot sweep. See
# token_owner.sweep_token_owner_snapshots().
TOKEN_OWNER_SWEEP_SECONDS=3600

# Statistical process control over the stock economy (no upstream calls --
# these read data already collected). The check job scores every tracked
# metric against its live baseline; the recompute job re-estimates the
# statistical/trend baselines weekly. See
# the internal design notes.
STOCK_BASELINE_CHECK_SECONDS=86400
STOCK_BASELINE_RECOMPUTE_SECONDS=604800

# How many entities to fetch concurrently in the full-population sweeps
# (sweep_token_details/sweep_player_details). Bounded on purpose -- stays
# polite to the upstream API. See
# the internal design notes.
SWEEP_FETCH_WORKERS=8

# Base URL of the game's public/partner API, and of the names/relay API.
UPSTREAM_BASE_URL=https://game-api.example.com
NETWORK_API_BASE=https://names-api.example.com

# Background pacing on the game's shared 1000/min public budget (upstream_budget.py).
# UPSTREAM_BUDGET_RPS=0 turns it off.
UPSTREAM_BUDGET_RPS=8
UPSTREAM_BUDGET_RESERVE=300

# Port gunicorn listens on. Must match the firewall/security-list rule you
# opened for this VM (see README.md).
PORT=$PORT

# Comma-separated usernames/tickers to track in depth. Empty = disabled.
WATCHED_PLAYERS=
WATCHED_TOKENS=

# Optional: only if you've registered a dev app at the game's developer portal
PARTNER_APP_KEY=
PARTNER_APP_SECRET=

# Owner's playFabId, set manually after your own first login through the
# game's account-link flow (it's shown to you once you're logged in but not
# yet recognized as owner) -- see the login feature's design doc.
OWNER_PLAYFAB_ID=

# TOTP secret for the owner-only admin-login bypass. Generate once with
# scripts/generate_admin_totp_secret.py on your own machine, paste the value
# here, and restart the service. Empty = the admin-login endpoint always
# rejects (feature inert).
ADMIN_TOTP_SECRET=

# Password hash for the admin login, required together with the TOTP code.
# Generate with scripts/generate_admin_password_hash.py on your own machine
# and paste the whole line it prints. Empty = admin login always rejects.
ADMIN_PASSWORD_HASH=

# CustomId for the persistent PlayFab login (LoginWithCustomID) used to
# reach PlayFab-authed endpoints. Set by hand when ready to use PlayFab
# integration. Empty = the PlayFab login always fails (feature inert).
PLAYFAB_CUSTOM_ID=
PLAYFAB_TITLE_ID=

# Set to true only once the VM is reachable over HTTPS (see the Caddy
# section below / README.md) -- controls the Secure flag on the login
# session cookie. Leave false/unset if serving plain http://.
COOKIE_SECURE=false

# Obsidian Network boards (names.elix / relay.elix collection)
NAMES_POLL_SECONDS=60
NETWORK_POLLING_ENABLED=true

# Where scripts/backup_db.py writes daily gzipped data.db snapshots, and
# how many days of them to keep. A SIBLING of this project directory
# (not inside it) -- deploys rsync --delete this directory, and a
# backups/ subdirectory here would need its own permanent exclude entry
# to survive that, same mistake that deleted the 2026-08-16 incident's
# recovery output.
BACKUP_DIR=$(dirname "$PROJECT_DIR")/backups
BACKUP_RETENTION_DAYS=7
EOF
    echo "Created $ENV_FILE -- edit it now if you want to set WATCHED_PLAYERS/WATCHED_TOKENS."
else
    echo ".env already exists, leaving it as-is."
fi

# --- 4. systemd service ---------------------------------------------------
echo "-- Installing systemd service --"
SERVICE_FILE="/etc/systemd/system/${SERVICE_NAME}.service"
sudo tee "$SERVICE_FILE" > /dev/null << EOF
[Unit]
Description=market-terminal (ELIX/token economy tracker)
After=network.target

[Service]
Type=simple
User=$RUN_USER
WorkingDirectory=$PROJECT_DIR
EnvironmentFile=$ENV_FILE
ExecStart=$PROJECT_DIR/venv/bin/gunicorn --workers 1 --threads 4 --bind $BIND_ADDR:$PORT app:app
Restart=always
RestartSec=5

[Install]
WantedBy=multi-user.target
EOF

sudo systemctl daemon-reload
sudo systemctl enable "$SERVICE_NAME"
sudo systemctl restart "$SERVICE_NAME"

# --- 5. Restricted sudo rule for CI deploys -------------------------------
# Lets the deploy process restart *only* this one service without a
# password -- so a CI SSH key only ever needs to run one narrow command,
# never full sudo. See README.md if you're wiring up GitHub Actions.
SUDOERS_FILE="/etc/sudoers.d/${SERVICE_NAME}-restart"
if [ ! -f "$SUDOERS_FILE" ]; then
    echo "-- Adding restricted sudo rule for service restarts --"
    echo "$RUN_USER ALL=(ALL) NOPASSWD: /bin/systemctl restart ${SERVICE_NAME}" | sudo tee "$SUDOERS_FILE" > /dev/null
    sudo chmod 440 "$SUDOERS_FILE"
    sudo visudo -c -f "$SUDOERS_FILE" > /dev/null || { echo "sudoers syntax check failed, removing"; sudo rm -f "$SUDOERS_FILE"; }
fi

# --- 6. Caddy (optional, for HTTPS) ---------------------------------------
# Only needed if you want a real HTTPS hostname in front of the plain
# http://<ip>:$PORT this script already gives you -- e.g. because a
# feature (like account login) needs to set a session cookie. Skipped by
# default; opt in by setting CADDY_HOSTNAME to a real domain/subdomain
# that already points its DNS A record at this VM's IP (see README.md
# for why a GCP-assigned reverse-DNS hostname does NOT work here --
# googleusercontent.com's CAA record blocks third-party CAs).
if [ -n "${CADDY_HOSTNAME:-}" ]; then
    echo "-- Installing Caddy for $CADDY_HOSTNAME --"
    if ! command -v caddy >/dev/null 2>&1; then
        sudo apt-get install -y debian-keyring debian-archive-keyring apt-transport-https curl
        curl -1sLf 'https://dl.cloudsmith.io/public/caddy/stable/gpg.key' | sudo gpg --dearmor -o /usr/share/keyrings/caddy-stable-archive-keyring.gpg
        curl -1sLf 'https://dl.cloudsmith.io/public/caddy/stable/debian.deb.txt' | sudo tee /etc/apt/sources.list.d/caddy-stable.list
        sudo apt-get update -y
        sudo apt-get install -y caddy
    else
        echo "Caddy already installed, skipping install."
    fi
    # header @matcher runs before reverse_proxy in Caddy's default directive
    # order regardless of Caddyfile line order, so a plain `header` directive
    # here would only ADD to Flask's own Cache-Control response header rather
    # than replace it, producing two Cache-Control values on the same
    # response (undefined behavior in browsers). Use reverse_proxy's
    # header_down instead -- it rewrites the actual upstream response header
    # after the proxy runs, guaranteeing exactly one value survives.
    sudo tee /etc/caddy/Caddyfile > /dev/null << EOF
$CADDY_HOSTNAME {
    encode zstd gzip
    @assets path /assets/*
    handle @assets {
        reverse_proxy localhost:$PORT {
            header_down Cache-Control "public, max-age=31536000, immutable"
        }
    }
    handle {
        reverse_proxy localhost:$PORT {
            header_down Cache-Control "no-store"
        }
    }
    header {
        Strict-Transport-Security "max-age=31536000; includeSubDomains"
        X-Content-Type-Options "nosniff"
        X-Frame-Options "DENY"
        Referrer-Policy "strict-origin-when-cross-origin"
        Permissions-Policy "geolocation=(), camera=(), microphone=()"
        Content-Security-Policy "frame-ancestors 'none'"
    }
}
EOF
    sudo systemctl restart caddy
    echo "Caddy configured for https://$CADDY_HOSTNAME"
    echo "Make sure ports 80 and 443 are open in your firewall (see README.md)."
else
    echo "-- Skipping Caddy/HTTPS (CADDY_HOSTNAME not set) --"
fi

# --- 7. Swap file ----------------------------------------------------------
# 2GB swap file as an OOM safety net -- this VM's total RAM leaves very
# little headroom (~955Mi on the free-tier instance size used for this
# project), and with no swap at all a memory spike gets no cushion: the
# kernel OOM-killer just picks a process (likely gunicorn) and kills it
# outright, no warning. vm.swappiness is set low (10) on purpose so this
# stays an emergency reserve rather than routine paging -- SQLite's OS
# page cache for data.db is what keeps query latency reasonable, and a
# high swappiness would encourage the kernel to page that out in favor of
# swap instead, making things slower day-to-day. See
# the internal design notes.
echo "-- Ensuring swap file exists --"
SWAP_FILE="/swapfile"
if [ ! -f "$SWAP_FILE" ]; then
    sudo fallocate -l 2G "$SWAP_FILE"
    sudo chmod 600 "$SWAP_FILE"
    sudo mkswap "$SWAP_FILE"
fi
if ! sudo swapon --show=NAME --noheadings | grep -qx "$SWAP_FILE"; then
    sudo swapon "$SWAP_FILE"
fi
if ! grep -q "^$SWAP_FILE " /etc/fstab; then
    echo "$SWAP_FILE none swap sw 0 0" | sudo tee -a /etc/fstab > /dev/null
fi
echo "vm.swappiness=10" | sudo tee /etc/sysctl.d/60-market-terminal-swappiness.conf > /dev/null
sudo sysctl -p /etc/sysctl.d/60-market-terminal-swappiness.conf > /dev/null
echo "Swap ready:"
sudo swapon --show

# --- 8. journald size cap ---------------------------------------------------
# Caps total on-disk journal size as a backstop, independent of the
# app-level logging verbosity reduction (poller.py/gem_poller.py/
# stock_poller.py now log routine sweep success at DEBUG, and
# app.py silences APScheduler's own per-tick INFO chatter) -- so total
# journal disk usage stays bounded even if verbosity creeps up again
# later for an unrelated reason. See
# the internal design notes.
echo "-- Capping journald disk usage --"
sudo mkdir -p /etc/systemd/journald.conf.d
sudo tee /etc/systemd/journald.conf.d/market-terminal.conf > /dev/null << 'EOF'
[Journal]
SystemMaxUse=200M
EOF
sudo systemctl restart systemd-journald
echo "journald disk usage after cap:"
journalctl --disk-usage

# --- 9. Disable the Ops Agent (both sub-agents) -----------------------------
# The Ops Agent's metrics sub-agent (...-opentelemetry-collector.service)
# has been crash-looping on a missing IAM permission
# (monitoring.timeSeries.create denied) since at least 2026-08-11, spewing
# a full stack trace to /var/log/syslog every ~3-4s. The logging sub-agent
# (...-fluent-bit.service) was PREVIOUSLY believed fine and left running --
# that was wrong. It has the same missing-IAM-role problem
# (logging.logEntries.create denied, confirmed present since this VM's
# very first boot on 2026-07-21) and was found on 2026-08-16 to have
# quietly accumulated 665MB of local self-logging retrying failed
# uploads, forever. Cloud Monitoring/Logging aren't used for this VM
# (nothing in this repo references a dashboard/alert built on either), so
# the fix for both is the same: stop trying rather than spend an IAM
# change on a feature nobody uses. Masked (not just stopped) so systemd
# won't re-trigger either via the parent google-cloud-ops-agent.service
# unit's dependency. See
# the internal design notes and
# docs/incident-report-2026-08-16-db-corruption.md.
echo "-- Disabling the Ops Agent (metrics + logging sub-agents) --"
for unit in google-cloud-ops-agent-opentelemetry-collector.service google-cloud-ops-agent-fluent-bit.service; do
    if systemctl list-unit-files "$unit" >/dev/null 2>&1; then
        sudo systemctl stop "$unit" || true
        sudo systemctl mask "$unit"
        echo "$unit disabled."
    else
        echo "$unit not present, skipping."
    fi
done

# --- 10. Database backup ----------------------------------------------------
# scripts/backup_db.py: VACUUM INTO snapshot, gzip, prune anything older
# than BACKUP_RETENTION_DAYS. Exists because of
# docs/incident-report-2026-08-16-db-corruption.md -- that incident's data
# was only recoverable by luck; this is what makes the next one a restore
# instead of a multi-hour forensic recovery. Runs every third day at 04:00
# Pacific local time. The app's pollers run continuously with no real quiet
# period, so this is just a fixed low-traffic-by-convention time rather than
# a genuine idle window. A systemd timer (not cron) matches this project's
# existing service-management style. BACKUP_DIR defaults to a SIBLING of this
# repo directory (../backups) specifically so it's never inside the deploy
# rsync's target and never needs its own exclude entry -- see config.py's
# BACKUP_DIR comment for why that matters.
echo "-- Installing database backup timer --"
BACKUP_SERVICE_FILE="/etc/systemd/system/${SERVICE_NAME}-backup.service"
sudo tee "$BACKUP_SERVICE_FILE" > /dev/null << EOF
[Unit]
Description=market-terminal daily database backup

[Service]
Type=oneshot
User=$RUN_USER
WorkingDirectory=$PROJECT_DIR
EnvironmentFile=$ENV_FILE
ExecStart=$PROJECT_DIR/venv/bin/python3 $PROJECT_DIR/scripts/backup_db.py
EOF

BACKUP_TIMER_FILE="/etc/systemd/system/${SERVICE_NAME}-backup.timer"
sudo tee "$BACKUP_TIMER_FILE" > /dev/null << EOF
[Unit]
Description=Run market-terminal database backup every third day

[Timer]
OnCalendar=*-*-01/3 04:00:00 America/Los_Angeles
Persistent=true

[Install]
WantedBy=timers.target
EOF

sudo systemctl daemon-reload
sudo systemctl enable --now "${SERVICE_NAME}-backup.timer"
echo "Backup timer installed -- next run:"
systemctl list-timers "${SERVICE_NAME}-backup.timer" --no-pager | head -n 2

echo
echo "== Done =="
echo "Service status:"
sudo systemctl status "$SERVICE_NAME" --no-pager -l | head -n 8
echo
echo "Next steps:"
echo "  - Check it's actually reachable: curl http://localhost:$PORT/api/status"
echo "  - View logs any time:  sudo journalctl -u $SERVICE_NAME -f"
echo "  - Edit $ENV_FILE and run 'sudo systemctl restart $SERVICE_NAME' to apply changes"
echo "  - Make sure port $PORT is open in your cloud provider's firewall/security list"
echo "    (see README.md) -- that's the #1 reason a freshly-deployed VM isn't reachable."
