"""#472 Obsidian health board: rules fire/don't, missing inputs, lifecycle
thresholds, and the Pro teaser on the route."""

from datetime import datetime, timedelta, timezone

import pytest

import db
import obsidian_health as oh

NOW = datetime(2026, 9, 20, 12, 0, tzinfo=timezone.utc)


def _iso(dt):
    return dt.isoformat(timespec="milliseconds").replace("+00:00", "Z")


def _metrics(**over):
    """A healthy, fully-populated token; override one input per test."""
    m = {
        "status": "live", "lock": "permanent", "pool_elix": 1000.0,
        "pool_change_1h": 0.0, "pool_change_6h": 0.0, "pool_change_24h": 0.0, "pool_change_7d": 0.0,
        "age_days": 30.0, "last_trade_at": "2026-09-20T11:00:00Z", "days_since_trade": 0.1,
        "trades_7d": 10, "trades_prior_7d": 10,
        "health_score": 80, "flags": [], "effective_holders": 20,
        "creator_pct": 0.05, "vest_unclaimed_frac": 0.1, "swap_tax_bps": 100, "creator_burned": 0,
    }
    m.update(over)
    return m


def _fired(m):
    return {f["id"] for f in oh.score(m)["factors"]}


def test_healthy_token_fires_nothing():
    out = oh.score(_metrics())
    assert out["factors"] == [] and out["risk_score"] == 0
    assert out["tier"] == "low" and out["stage"] == "active"


@pytest.mark.parametrize("over,rule", [
    ({"pool_change_7d": -85}, "drain_7d_severe"),
    ({"pool_change_7d": -50}, "drain_7d"),
    ({"pool_change_24h": -30}, "drain_24h"),
    ({"pool_change_1h": -26}, "drain_now"),
    ({"pool_change_6h": -26}, "drain_now"),
    ({"lock": "unlocked"}, "unlocked"),
    ({"status": "paused"}, "not_live"),
    ({"days_since_trade": 20}, "stale_14d"),
    ({"days_since_trade": 5}, "stale_3d"),
    ({"last_trade_at": None, "days_since_trade": None}, "never_traded"),
    ({"trades_7d": 1, "trades_prior_7d": 6}, "activity_decay"),
    ({"health_score": 30}, "upstream_health_low"),
    ({"flags": ["thin_depth"]}, "upstream_flags"),
    ({"effective_holders": 2}, "few_holders"),
    ({"creator_pct": 0.6}, "creator_majority"),
    ({"creator_pct": 0.3}, "creator_large"),
    ({"vest_unclaimed_frac": 0.7}, "vest_overhang"),
    ({"swap_tax_bps": 600}, "high_tax"),
    ({"creator_burned": 10}, "creator_burned"),
])
def test_each_rule_fires_alone(over, rule):
    assert _fired(_metrics(**over)) == {rule}


def test_tiered_rules_are_disjoint():
    assert _fired(_metrics(pool_change_7d=-90)) == {"drain_7d_severe"}
    assert _fired(_metrics(days_since_trade=30)) == {"stale_14d"}
    assert _fired(_metrics(creator_pct=0.9)) == {"creator_majority"}


def test_below_thresholds_do_not_fire():
    assert _fired(_metrics(pool_change_7d=-39, pool_change_24h=-24, pool_change_6h=-24,
                           days_since_trade=2.9, trades_7d=1, trades_prior_7d=3,
                           health_score=40, effective_holders=4, creator_pct=0.19,
                           vest_unclaimed_frac=0.49, swap_tax_bps=499)) == set()


def test_missing_inputs_do_not_fire():
    none = {k: None for k in ("status", "lock", "pool_elix", "pool_change_1h", "pool_change_6h",
                              "pool_change_24h", "pool_change_7d", "age_days", "health_score",
                              "effective_holders", "creator_pct", "vest_unclaimed_frac",
                              "swap_tax_bps", "creator_burned")}
    assert _fired(_metrics(**none)) == set()


def test_score_clamps_and_tiers():
    worst = _metrics(pool_change_7d=-90, pool_change_24h=-90, pool_change_1h=-90, lock="unlocked",
                     status="rugged", days_since_trade=20, health_score=0, flags=["x"])
    assert oh.score(worst)["risk_score"] == 100
    assert oh.score(_metrics(lock="unlocked", days_since_trade=5))["tier"] == "elevated"  # 25
    assert oh.score(_metrics(lock="unlocked", days_since_trade=5, creator_burned=1))["tier"] == "low"  # 20


@pytest.mark.parametrize("over,stage", [
    ({"pool_change_24h": -80}, "rugged"),
    ({"pool_change_7d": -80, "age_days": 1}, "rugged"),  # rugged beats launching
    ({"age_days": 2.9, "last_trade_at": None, "days_since_trade": None}, "launching"),
    ({"days_since_trade": 14}, "dead"),
    ({"last_trade_at": None, "days_since_trade": None}, "dead"),
    ({"days_since_trade": 3}, "fading"),
    ({"trades_7d": 1, "trades_prior_7d": 4}, "fading"),
    ({"pool_change_7d": -40}, "fading"),
    ({"days_since_trade": 2.9, "pool_change_7d": -39}, "active"),
])
def test_lifecycle_thresholds(over, stage):
    assert oh.stage_for(_metrics(**over)) == stage


def _seed(conn, ticker, pools, created=None, trades=()):
    """pools: [(hours_ago, pool_elix)]; trades: [days_ago]."""
    for hours, pool in pools:
        conn.execute(
            "INSERT INTO token_detail (ticker, fetched_at, pool_elix, status, lock) VALUES (?, ?, ?, 'live', 'permanent')",
            (ticker, _iso(NOW - timedelta(hours=hours)), pool),
        )
    if created is not None:
        conn.execute("INSERT INTO token_creation_events (ticker, created_at) VALUES (?, ?)",
                     (ticker, _iso(NOW - timedelta(days=created))))
    for days in trades:
        conn.execute(
            "INSERT INTO dex_feed (at, trader, anonymous, buyback, side, ticker, token_amount, elix_amount, price) "
            "VALUES (?, 'p', 0, 0, 'buy', ?, 1, 1, 1)",
            (_iso(NOW - timedelta(days=days)), ticker),
        )


def test_compute_board_end_to_end(client):
    with db.get_conn() as conn:
        _seed(conn, "RUG", [(200, 1000.0), (25, 900.0), (0.1, 50.0)], created=20, trades=[1])
        _seed(conn, "OK", [(200, 1000.0), (0.1, 1000.0)], created=20, trades=[0.5, 1, 8])
        _seed(conn, "BABY", [(1, 10.0)], created=1)  # too young for any drain window
        conn.execute("INSERT INTO token_creation_events (ticker, created_at) VALUES ('GHOST', ?)",
                     (_iso(NOW - timedelta(days=30)),))

    board = oh.compute_board(now=NOW)
    by = {r["ticker"]: r for r in board["tokens"]}
    assert [r["ticker"] for r in board["tokens"]][0] == "RUG"
    assert by["RUG"]["stage"] == "rugged" and by["RUG"]["pool_change_7d"] == pytest.approx(-95.0)
    assert {"drain_7d_severe", "drain_24h"} <= {f["id"] for f in by["RUG"]["factors"]}
    assert by["OK"]["stage"] == "active" and by["OK"]["trades_7d"] == 2 and by["OK"]["trades_prior_7d"] == 1
    assert by["BABY"]["stage"] == "launching" and by["BABY"]["pool_change_24h"] is None
    assert by["GHOST"]["missing_inputs"] == ["liquidity history", "upstream health", "owner snapshot"]
    assert "never_traded" in {f["id"] for f in by["GHOST"]["factors"]}
    assert board["summary"]["total"] == 4
    assert board["summary"]["by_stage"]["rugged"] == 1
    assert sum(board["summary"]["by_tier"].values()) == 4


def _seed_many(n):
    with db.get_conn() as conn:
        for i in range(n):
            conn.execute("INSERT INTO token_creation_events (ticker, created_at) VALUES (?, '2026-01-01T00:00:00Z')",
                         (f"T{i:02d}",))


def test_route_teases_non_pro(client):
    import app as app_module
    from test_routes import _login_as_plain

    app_module._obsidian_health_cache.reset()
    _seed_many(8)
    _login_as_plain(client)
    body = client.get("/api/obsidian/health").get_json()
    assert body["board"]["locked"] is True
    assert len(body["board"]["rows"]) == app_module.FREE_ANALYTICS_PREVIEW_ROWS
    assert body["board"]["total"] == 8
    assert body["summary"]["total"] == 8  # summary stays free
    assert body["rules"]


def test_route_full_for_pro(client):
    import app as app_module
    from test_routes import _login_as_plain_pro

    app_module._obsidian_health_cache.reset()
    _seed_many(8)
    _login_as_plain_pro(client)
    body = client.get("/api/obsidian/health").get_json()
    assert body["board"]["locked"] is False and len(body["board"]["rows"]) == 8
