"""
market-terminal analysis starter
=============================

Organized around the four classic analysis types:

  1. DESCRIPTIVE  -- what happened (summary stats, trends, distributions)
  2. DIAGNOSTIC   -- why it happened (correlations, flagged anomalies)
  3. PREDICTIVE   -- what's likely next (forecasting, regression/ML)
  4. PRESCRIPTIVE -- what to do about it (rule-based flags, optimization)

Written in "# %%" cell blocks -- opens as a notebook in VS Code's Python
extension or Jupyter (via jupytext), or just run top to bottom as a plain
script: `python analysis_starter.py`.

Point BASE_URL at your deployed tracker. The crypto sections pull fresh data
over HTTP from /api/export/*.csv and /api/history/*; the admin-gated stock
and gem sections read the local data.db directly, so run this on a machine
with a local copy of that database.

A note on sections 3 and 4: forecasting and optimization are only as good
as the history behind them. With a few days of data, treat their output as
"the framework is wired up and ready" rather than "here are real signals" --
the more history accumulates, the more these start meaning something.

Needs: pandas, numpy, matplotlib, scikit-learn
    pip install pandas numpy matplotlib scikit-learn --break-system-packages
"""

# %%
import os
import sqlite3
import sys
from pathlib import Path

import matplotlib
matplotlib.use("Agg")  # headless-safe; drop this line if running interactively
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import db

try:
    from gem_analysis import (
        condition_transitions,
        cross_gem_return_correlation,
        fair_value_drift,
        fair_value_reversion,
        premium_volatility,
        sell_spread,
        weekday_seasonality,
    )
except ImportError:
    from analysis.gem_analysis import (
        condition_transitions,
        cross_gem_return_correlation,
        fair_value_drift,
        fair_value_reversion,
        premium_volatility,
        sell_spread,
        weekday_seasonality,
    )

BASE_URL = "http://localhost:8080"  # <-- change to your deployed URL; gem/stock data is read from local data.db
OUT_DIR = "charts"
os.makedirs(OUT_DIR, exist_ok=True)


def get_csv(table: str) -> pd.DataFrame:
    return pd.read_csv(f"{BASE_URL}/api/export/{table}.csv")


def get_table_from_db(table: str) -> pd.DataFrame:
    """Read admin-gated analysis tables from local data.db.

    gem_prices/gem_price_history (and stocks) are deliberately absent from
    the public EXPORTABLE_TABLES route. Do not add them there to support
    offline analysis.
    """
    try:
        with db.get_conn() as conn:
            return pd.read_sql_query(f"SELECT * FROM {table}", conn)
    except (sqlite3.OperationalError, pd.errors.DatabaseError):
        return pd.DataFrame()


def get_json(path: str) -> pd.DataFrame:
    """For endpoints that return a JSON *list* of records."""
    return pd.read_json(f"{BASE_URL}{path}")


def get_raw(path: str):
    """For endpoints that return a JSON *object* (dict) -- pd.read_json
    mishandles these, so fetch and parse manually."""
    import json
    import urllib.request
    with urllib.request.urlopen(f"{BASE_URL}{path}") as resp:
        return json.loads(resp.read())


def savefig(name):
    plt.tight_layout()
    plt.savefig(f"{OUT_DIR}/{name}", dpi=150)
    plt.close()


# ==========================================================================
# 1. DESCRIPTIVE -- summarize what's happened so far
# ==========================================================================

# %% 1.1 Price summary stats + trend
snapshots = get_csv("snapshots")
snapshots["at"] = pd.to_datetime(snapshots["at"])
snapshots = snapshots.sort_values("at").set_index("at")
price = snapshots["elix_price"].dropna()
returns = price.pct_change().dropna()

print("--- ELIX price: descriptive stats ---")
print(price.describe())
print(f"skew: {price.skew():.3f}   kurtosis: {price.kurtosis():.3f}")

fig, axes = plt.subplots(2, 1, figsize=(10, 6), sharex=True)
axes[0].plot(price.index, price.values, color="#e8823d", linewidth=1)
axes[0].set_title("ELIX price")
axes[1].plot(returns.rolling(50).std().index, returns.rolling(50).std().values, color="#5b8a9c", linewidth=1)
axes[1].set_title("Rolling volatility (50-sample window)")
savefig("01_price_volatility.png")

# %% 1.2 Wealth concentration tiers over time
tiers = get_json("/api/history/elix-tiers")
if not tiers.empty:
    tiers["at"] = pd.to_datetime(tiers["at"])
    tiers = tiers.sort_values("at").set_index("at")
    tier_pct = tiers[["t1", "t2_10", "t11_50", "rest"]].div(tiers["total"], axis=0) * 100
    fig, ax = plt.subplots(figsize=(10, 5))
    ax.stackplot(
        tier_pct.index, tier_pct["t1"], tier_pct["t2_10"], tier_pct["t11_50"], tier_pct["rest"],
        labels=["Top holder", "#2-10", "#11-50", "Everyone else"],
        colors=["#e8823d", "#c9915f", "#5b8a9c", "#3a4250"],
    )
    ax.set_title("Share of circulating ELIX by holder tier")
    ax.legend(loc="upper left", fontsize=8)
    savefig("02_wealth_tiers.png")

# %% 1.3 Economy health: secured %, live/vaulted/timelocked token counts
sec = get_json("/api/history/liquidity-security")
if not sec.empty:
    sec["at"] = pd.to_datetime(sec["at"])
    sec = sec.sort_values("at").set_index("at")
    sec["secured_pct"] = sec["secured_elix"] / sec["pooled_elix"] * 100
    fig, axes = plt.subplots(2, 1, figsize=(10, 6), sharex=True)
    axes[0].plot(sec.index, sec["secured_pct"], color="#8fae6b")
    axes[0].set_title("% of pooled ELIX secured (locked/vaulted)")
    axes[1].plot(sec.index, sec["live_tokens"], label="live")
    axes[1].plot(sec.index, sec["vaulted_tokens"], label="vaulted")
    axes[1].plot(sec.index, sec["timelocked_tokens"], label="timelocked")
    axes[1].set_title("Token counts by status")
    axes[1].legend(fontsize=8)
    savefig("03_economy_health.png")

# %% 1.4 Trade size distribution
dex = get_csv("dex_feed")
if not dex.empty:
    dex["at"] = pd.to_datetime(dex["at"])
    dex["elix_amount"] = pd.to_numeric(dex["elix_amount"], errors="coerce")
    fig, ax = plt.subplots(figsize=(8, 4))
    ax.hist(np.log10(dex["elix_amount"].clip(lower=1e-9)), bins=60, color="#5b8a9c")
    ax.set_title("Distribution of dex trade sizes (log10 ELIX)")
    savefig("04_trade_size_distribution.png")


# %% 1.5 Watched player portfolio value over time (if WATCHED_PLAYERS is set)
USERNAME = "owner"  # change to match your WATCHED_PLAYERS
player_hist = get_raw(f"/api/watchlist/players/{USERNAME}/history")
portfolio = pd.DataFrame(player_hist.get("portfolio", []))
if not portfolio.empty:
    portfolio["fetched_at"] = pd.to_datetime(portfolio["fetched_at"])
    portfolio = portfolio.sort_values("fetched_at")
    fig, ax = plt.subplots(figsize=(10, 4))
    ax.plot(portfolio["fetched_at"], portfolio["portfolio_elix"], color="#e8823d")
    ax.set_title(f"{USERNAME}: portfolio value over time (ELIX)")
    savefig("06_player_portfolio.png")
else:
    print(f"No history yet for {USERNAME} -- check WATCHED_PLAYERS and give the tracker time to run.")


# %% 1.6 Gem market mechanics
# These use gem_prices rather than gem_price_history because the snapshot
# table carries fair value, premium, condition, and effective sell price.
gem_snapshots = get_table_from_db("gem_prices")
if gem_snapshots.empty:
    print("\nNo gem snapshots yet -- let the gem poller run before analyzing them.")
else:
    gem_reversion = fair_value_reversion(gem_snapshots)
    print("\n--- Gem fair-value reversion ---")
    print(gem_reversion.round(3).to_string())

    gem_spread = sell_spread(gem_snapshots)
    spread_summary = gem_spread.groupby("gem_type")["sell_cost_pct"].agg(
        observations="count", mean_sell_cost_pct="mean", p95_sell_cost_pct=lambda values: values.quantile(0.95)
    )
    print("\n--- Gem sell-side liquidity cost ---")
    print(spread_summary.round(3).to_string())

    print("\n--- Cross-gem return correlation ---")
    print(cross_gem_return_correlation(gem_snapshots).round(3).to_string())

    transitions = condition_transitions(gem_snapshots)
    print("\n--- Gem condition transitions ---")
    print(transitions.to_string(index=False) if not transitions.empty else "No condition changes yet.")

    rolling_premium = premium_volatility(gem_snapshots)  # one-hour time-based window
    latest_volatility = (
        rolling_premium.dropna(subset=["premium_volatility_pct"])
        .sort_values("at")
        .groupby("gem_type")
        .tail(1)
        .set_index("gem_type")[["at", "premium_volatility_pct"]]
    )
    print("\n--- Latest rolling premium volatility (1h window) ---")
    print(latest_volatility.round(3).to_string() if not latest_volatility.empty else "Not enough snapshots for rolling volatility.")

    print("\n--- Fair-value drift vs. current-price noise ---")
    print(fair_value_drift(gem_snapshots).round(3).to_string())

    print("\n--- Weekday return seasonality ---")
    seasonality = weekday_seasonality(gem_snapshots)
    print(seasonality.round(3).to_string(index=False) if not seasonality.empty else "Not enough snapshots for return seasonality.")

    fig, axes = plt.subplots(2, 1, figsize=(10, 6), sharex=True)
    plotted = gem_snapshots.copy()
    plotted["at"] = pd.to_datetime(plotted["fetched_at"])
    for gem_type, frame in plotted.sort_values("at").groupby("gem_type"):
        axes[0].plot(frame["at"], frame["premium_percent"], label=gem_type)
        axes[1].plot(frame["at"], gem_spread.loc[frame.index, "sell_cost_pct"], label=gem_type)
    axes[0].set_title("Gem premium over fair value")
    axes[0].set_ylabel("premium %")
    axes[1].set_title("Gem sell-side liquidity cost")
    axes[1].set_ylabel("cost %")
    axes[1].legend(fontsize=8)
    savefig("07_gem_premium_and_sell_cost.png")

    fair_plot = plotted.dropna(subset=["current_price", "fair_value"])
    if not fair_plot.empty:
        fig, ax = plt.subplots(figsize=(10, 4))
        for gem_type, frame in fair_plot.sort_values("at").groupby("gem_type"):
            ax.plot(frame["at"], frame["current_price"], label=f"{gem_type} current")
            ax.plot(frame["at"], frame["fair_value"], linestyle="--", label=f"{gem_type} fair")
        ax.set_title("Gem current price vs. fair value")
        ax.legend(fontsize=8, ncol=2)
        savefig("08_gem_current_vs_fair_value.png")

    if not seasonality.empty:
        fig, ax = plt.subplots(figsize=(9, 4))
        seasonality.pivot(index="weekday", columns="gem_type", values="mean_return_pct").reindex(
            ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]
        ).plot.bar(ax=ax)
        ax.set_title("Average gem return by weekday")
        ax.set_ylabel("mean return %")
        ax.axhline(0, color="black", linewidth=0.7)
        savefig("09_gem_weekday_seasonality.png")


# ==========================================================================
# 2. DIAGNOSTIC -- why: correlations, drill-downs, flagged anomalies
# ==========================================================================

# %% 2.1 Correlation matrix among key economy metrics
merged = snapshots[["elix_price", "elix_gini", "elix_top10_pct", "elix_holders", "dex_volume_elix_24h"]].dropna()
if not sec.empty:
    merged = merged.join(sec[["secured_pct"]], how="left")
corr = merged.corr()
print("\n--- Correlation matrix ---")
print(corr.round(3))

fig, ax = plt.subplots(figsize=(6, 5))
im = ax.imshow(corr.values, cmap="RdBu_r", vmin=-1, vmax=1)
ax.set_xticks(range(len(corr.columns)), corr.columns, rotation=45, ha="right", fontsize=8)
ax.set_yticks(range(len(corr.columns)), corr.columns, fontsize=8)
for (i, j), v in np.ndenumerate(corr.values):
    ax.text(j, i, f"{v:.2f}", ha="center", va="center", fontsize=7)
plt.colorbar(im)
ax.set_title("Correlation: price, concentration, volume, security")
savefig("05_correlation_matrix.png")

# %% 2.2 Whale trades + a lead-lag check against price moves
if not dex.empty:
    threshold = dex["elix_amount"].quantile(0.99)
    whales = dex[dex["elix_amount"] >= threshold].sort_values("elix_amount", ascending=False)
    print(f"\nWhale threshold (99th pct): {threshold:,.2f} ELIX -- {len(whales)} trades flagged")
    print(whales[["at", "trader", "ticker", "side", "elix_amount"]].head(10).to_string(index=False))

    # Diagnostic question: does a burst of whale sell volume tend to precede
    # a price drop in the following window? This is a correlation check, not
    # a causal claim -- treat it as a lead worth investigating, not a verdict.
    whale_sells = dex[(dex["elix_amount"] >= threshold) & (dex["side"] == "sell")]
    whale_sell_counts = whale_sells.set_index("at").resample("1h").size()
    price_hourly = price.resample("1h").last()
    fwd_return = price_hourly.pct_change().shift(-1)  # next hour's return
    lead_lag = pd.concat([whale_sell_counts.rename("whale_sells"), fwd_return.rename("next_hr_return")], axis=1, sort=True).dropna()
    if len(lead_lag) > 5:
        r = lead_lag["whale_sells"].corr(lead_lag["next_hr_return"])
        print(f"Correlation between hourly whale-sell count and next-hour return: {r:.3f} (n={len(lead_lag)})")
    else:
        print("Not enough overlapping hourly data yet for the whale-sell lead-lag check.")

# %% 2.3 Wash-trading candidates: same trader flipping side within 60s
if not dex.empty:
    dex_sorted = dex.sort_values(["trader", "ticker", "at"])
    dex_sorted["prev_side"] = dex_sorted.groupby(["trader", "ticker"])["side"].shift(1)
    dex_sorted["prev_at"] = dex_sorted.groupby(["trader", "ticker"])["at"].shift(1)
    dex_sorted["gap_seconds"] = (dex_sorted["at"] - dex_sorted["prev_at"]).dt.total_seconds()
    flips = dex_sorted[(dex_sorted["side"] != dex_sorted["prev_side"]) & (dex_sorted["gap_seconds"] < 60)]
    print(f"\n{len(flips)} same-trader buy/sell flips within 60s (candidates worth a manual look, not proof of anything)")


# ==========================================================================
# 3. PREDICTIVE -- what's likely next
# ==========================================================================

# %% 3.1 Naive baselines: last-value and moving-average forecasts
# Always compute these first -- a fancier model that can't beat "tomorrow
# looks like today" isn't earning its complexity yet.
naive_forecast = price.shift(1)
ma_forecast = price.rolling(10).mean().shift(1)
actual = price
naive_mae = (actual - naive_forecast).abs().mean()
ma_mae = (actual - ma_forecast).abs().mean()
print(f"\n--- Baselines (mean absolute error, in ELIX) ---")
print(f"naive (last value):    {naive_mae:.4f}")
print(f"10-sample moving avg:  {ma_mae:.4f}")

# %% 3.2 Random forest regressor on lagged features
# Predicts next-observation return from a handful of engineered features.
# This is a starting point, not a trading signal -- with only a few days of
# data the model has almost nothing to learn from yet. Re-run this as
# history grows and watch whether test-set R^2 actually improves; if it
# doesn't, that itself is a useful (if unglamorous) finding.
from sklearn.ensemble import RandomForestRegressor
from sklearn.model_selection import train_test_split
from sklearn.metrics import mean_absolute_error, r2_score

feat = pd.DataFrame(index=snapshots.index)
feat["return"] = snapshots["elix_price"].pct_change()
feat["lag1"] = feat["return"].shift(1)
feat["lag2"] = feat["return"].shift(2)
feat["rolling_vol"] = feat["return"].rolling(10).std()
feat["gini"] = snapshots["elix_gini"]
feat["holders"] = snapshots["elix_holders"]
feat["dex_volume"] = snapshots["dex_volume_elix_24h"]
feat["target"] = feat["return"].shift(-1)  # predict the NEXT return
feat = feat.dropna()

if len(feat) > 50:
    X = feat.drop(columns=["target", "return"])
    y = feat["target"]
    X_train, X_test, y_train, y_test = train_test_split(X, y, test_size=0.25, shuffle=False)  # time series: no shuffling
    model = RandomForestRegressor(n_estimators=200, max_depth=4, random_state=42)
    model.fit(X_train, y_train)
    preds = model.predict(X_test)
    print(f"\n--- Random forest: next-period return ---")
    print(f"test MAE: {mean_absolute_error(y_test, preds):.5f}   test R2: {r2_score(y_test, preds):.4f}")
    print("(R2 near 0 or negative just means: not enough signal yet given how little history exists.)")

    importances = pd.Series(model.feature_importances_, index=X.columns).sort_values(ascending=False)
    print("\nFeature importances:")
    print(importances.round(3))
else:
    print("\nNot enough history yet for the random forest section (needs 50+ snapshots after feature engineering).")


# ==========================================================================
# 4. PRESCRIPTIVE -- what to do about it
# ==========================================================================

# %% 4.1 Rule-based per-token risk flags
# A simple, transparent heuristic -- not a model, just explicit thresholds
# you can (and should) adjust once you know what "normal" looks like for
# this economy. The point is a legible starting point, not a black box.
token_detail = get_json("/api/watchlist/tokens")
if not token_detail.empty:
    td = token_detail.copy()
    td["secured_pct"] = td.get("secured_elix", 0) / td["pool_elix"].replace(0, np.nan) * 100
    td["burned_pct"] = td["burned"] / td["supply"].replace(0, np.nan) * 100

    def risk_flag(row):
        flags = []
        if row.get("secured_pct", 100) < 50:
            flags.append("low security")
        if row.get("lock") not in ("permanent",):
            flags.append("unlocked/temp-locked")
        if not flags:
            return "ok"
        return ", ".join(flags)

    td["risk_flags"] = td.apply(risk_flag, axis=1)
    print("\n--- Token risk flags (heuristic, tune thresholds yourself) ---")
    print(td[["ticker", "secured_pct", "lock", "risk_flags"]].to_string(index=False))
else:
    print("\nNo watched-token detail yet -- set WATCHED_TOKENS and let the tracker run a while.")

# %% 4.2 Minimum-variance allocation across tokens with overlapping history
# Classic Markowitz-style prescriptive output: given historical volatility
# and co-movement, what weighting minimizes portfolio variance? Needs at
# least 2 tokens with overlapping price history -- with only one watched
# token so far this will just explain why it's skipping.
WATCHED_TICKERS = ["ORBIT", "ETHER"]  # extend as you watch more tokens
price_series = {}
for tk in WATCHED_TICKERS:
    h = get_raw(f"/api/tokens/{tk}/price-history")
    hist = pd.DataFrame(h.get("history", []))
    if not hist.empty:
        time_col = "fetched_at" if "fetched_at" in hist.columns else "snapshot_at"
        hist[time_col] = pd.to_datetime(hist[time_col])
        price_series[tk] = hist.set_index(time_col)["price"]

if len(price_series) >= 2:
    price_df = pd.DataFrame(price_series).dropna()
    rets = price_df.pct_change().dropna()
    cov = rets.cov()
    inv_cov = np.linalg.pinv(cov.values)
    ones = np.ones(len(cov))
    weights = inv_cov @ ones / (ones @ inv_cov @ ones)
    weights = pd.Series(weights, index=cov.columns).clip(lower=0)
    weights = weights / weights.sum()
    print("\n--- Minimum-variance allocation suggestion ---")
    print(weights.round(3))
    print("(Educational -- this is a mechanical variance-minimizer, not investment advice,")
    print(" and it's only as good as the price history feeding it.)")
else:
    print(f"\nOnly {len(price_series)}/{len(WATCHED_TICKERS)} tickers have overlapping history -- "
          f"add more to WATCHED_TOKENS and re-run once they've accumulated some history.")

print("\nDone. Charts saved to ./charts/")
