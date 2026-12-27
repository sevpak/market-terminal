import pytest

import stats


def test_pct_change_normal():
    assert stats.pct_change([10, 15]) == 50.0


def test_pct_change_needs_two_points():
    assert stats.pct_change([]) is None
    assert stats.pct_change([5]) is None


def test_pct_change_zero_start_is_undefined():
    assert stats.pct_change([0, 5]) is None


def test_pct_change_dust_start_is_undefined():
    # A near-zero (but nonzero) baseline is finite but astronomically
    # large -- treated the same as an exact-zero baseline rather than
    # reporting a technically-correct but meaningless percentage (see
    # DUST_PRICE_FLOOR's docstring for the live incident this guards).
    assert stats.pct_change([2.4e-14, 37.17]) is None
    assert stats.pct_change([stats.DUST_PRICE_FLOOR / 10, 5]) is None
    assert stats.pct_change([stats.DUST_PRICE_FLOOR * 10, 5]) == pytest.approx(
        (5 - stats.DUST_PRICE_FLOOR * 10) / (stats.DUST_PRICE_FLOOR * 10) * 100
    )


def test_pct_change_ignores_nones():
    assert stats.pct_change([None, 10, None, 20]) == 100.0


def test_earnings_surprise_positive_and_negative():
    assert stats.earnings_surprise(120.0, 100.0) == pytest.approx(0.2)
    assert stats.earnings_surprise(80.0, 100.0) == pytest.approx(-0.2)


def test_earnings_surprise_none_inputs():
    assert stats.earnings_surprise(None, 100.0) is None
    assert stats.earnings_surprise(100.0, None) is None


def test_earnings_surprise_near_zero_previous_is_undefined():
    assert stats.earnings_surprise(1000.0, 0.0) is None
    assert stats.earnings_surprise(1000.0, 0.4) is None  # below the floor


def test_earnings_surprise_negative_previous_uses_abs_denominator():
    # previous -50 -> +50 is a +200% swing in magnitude terms
    assert stats.earnings_surprise(50.0, -50.0) == pytest.approx(2.0)


def test_basic_stats_empty():
    assert stats.basic_stats([]) is None


def test_basic_stats_single_value_has_zero_stdev():
    result = stats.basic_stats([7])
    assert result == {"min": 7, "max": 7, "avg": 7, "stdev": 0.0}


def test_basic_stats_normal():
    result = stats.basic_stats([1, 2, 3, 4, 5])
    assert result["min"] == 1
    assert result["max"] == 5
    assert result["avg"] == 3
    assert result["stdev"] > 0


def test_linear_projection_needs_two_points():
    assert stats.linear_projection([]) is None
    assert stats.linear_projection([5]) is None


def test_linear_projection_perfectly_linear_series():
    # y = 2x + 1 for x in [0, 1, 2, 3] -> values [1, 3, 5, 7]; next point (x=4) should be 9
    result = stats.linear_projection([1, 3, 5, 7])
    assert result["slope"] == 2
    assert result["projected_next"] == 9


def test_linear_projection_flat_series_has_zero_slope():
    result = stats.linear_projection([5, 5, 5, 5])
    assert result["slope"] == 0
    assert result["projected_next"] == 5


def test_stock_trader_net_activity_simple_buy_and_sell():
    trades = [
        {"symbol": "VNTR", "side": "buy", "quantity": 10, "price": 5.0},
        {"symbol": "VNTR", "side": "sell", "quantity": 4, "price": 8.0},
    ]
    result = stats.stock_trader_net_activity(trades, {"VNTR": 9.0})

    assert result["totals"]["trade_count"] == 2
    assert result["totals"]["realized_pnl"] == 12.0  # 4 * (8.0 - 5.0)

    pos = result["positions"][0]
    assert pos["symbol"] == "VNTR"
    assert pos["quantity"] == 6
    assert pos["avg_cost"] == 5.0
    assert pos["current_price"] == 9.0
    assert pos["unrealized_pnl"] == 24.0  # 6 * (9.0 - 5.0)


def test_stock_trader_net_activity_sell_with_no_tracked_position():
    # A sell with nothing bought first in our observed history -- expected
    # given our trade history starts when collection began, not when the
    # persona itself started trading. Quantity goes negative; no realized
    # P&L is fabricated since there's no known cost basis.
    trades = [{"symbol": "VNTR", "side": "sell", "quantity": 5, "price": 10.0}]
    result = stats.stock_trader_net_activity(trades, {"VNTR": 10.0})

    assert result["totals"]["realized_pnl"] == 0.0
    pos = result["positions"][0]
    assert pos["quantity"] == -5


def test_stock_trader_net_activity_closed_position_omitted():
    trades = [
        {"symbol": "VNTR", "side": "buy", "quantity": 5, "price": 5.0},
        {"symbol": "VNTR", "side": "sell", "quantity": 5, "price": 6.0},
    ]
    result = stats.stock_trader_net_activity(trades, {"VNTR": 7.0})

    assert result["positions"] == []
    assert result["totals"]["realized_pnl"] == 5.0  # 5 * (6.0 - 5.0)
    assert result["totals"]["unrealized_pnl"] is None


def test_stock_trader_net_activity_skips_malformed_rows():
    trades = [
        {"symbol": None, "side": "buy", "quantity": 5, "price": 5.0},
        {"symbol": "VNTR", "side": "short_open", "quantity": 5, "price": 5.0},
        {"symbol": "VNTR", "side": "buy", "quantity": None, "price": 5.0},
    ]
    result = stats.stock_trader_net_activity(trades, {})

    assert result["totals"]["trade_count"] == 0
    assert result["positions"] == []


def test_stock_trader_net_activity_missing_current_price():
    trades = [{"symbol": "VNTR", "side": "buy", "quantity": 5, "price": 5.0}]
    result = stats.stock_trader_net_activity(trades, {})

    pos = result["positions"][0]
    assert pos["current_price"] is None
    assert pos["unrealized_pnl"] is None
    assert result["totals"]["unrealized_pnl"] is None
