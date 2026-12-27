import pandas as pd
import pytest

from analysis.gem_analysis import (
    condition_transitions,
    cross_gem_return_correlation,
    fair_value_drift,
    fair_value_reversion,
    premium_volatility,
    sell_spread,
    weekday_seasonality,
)


def snapshots():
    rows = []
    prices = {
        "Diamond": [100, 110, 100, 110],
        "Emerald": [50, 55, 50, 55],
    }
    for gem_type, values in prices.items():
        for day, price in enumerate(values):
            rows.append(
                {
                    "gem_type": gem_type,
                    "fetched_at": f"2026-08-{10 + day:02d}T12:00:00+00:00",
                    "current_price": price,
                    "fair_value": 100 if gem_type == "Diamond" else 50,
                    "premium_percent": (price / (100 if gem_type == "Diamond" else 50) - 1) * 100,
                    "effective_sell_price": price * 0.98,
                    "condition": ["FIRM", "FIRM", "WEAK", "FIRM"][day],
                }
            )
    return pd.DataFrame(rows)


def irregular_snapshots():
    rows = []
    timestamps = {
        "Diamond": ["00:00", "00:30", "01:30", "02:00", "02:30", "03:00"],
        "Emerald": ["00:00", "00:30", "01:00", "01:30", "02:00", "02:30", "03:00"],
    }
    prices = {
        "Diamond": [100, 110, 200, 220, 242, 290.4],
        "Emerald": [100, 110, 120, 90, 99, 108.9, 130.68],
    }
    for gem_type in timestamps:
        for at, price in zip(timestamps[gem_type], prices[gem_type]):
            rows.append(
                {
                    "gem_type": gem_type,
                    "fetched_at": f"2026-08-10T{at}:00+00:00",
                    "current_price": price,
                    "premium_percent": price - 100,
                }
            )
    return pd.DataFrame(rows)


def test_fair_value_reversion_summarizes_premium_and_lag_correlation():
    result = fair_value_reversion(snapshots())

    diamond = result.loc["Diamond"]
    assert diamond["observations"] == 4
    assert diamond["mean_premium_pct"] == pytest.approx(5)
    assert diamond["premium_lag1_autocorr"] < 0


def test_sell_spread_reports_exit_cost_as_percent_of_current_price():
    result = sell_spread(snapshots())

    assert (result["sell_cost_pct"].round(6) == 2).all()


def test_cross_gem_correlation_uses_returns_not_price_levels():
    result = cross_gem_return_correlation(snapshots())

    assert result.loc["Diamond", "Emerald"] == 1


def test_cross_gem_correlation_excludes_returns_across_oversized_gaps():
    result = cross_gem_return_correlation(irregular_snapshots(), max_gap_multiple=1.5)

    assert result.loc["Diamond", "Emerald"] == pytest.approx(1)


def test_condition_transitions_counts_state_changes():
    result = condition_transitions(snapshots())

    assert result.loc[0, ["from_condition", "to_condition", "count"]].tolist() == ["FIRM", "WEAK", 1]
    assert result.loc[1, ["from_condition", "to_condition", "count"]].tolist() == ["WEAK", "FIRM", 1]


def test_premium_volatility_is_rolling_per_gem():
    result = premium_volatility(snapshots(), window=2)

    diamond = result[result["gem_type"] == "Diamond"].sort_values("at")
    assert pd.isna(diamond.iloc[0]["premium_volatility_pct"])
    assert diamond.iloc[1]["premium_volatility_pct"] == pytest.approx(7.0710678)


def test_premium_volatility_default_is_time_based():
    data = pd.DataFrame(
        [
            {"gem_type": "Diamond", "fetched_at": "2026-08-10T00:00:00Z", "premium_percent": 0},
            {"gem_type": "Diamond", "fetched_at": "2026-08-10T00:30:00Z", "premium_percent": 10},
            {"gem_type": "Diamond", "fetched_at": "2026-08-10T02:00:00Z", "premium_percent": 20},
        ]
    )

    result = premium_volatility(data)

    assert pd.notna(result.iloc[1]["premium_volatility_pct"])
    assert pd.isna(result.iloc[2]["premium_volatility_pct"])


def test_fair_value_drift_separates_fair_value_slope_from_price_noise():
    data = snapshots()
    data.loc[data["gem_type"] == "Diamond", "fair_value"] = [100, 101, 102, 103]
    result = fair_value_drift(data)

    diamond = result.loc["Diamond"]
    assert diamond["fair_value_slope_per_day"] == pytest.approx(1)
    assert diamond["current_vs_fair_rmse_pct"] > 0


def test_weekday_seasonality_returns_one_row_per_observed_gem_day():
    result = weekday_seasonality(snapshots())

    assert set(result["weekday"]) == {"Tuesday", "Wednesday", "Thursday"}
    assert result["observations"].sum() == 6


def test_weekday_seasonality_excludes_returns_across_oversized_gaps():
    data = irregular_snapshots()
    data = data[data["fetched_at"] < "2026-08-10T02:01:00+00:00"]
    result = weekday_seasonality(data, max_gap_multiple=1.5)

    diamond = result[result["gem_type"] == "Diamond"]
    assert diamond["observations"].sum() == 2
