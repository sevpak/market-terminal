import pytest

import obsidian_traders
from test_routes import _login_as_plain, _login_as_plain_pro


def _t(trader, side, ticker, qty, elix):
    return {"trader": trader, "side": side, "ticker": ticker, "token_amount": qty, "elix_amount": elix}


def test_replay_avg_cost_and_partial_basis_coverage():
    trades = [
        _t("alice", "buy", "AAA", 10, 10),   # @1
        _t("alice", "buy", "AAA", 10, 30),   # @3 -> avg 2
        _t("alice", "sell", "AAA", 5, 20),   # @4: +10
        _t("alice", "sell", "AAA", 20, 40),  # @2: 15 matched -> 0, 5 unmatched (10 elix)
        _t("alice", "sell", "BBB", 4, 8),    # no basis at all
    ]
    a = obsidian_traders.replay(trades, {})["alice"]
    assert a["realized_pnl_elix"] == pytest.approx(10.0)
    assert a["buy_volume_elix"] == 40 and a["sell_volume_elix"] == 68
    assert a["trades"] == 5 and a["tokens_traded"] == 2
    assert a["closing_sells"] == 2 and a["win_rate_pct"] == 50
    assert a["unmatched_sell_elix"] == pytest.approx(18.0)  # 10 (AAA excess) + 8 (BBB)
    assert a["basis_coverage_pct"] == pytest.approx(100 * 50 / 68)
    assert a["best_token"] == {"ticker": "AAA", "realized_pnl_elix": pytest.approx(10.0)}


def test_replay_merges_approved_aliases_and_case_variants():
    trades = [
        _t("OldName", "buy", "AAA", 10, 10),
        _t("newname", "sell", "AAA", 10, 20),
    ]
    out = obsidian_traders.replay(trades, {"oldname": "NewName"})
    assert list(out) == ["newname"]
    assert out["newname"]["realized_pnl_elix"] == pytest.approx(10.0)


def test_replay_respects_cutoffs():
    trades = [
        {**_t("oldname", "buy", "AAA", 10, 10), "at": "2026-10-15T00:00:00Z"},     # before: the original player
        {**_t("oldname", "sell", "AAA", 10, 30), "at": "2026-11-15T00:00:00Z"},    # after: the name's new holder
    ]
    out = obsidian_traders.replay(trades, {"oldname": "NewName"}, {"oldname": "2026-11-01T00:00:00"})
    assert out["newname"]["buy_volume_elix"] == 10 and out["newname"]["trades"] == 1
    assert out["oldname"]["sell_volume_elix"] == 30 and out["oldname"]["trades"] == 1
    assert out["oldname"]["realized_pnl_elix"] == 0   # the new holder never held a position


def _seed(rows):
    import db

    with db.get_conn() as conn:
        conn.executemany(
            "INSERT INTO dex_feed (at, trader, anonymous, buyback, side, ticker, token_amount, elix_amount, price) "
            "VALUES (?, ?, ?, 0, ?, ?, ?, ?, 0)",
            rows,
        )


@pytest.fixture
def traders_client(client):
    import app

    app._obsidian_traders_cache.reset()
    yield client
    app._obsidian_traders_cache.reset()


def _seed_leaderboard(n=7):
    rows = []
    for i in range(n):
        rows.append((f"2026-01-01T00:0{i}:00Z", f"p{i}", 0, "buy", "AAA", 10, 10))
        rows.append((f"2026-01-02T00:0{i}:00Z", f"p{i}", 0, "sell", "AAA", 10, 10 + i))
    # Anonymous round trip with a huge profit: must never appear.
    rows.append(("2026-01-01T01:00:00Z", "secret", 1, "buy", "AAA", 1, 1))
    rows.append(("2026-01-02T01:00:00Z", "secret", 1, "sell", "AAA", 1, 1000))
    rows.append(("2026-01-02T02:00:00Z", "anonymous", 0, "sell", "AAA", 1, 1000))
    _seed(rows)


def test_leaderboard_excludes_anonymous_and_ranks_both_ways_for_pro(traders_client):
    _login_as_plain_pro(traders_client)
    _seed_leaderboard()
    body = traders_client.get("/api/obsidian/traders").get_json()
    names = [r["trader"] for r in body["gainers"]["rows"]]
    assert names == [f"p{i}" for i in range(6, -1, -1)]
    assert [r["trader"] for r in body["losers"]["rows"]] == names[::-1]
    assert body["gainers"]["locked"] is False and body["gainers"]["total"] == 7
    assert "secret" not in str(body) and "anonymous" not in names


def test_leaderboard_teaser_for_non_pro(traders_client):
    import app

    _login_as_plain(traders_client)
    _seed_leaderboard()
    body = traders_client.get("/api/obsidian/traders").get_json()
    for key in ("gainers", "losers"):
        assert len(body[key]["rows"]) == app.FREE_ANALYTICS_PREVIEW_ROWS
        assert body[key]["total"] == 7 and body[key]["locked"] is True
    assert body["losers"]["rows"][0]["trader"] == "p0"


def _seed_player():
    import db

    with db.get_conn() as conn:
        conn.execute(
            "INSERT INTO player_snapshots (username, fetched_at, elix_balance, portfolio_elix) "
            "VALUES ('p3', '2026-01-02T00:00:00Z', 1.0, 2.0)"
        )


def test_player_full_includes_realized_pnl_for_pro(traders_client):
    _seed_leaderboard()
    _seed_player()
    _login_as_plain_pro(traders_client)
    body = traders_client.get("/api/player/p3/full").get_json()
    assert body["realized_pnl"]["realized_pnl_elix"] == pytest.approx(3.0)
    assert body["realized_pnl"]["basis_coverage_pct"] == 100


def test_free_player_view_hides_realized_pnl(traders_client):
    _seed_leaderboard()
    _seed_player()
    _login_as_plain(traders_client)
    body = traders_client.get("/api/player/p3/full").get_json()
    assert body["locked"] is True and body["realized_pnl"] is None
