"""Authed market polls, made as the owner's game account (via
playfab_auth.authed_json, which retries a 401 once). Everything stored here
is global market data *as seen by the owner's account*.

Authed call budget (gross, per day) -- keep the total around <=1,000:

  sweep_pawn_rate         300 s            288
  sweep_commission_pool   300 s            288
  poll_pawn_sales         3600 s, <=5 pages  24-120 (pages past the head only while new)
  backfill_pawn_sales_chunk 600 s x 2 pages  <=288, one-off until history ends
  sweep_hall_of_tape_ids  3600 s            24
  sweep_token_directory_extra 3600 s x 1 sort ("new")  24
  sweep_player_lookups    450 s x 1 name   192 (paused until the ledger backfill is done)
  sweep_media_feed_ids    3600 s x 1 page  24 (+ ~11 one-off backfill pages per process)

Public (unauthed, not in the budget above): sweep_token_search_universe, daily,
~470 requests (measured 2026-12-09), capped at TOKEN_SEARCH_MAX_REQUESTS.

  sweep_companies         86400 s           2 (+1 per extra 100 companies)
  sweep_stock_flow        3600 s x (1 + one per /prices symbol)  528 at 21 symbols
  sweep_dividends_cards_fortune 86400 s x 3 endpoints  3

Every job runs inside _guarded(): a failure (401 after the retry, 429, 5xx,
timeout, parse error) is logged by class/status only and the job then skips
runs with exponentially growing gaps (capped at an hour, Retry-After
honoured). _guarded never raises into APScheduler. Never log a session
ticket, a CustomId or a PlayFab id: the log line carries no exception text.
"""

import logging
import math
import string
import time
from datetime import datetime, timezone
from typing import Callable
from urllib.parse import quote

import requests

import config
import db
import playfab_auth
import token_owner

API_BASE = config.UPSTREAM_BASE_URL
HEADERS = {"User-Agent": "Gemstone_Restore/3 CFNetwork/3860.100.1 Darwin/25.0.0"}

PAWN_RATE_SECONDS = 300
COMMISSION_POOL_SECONDS = 300
JITTER_SECONDS = 45
BACKOFF_MAX_SECONDS = 3600
LEDGER_PAGE_LIMIT = 50
LEDGER_BACKFILL_SECONDS = 600
LEDGER_BACKFILL_PAGES_PER_RUN = 2
LEDGER_PAGE_SLEEP_SECONDS = 2
PAWN_SALES_POLL_SECONDS = 3600
PAWN_SALES_POLL_MAX_PAGES = 5
HALL_OF_TAPE_SECONDS = 3600
TOKEN_DIRECTORY_SECONDS = 3600
PLAYER_LOOKUP_SECONDS = 450          # 8/h, 192/day
MEDIA_FEED_SECONDS = 3600
MEDIA_FEED_LIMIT = 20
MEDIA_BACKFILL_PAGES_PER_RUN = 2
MEDIA_BACKFILL_MAX_PAGE = 50
TOKEN_SEARCH_SECONDS = 86400
TOKEN_SEARCH_SLEEP_SECONDS = 0.5
TOKEN_SEARCH_CAP = 100               # upstream caps search results at 100 rows
TOKEN_SEARCH_ALPHABET = string.ascii_uppercase + string.digits
TOKEN_SEARCH_MAX_REQUESTS = 1500     # runaway guard (~3x a normal run), e.g. if upstream stops honouring q
COMPANIES_SECONDS = 86400
COMPANIES_PAGE_LIMIT = 100
COMPANIES_MAX_PAGES = 20             # runaway guard if upstream stops honouring offset
STOCK_FLOW_SECONDS = 3600
# 1h windows tile hour by hour (any span can be summed later); 1d is kept as before.
STOCK_FLOW_PERIODS = ("1h", "1d")
# One-time seed (owner, 2026-12-10): upstream keeps ~7d of category flow and takes no date
# params, so 4h + 7d, taken with the hourly pair, are the only record of the week before
# collection. Runs while no 7d row exists; upstream echoes period=7d as "168h".
STOCK_FLOW_SEED_PERIODS = ("4h", "7d")
STOCK_FLOW_SEED_ECHO = "168h"
STOCK_FLOW_SLEEP_SECONDS = 2
DAILY_PUBLIC_SECONDS = 86400

_session = requests.Session()

logger = logging.getLogger("market_poller")

# job name -> (consecutive failures, skip-until time.monotonic())
_backoff: dict[str, tuple[int, float]] = {}


def _get(path: str, **params) -> dict:
    """Every authed fetch in this module goes through here (tests patch it)."""
    return playfab_auth.authed_json(
        _session.get, f"{API_BASE}{path}", headers=HEADERS, params=params or None, timeout=15,
    )


def _guarded(name: str, interval: int, fn: Callable[[], None]) -> None:
    now = time.monotonic()
    failures, until = _backoff.get(name, (0, 0.0))
    if now < until:
        logger.debug("%s skipped (backing off)", name)
        return
    try:
        fn()
    except Exception as exc:  # noqa: BLE001 -- must never reach APScheduler
        failures += 1
        delay = min(interval * 2 ** (failures - 1), BACKOFF_MAX_SECONDS)
        resp = getattr(exc, "response", None)
        status = getattr(resp, "status_code", None)
        if status == 429:
            try:
                ra = float(resp.headers.get("Retry-After"))
                if math.isfinite(ra):   # "inf"/huge values must not silence the job for good
                    delay = min(max(delay, ra), BACKOFF_MAX_SECONDS)
            except (TypeError, ValueError, AttributeError):
                pass
        _backoff[name] = (failures, now + delay)
        logger.warning("%s failed (%s); backing off %ds", name, status or type(exc).__name__, delay)
        return
    _backoff.pop(name, None)


def _pawn_rate_once() -> None:
    fetched_at = datetime.now(timezone.utc).isoformat()
    db.store_pawn_rate_snapshot(fetched_at, _get("/gems/pawn-rate"))


def sweep_pawn_rate() -> None:
    """GET /gems/pawn-rate: the rate the game actually pays on a wholesale
    sale (vs economy.pawnPool.currentRate, which is not it)."""
    _guarded("pawn_rate", PAWN_RATE_SECONDS, _pawn_rate_once)


def _commission_pool_once() -> None:
    fetched_at = datetime.now(timezone.utc).isoformat()
    db.store_commission_pool_snapshot(fetched_at, _get("/commissions/pool-info"))


def sweep_commission_pool() -> None:
    """GET /commissions/pool-info: commission pool balance, rate and counts."""
    _guarded("commission_pool", COMMISSION_POOL_SECONDS, _commission_pool_once)


def _ledger_page(before: str | None) -> dict:
    return _get("/ledger", limit=LEDGER_PAGE_LIMIT, category="gems", **({"before": before} if before else {}))


def _backfill_once() -> None:
    state = db.ledger_backfill_state()
    if state["done"]:
        return                                   # finished: no call at all
    cursor = state["cursor"]
    for i in range(LEDGER_BACKFILL_PAGES_PER_RUN):
        if i:
            time.sleep(LEDGER_PAGE_SLEEP_SECONDS)
        page = _ledger_page(cursor)              # raises -> state untouched -> resumes here
        rows = page.get("transactions") or []
        db.store_pawn_sales(rows)
        # An empty page, even with hasMore, ends history: `before` is a timestamp cursor.
        # A cursor that doesn't move would refetch the same page forever (>50 rows sharing one createdAt).
        nxt = page.get("cursor")
        done = not page.get("hasMore") or not rows or not nxt or nxt == cursor
        cursor = nxt or cursor
        db.save_ledger_backfill_state(cursor, done, 1)   # only after the page is stored
        if done:
            logger.info("pawn sales backfill finished")
            return


def backfill_pawn_sales_chunk() -> None:
    """One-off, resumable walk back through the owner's gem ledger (<=2 pages a run)."""
    _guarded("ledger_backfill", LEDGER_BACKFILL_SECONDS, _backfill_once)


# Newest ledger createdAt (any row type) the last poll saw. Listings and processing fees
# share the gems ledger: without this, a stretch with no wholesale sale would page to the
# cap every hour. ponytail: in-memory, so a restart costs one extra paged run.
_poll_head: str | None = None


def _poll_pawn_sales_once() -> None:
    global _poll_head
    latest = max(filter(None, (db.latest_pawn_sale_at(), _poll_head)), default=None)   # before this run's stores
    cursor = None
    for i in range(PAWN_SALES_POLL_MAX_PAGES):
        if i:
            time.sleep(LEDGER_PAGE_SLEEP_SECONDS)
        page = _ledger_page(cursor)
        rows = page.get("transactions") or []
        db.store_pawn_sales(rows)
        stamps = [r.get("createdAt") for r in rows if isinstance(r.get("createdAt"), str)]
        if i == 0 and stamps:
            _poll_head = max(stamps)
        cursor = page.get("cursor")
        oldest = min(stamps, default=None)
        newer = oldest is not None and (latest is None or oldest > latest)
        if not (page.get("hasMore") and cursor and newer):
            return
    # ponytail: >250 ledger rows between polls (about 6 h of heavy processing) leaves a gap; recover with a reviewed code change that resets ledger_backfill_state
    logger.warning("pawn sales poll hit the page cap; older sales may be missing")


def poll_pawn_sales() -> None:
    """Hourly: the ledger head. Pages back only while the page is newer than the
    newest stored sale. Never touches ledger_backfill_state."""
    _guarded("pawn_sales", PAWN_SALES_POLL_SECONDS, _poll_pawn_sales_once)


def _hall_of_tape_ids_once() -> None:
    feed = _get("/hall-of-tape/feed", limit=30)
    rows = [*(feed.get("recentGains") or []), *(feed.get("recentLosses") or []), feed.get("bestTrade24h")]
    db.record_player_ids(
        "hall_of_tape",
        ((r.get("playFabId"), r.get("displayName"), r.get("reputation")) for r in rows if isinstance(r, dict)),
        datetime.now(timezone.utc).isoformat(),
    )


def _token_directory_extra_once() -> None:
    fetched_at = datetime.now(timezone.utc).isoformat()    # shared: (ticker, fetched_at) dedups overlaps
    for i, sort in enumerate(token_owner.DIRECTORY_EXTRA_SORTS):
        if i:
            time.sleep(LEDGER_PAGE_SLEEP_SECONDS)
        for row in _get("/obsidian/tokens/tokens", sort=sort, limit=100).get("tokens") or []:
            if row.get("ticker"):
                db.store_token_universe_snapshot(row["ticker"], row, fetched_at)


def sweep_token_directory_extra() -> None:
    """The trending directory sweep sees ~30 of ~350 tokens; the extra sorts
    (token_owner.DIRECTORY_EXTRA_SORTS) widen token_universe health coverage."""
    _guarded("token_directory", TOKEN_DIRECTORY_SECONDS, _token_directory_extra_once)


def _token_search_universe_once() -> None:
    fetched_at = datetime.now(timezone.utc).isoformat()    # shared: (ticker, fetched_at) dedups overlaps
    queue, n, seen = list(TOKEN_SEARCH_ALPHABET), 0, set()
    while queue:
        if n >= TOKEN_SEARCH_MAX_REQUESTS:
            logger.warning("token search universe hit %d requests; run cut short", n)
            return
        if n:
            time.sleep(TOKEN_SEARCH_SLEEP_SECONDS)
        n += 1
        q = queue.pop(0)
        rows = token_owner._get_public("/obsidian/tokens/tokens", sort="marketCap", limit=TOKEN_SEARCH_CAP,
                                       q=q).get("tokens") or []
        for row in rows:                      # stored as we go: snapshots are additive, a failed run keeps its part
            t = row.get("ticker")
            if t and t not in seen:           # same fetched_at would ignore it anyway; skips ~20k no-op writes
                seen.add(t)
                db.store_token_universe_snapshot(t, row, fetched_at)
        if len(rows) >= TOKEN_SEARCH_CAP:     # capped: refine with one more character
            queue.extend(q + c for c in TOKEN_SEARCH_ALPHABET)


def sweep_token_search_universe() -> None:
    """Daily, public: the directory lists ~33 tokens, but /obsidian/tokens/tokens?q= (case-insensitive
    substring on ticker or name, <=100 rows) enumerates them all: every A-Z0-9 character, and any
    query that comes back capped is refined with one more character. Rows go to token_universe,
    which db.known_tickers() reads, so sweep_token_details picks the tickers up."""
    _guarded("token_search_universe", TOKEN_SEARCH_SECONDS, _token_search_universe_once)


def sweep_hall_of_tape_ids() -> None:
    """GET /hall-of-tape/feed, kept only for its (PlayFab id, name) pairs: the feed
    itself is not stored and no id is logged."""
    _guarded("hall_of_tape_ids", HALL_OF_TAPE_SECONDS, _hall_of_tape_ids_once)


LOOKUP_400_LIMIT = 3          # consecutive 400s before the name is left unmarked and the job backs off
_lookup_400s = 0


def _player_lookup_once() -> None:
    if not db.ledger_backfill_state()["done"]:
        return                                   # lookups wait for the one-off ledger backfill
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    names = db.next_lookup_names(1, now)
    if not names:
        return
    name = names[0]
    global _lookup_400s
    try:
        payload = _get("/messages/search", q=name)
    except requests.HTTPError as exc:
        if getattr(exc.response, "status_code", None) == 400:    # too-short / refused name: move on
            _lookup_400s += 1
            if _lookup_400s >= LOOKUP_400_LIMIT:   # every query refused = upstream changed, not bad names
                # defer this name a day so the next run tries a different one (a single bad name can't
                # pin the job), then back off; a run of refusals across different names is upstream
                db.store_player_lookup(name, None, now, defer=True)
                logger.warning("player lookup refused %d times in a row; backing off", _lookup_400s)
                raise
            db.store_player_lookup(name, None, now)
            return
        raise
    _lookup_400s = 0
    players = payload.get("players") if isinstance(payload, dict) else None
    if not isinstance(players, list):
        raise ValueError("bad lookup payload")   # nothing stored: a bad payload is never `not_found`
    db.store_player_lookup(name, players, now)


def sweep_player_lookups() -> None:
    """One lounge player search per run (the owner's account; 8/h) to learn the PlayFab id
    behind an explorer name. Paused until the ledger backfill is done. Neither the searched
    name nor any returned id is logged."""
    _guarded("player_lookups", PLAYER_LOOKUP_SECONDS, _player_lookup_once)


# Next /media/feed page the one-off history walk will fetch (None = finished). ponytail:
# in-memory, so a restart re-walks the feed (~11 pages); add a state row if the feed grows
# past MEDIA_BACKFILL_MAX_PAGE.
_media_backfill_page: int | None = 2


def _media_page(n: int) -> dict:
    # Upstream pages by offset; a `page` param is silently ignored (verified 2026-12-09:
    # page=1 and page=2 both return offset 0), which made the history walk re-read page 1.
    return _get("/media/feed", limit=MEDIA_FEED_LIMIT, offset=(n - 1) * MEDIA_FEED_LIMIT)


def _record_articles(articles) -> None:
    """Keep each article's (authorId, authorName) at its post time (naive = UTC), so
    first_seen records the name the author had then."""
    rows = []
    for a in articles or []:
        try:
            posted = datetime.fromisoformat(a["publishedAt"].replace("Z", "+00:00"))
        except (AttributeError, KeyError, TypeError, ValueError):
            continue
        if posted.tzinfo is None:
            posted = posted.replace(tzinfo=timezone.utc)
        rows.append(((a.get("authorId"), a.get("authorName")), posted.astimezone(timezone.utc).isoformat()))
    with db.get_conn() as conn:                # one transaction per page
        for pair, seen_at in rows:
            db.record_player_ids("media_feed", [pair], seen_at, conn=conn)


def _media_feed_once() -> None:
    global _media_backfill_page
    _record_articles(_media_page(1).get("articles"))
    for _ in range(MEDIA_BACKFILL_PAGES_PER_RUN):
        n = _media_backfill_page
        if n is None:
            return
        time.sleep(LEDGER_PAGE_SLEEP_SECONDS)
        page = _media_page(n)                      # raises -> n unchanged -> resumes here
        articles = page.get("articles") or []
        _record_articles(articles)
        more = (page.get("pagination") or {}).get("hasMore")
        _media_backfill_page = n + 1 if more and articles and n < MEDIA_BACKFILL_MAX_PAGE else None


def sweep_media_feed_ids() -> None:
    """Hourly /media/feed head, kept only for its (authorId, authorName) pairs, plus a
    one-off walk back through older pages (<=2 a run) for historical names."""
    _guarded("media_feed_ids", MEDIA_FEED_SECONDS, _media_feed_once)


def _companies_once() -> None:
    fetched_at = datetime.now(timezone.utc).isoformat()
    companies: list = []
    for page in range(COMPANIES_MAX_PAGES):
        if page:
            time.sleep(LEDGER_PAGE_SLEEP_SECONDS)
        body = token_owner._get_public("/companies/list", sort="value", limit=COMPANIES_PAGE_LIMIT,
                                       offset=page * COMPANIES_PAGE_LIMIT)
        rows = body.get("companies") or []
        companies += rows
        total = body.get("total")
        if not rows or not isinstance(total, int) or len(companies) >= total:
            break
    else:
        logger.warning("companies sweep hit %d pages; run cut short", COMPANIES_MAX_PAGES)
    time.sleep(LEDGER_PAGE_SLEEP_SECONDS)
    ipos = token_owner._get_public("/companies/ipos").get("ipos") or []
    db.store_company_snapshots(fetched_at, companies, ipos)   # only once both calls succeeded


def sweep_companies() -> None:
    """Daily, public: every player company from /companies/list (paged by offset until
    `total` is covered) plus the raw /companies/ipos rows."""
    _guarded("companies", COMPANIES_SECONDS, _companies_once)


def _stock_flow_once() -> None:
    stocks = token_owner._get_public("/prices").get("stocks") or {}
    symbols = [e["symbol"] for e in stocks.values() if isinstance(e, dict) and e.get("symbol")]
    fetched_at = datetime.now(timezone.utc).isoformat()
    periods = STOCK_FLOW_PERIODS
    if not db.stock_flow_period_seen(STOCK_FLOW_SEED_ECHO):
        periods += STOCK_FLOW_SEED_PERIODS
    for symbol in symbols:
        for requested in periods:
            time.sleep(STOCK_FLOW_SLEEP_SECONDS)
            try:
                body = token_owner._get_public(f"/terminal/flow/{quote(symbol, safe='')}", period=requested)
                period = body.get("period") if isinstance(body.get("period"), str) else requested
                db.store_stock_flow(symbol, period, fetched_at, body)
            except Exception as exc:  # noqa: BLE001 -- one symbol/period never stops the rest
                status = getattr(getattr(exc, "response", None), "status_code", None)
                logger.warning("stock flow %s failed for %s (%s)", requested, symbol, status or type(exc).__name__)


def sweep_stock_flow() -> None:
    """Hourly, public: /terminal/flow/{symbol}?period=1h and =1d (rolling-window buy/sell/net
    per trader category, plus totals and sentiment) for every symbol /prices lists; once,
    also 4h + 7d (STOCK_FLOW_SEED_PERIODS)."""
    _guarded("stock_flow", STOCK_FLOW_SECONDS, _stock_flow_once)


def _dividends_once() -> None:
    db.store_dividends(datetime.now(timezone.utc).isoformat(), token_owner._get_public("/terminal/dividends"))


def _card_floors_once() -> None:
    db.store_card_floors(datetime.now(timezone.utc).isoformat(), token_owner._get_public("/cards/market-stats"))


def _richest_fortune_once() -> None:
    body = token_owner._get_public("/front/snapshot")
    db.store_richest_fortune(datetime.now(timezone.utc).isoformat(), body.get("fortune"))


def sweep_dividends_cards_fortune() -> None:
    """Daily, public: /terminal/dividends (pools, recent distributions, totals),
    /cards/market-stats (utility and per-card floors) and /front/snapshot's richest-player
    fortune series. Each part is guarded on its own, so one failing never skips the others."""
    _guarded("dividends", DAILY_PUBLIC_SECONDS, _dividends_once)
    time.sleep(LEDGER_PAGE_SLEEP_SECONDS)
    _guarded("card_floors", DAILY_PUBLIC_SECONDS, _card_floors_once)
    time.sleep(LEDGER_PAGE_SLEEP_SECONDS)
    _guarded("richest_fortune", DAILY_PUBLIC_SECONDS, _richest_fortune_once)
