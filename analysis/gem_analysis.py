"""Small, reusable analyses for the gem market snapshot export."""

import numpy as np
import pandas as pd


def _demo():
    """Self-check for mean_reversion_backtest: a synthetic dip-and-revert
    should produce exactly one profitable trade."""
    at = pd.date_range("2026-01-01", periods=30, freq="h")
    premium = [100.0] * 20 + [90.0] * 3 + [100.0] * 7  # dip then revert
    price = [10.0] * 20 + [9.0] * 3 + [10.0] * 7
    synthetic = pd.DataFrame(
        {
            "gem_type": "Test",
            "at": at,
            "premium_percent": premium,
            "current_price": price,
            "effective_sell_price": price,
        }
    )
    trades, summary = mean_reversion_backtest(synthetic, window=10, entry_z=1.0, exit_z=0.0)
    assert len(trades) == 1, f"expected 1 trade, got {len(trades)}"
    assert trades.iloc[0]["return_pct"] > 0, "synthetic dip-and-revert should be profitable"
    assert summary.loc["Test", "trades"] == 1
    print("gem_analysis self-check passed")


def _normalise(data: pd.DataFrame) -> pd.DataFrame:
    result = data.copy()
    time_column = next(
        (column for column in ("at", "fetched_at", "timestamp") if column in result),
        None,
    )
    if time_column is None:
        raise ValueError("gem data needs at, fetched_at, or timestamp")
    if time_column != "at":
        result["at"] = result[time_column]
    result["at"] = pd.to_datetime(result["at"])
    result = result.sort_values(["gem_type", "at"])
    for column in (
        "current_price", "fair_value", "premium_percent",
        "effective_sell_price", "sell_bonus_percent",
    ):
        if column in result:
            result[column] = pd.to_numeric(result[column], errors="coerce")
    if "premium_percent" not in result and {"current_price", "fair_value"} <= set(result):
        result["premium_percent"] = (result["current_price"] / result["fair_value"] - 1) * 100
    return result


def fair_value_reversion(data: pd.DataFrame) -> pd.DataFrame:
    """Summarize premium level, volatility, and lag-1 reversion by gem."""
    result = _normalise(data)
    summary = result.groupby("gem_type")["premium_percent"].agg(
        observations="count",
        mean_premium_pct="mean",
        premium_std_pct="std",
    )
    summary["premium_lag1_autocorr"] = result.groupby("gem_type")["premium_percent"].apply(
        lambda values: values.autocorr(lag=1)
    )
    return summary


def sell_spread(data: pd.DataFrame) -> pd.DataFrame:
    """Return each snapshot's exit cost relative to its current price."""
    result = _normalise(data)
    result["sell_cost_pct"] = (
        (result["current_price"] - result["effective_sell_price"])
        / result["current_price"]
        * 100
    )
    return result


def cross_gem_return_correlation(data: pd.DataFrame, max_gap_multiple: float = 3.0) -> pd.DataFrame:
    """Correlate common-timestamp returns, excluding oversized sweep gaps."""
    result = _normalise(data)
    prices = result.pivot_table(
        index="at", columns="gem_type", values="current_price", aggfunc="last"
    ).dropna()
    if len(prices) < 2:
        return prices.corr()
    returns = prices.pct_change(fill_method=None)
    gaps = prices.index.to_series().diff()
    median_gap = gaps.median()
    if pd.notna(median_gap) and median_gap > pd.Timedelta(0):
        returns.loc[gaps > median_gap * max_gap_multiple] = np.nan
    return returns.corr()


def condition_transitions(data: pd.DataFrame) -> pd.DataFrame:
    """Count observed condition changes by gem and from/to state."""
    result = _normalise(data)
    result["from_condition"] = result.groupby("gem_type")["condition"].shift()
    transitions = result.dropna(subset=["from_condition", "condition"])
    transitions = transitions[transitions["from_condition"] != transitions["condition"]]
    return (
        transitions.groupby(["gem_type", "from_condition", "condition"])
        .size()
        .rename("count")
        .reset_index()
        .rename(columns={"condition": "to_condition"})
        .sort_values(["gem_type", "from_condition", "to_condition"])
        .reset_index(drop=True)
    )


def premium_volatility(data: pd.DataFrame, window: str | int = "1h") -> pd.DataFrame:
    """Add a rolling premium standard deviation for each gem.

    String windows are pandas time offsets (the default is one hour); an int
    preserves the old fixed-row-count behavior.
    """
    if isinstance(window, int) and window < 2:
        raise ValueError("window must be at least 2")
    result = _normalise(data)
    result["premium_volatility_pct"] = np.nan
    for _, frame in result.groupby("gem_type", sort=False):
        if isinstance(window, str):
            values = frame.set_index("at")["premium_percent"].rolling(window).std()
        else:
            values = frame["premium_percent"].rolling(window).std()
        result.loc[frame.index, "premium_volatility_pct"] = values.to_numpy()
    return result[["gem_type", "at", "premium_percent", "premium_volatility_pct"]]


def _slope_per_day(frame: pd.DataFrame, column: str) -> float:
    values = frame[["at", column]].dropna()
    if len(values) < 2:
        return np.nan
    days = (values["at"] - values["at"].iloc[0]).dt.total_seconds() / 86400
    return float(np.polyfit(days, values[column], 1)[0])


def fair_value_drift(data: pd.DataFrame) -> pd.DataFrame:
    """Compare fair-value trend with current-price deviation from fair value."""
    result = _normalise(data)
    result["current_vs_fair_pct"] = (result["current_price"] / result["fair_value"] - 1) * 100
    rows = []
    for gem_type, frame in result.groupby("gem_type"):
        rows.append(
            {
                "gem_type": gem_type,
                "fair_value_slope_per_day": _slope_per_day(frame, "fair_value"),
                "current_price_slope_per_day": _slope_per_day(frame, "current_price"),
                "current_vs_fair_mean_pct": frame["current_vs_fair_pct"].mean(),
                "current_vs_fair_rmse_pct": np.sqrt((frame["current_vs_fair_pct"] ** 2).mean()),
            }
        )
    return pd.DataFrame(rows).set_index("gem_type")


def mean_reversion_backtest(
    data: pd.DataFrame, window: int = 20, entry_z: float = 1.5, exit_z: float = 0.0
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Long-only premium_percent mean-reversion backtest, per gem.

    Enters when premium_percent drops entry_z rolling-stdevs below its
    rolling mean (buy at current_price), exits when it reverts back above
    rolling_mean - exit_z*std (sell at effective_sell_price, so any real
    sell-side spread is charged). One position at a time per gem.

    ponytail: no market-impact model -- assumes the backtest trader is a
    price-taker who can't move the pool by buying/selling. Fine for "is
    there edge at all"; revisit if reserve_cash/reserve_gems show the pool
    is thin relative to a real trade size (see idea #4 in
    the internal design notes).
    """
    result = _normalise(data)
    trades = []
    for gem_type, frame in result.groupby("gem_type"):
        frame = frame.reset_index(drop=True)
        rolling_mean = frame["premium_percent"].rolling(window).mean()
        rolling_std = frame["premium_percent"].rolling(window).std()
        entry_threshold = rolling_mean - entry_z * rolling_std
        exit_threshold = rolling_mean - exit_z * rolling_std
        position = None
        for i in range(window, len(frame)):
            premium = frame.at[i, "premium_percent"]
            if pd.isna(premium) or pd.isna(entry_threshold[i]):
                continue
            if position is None and premium < entry_threshold[i]:
                position = {
                    "gem_type": gem_type,
                    "entry_at": frame.at[i, "at"],
                    "entry_price": frame.at[i, "current_price"],
                }
            elif position is not None and premium >= exit_threshold[i]:
                exit_price = frame.at[i, "effective_sell_price"]
                position["exit_at"] = frame.at[i, "at"]
                position["exit_price"] = exit_price
                position["return_pct"] = (exit_price / position["entry_price"] - 1) * 100
                trades.append(position)
                position = None
    trades_df = pd.DataFrame(
        trades,
        columns=["gem_type", "entry_at", "entry_price", "exit_at", "exit_price", "return_pct"],
    )
    if trades_df.empty:
        summary = pd.DataFrame(
            columns=["trades", "win_rate_pct", "mean_return_pct", "total_return_pct"]
        )
        summary.index.name = "gem_type"
        return trades_df, summary
    summary = trades_df.groupby("gem_type")["return_pct"].agg(
        trades="count",
        win_rate_pct=lambda s: (s > 0).mean() * 100,
        mean_return_pct="mean",
        total_return_pct="sum",
    )
    return trades_df, summary


def weekday_seasonality(data: pd.DataFrame, max_gap_multiple: float = 3.0) -> pd.DataFrame:
    """Summarize per-gem returns, excluding oversized sweep gaps."""
    result = _normalise(data)
    result["return_pct"] = result.groupby("gem_type")["current_price"].pct_change(
        fill_method=None
    ) * 100
    gap = result.groupby("gem_type")["at"].diff()
    median_gap = gap.groupby(result["gem_type"]).transform("median")
    result.loc[gap > median_gap * max_gap_multiple, "return_pct"] = np.nan
    result["weekday_num"] = result["at"].dt.dayofweek
    result["weekday"] = result["at"].dt.day_name()
    result = result.dropna(subset=["return_pct"])
    return (
        result.groupby(["gem_type", "weekday_num", "weekday"])["return_pct"]
        .agg(
            observations="count",
            mean_return_pct="mean",
            median_return_pct="median",
            return_std_pct="std",
        )
        .reset_index()
        .sort_values(["gem_type", "weekday_num"])
        .reset_index(drop=True)
    )


if __name__ == "__main__":
    _demo()
