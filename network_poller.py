"""names.elix collection jobs (network boards). Every job starts with
network_client.reset_cycle(); a None from the client ends the job's cycle."""

import logging
import re
import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import quote

import config
import db
import network_client as nc

logger = logging.getLogger("network_poller")

SEED_FILE = Path(__file__).parent / "data" / "names_seed.txt"
_NAME_RE = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")  # no edge '-', no '--'

_queue: dict[str, None] = {}  # ordered set
_qlock = threading.Lock()
_fails: dict[str, int] = {}  # name -> failed lookups (4xx/junk, client not stopped)
_invalid: set[str] = set()  # upstream said valid:false; don't re-queue from player names
MAX_TRIES = 3
MAX_MARKET_PAGES = 200


def valid_name(n: str) -> bool:
    return bool(n) and len(n) <= 32 and _NAME_RE.fullmatch(n) is not None


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def _enqueue(names) -> int:
    n = 0
    with _qlock:
        for name in names:
            name = name.strip().lower() if isinstance(name, str) else ""
            if valid_name(name) and name not in _queue:
                _queue[name] = None
                n += 1
    return n


def queue_names(names) -> int:
    """Second-feed entry (overview names.recent, market listings): queue for a registry
    refresh; never stored as events (no actor, and INSERT OR IGNORE would lock a NULL one)."""
    return _enqueue(n[:-5] if isinstance(n, str) and n.lower().endswith(".elix") else n for n in names)


def _int(v, default=0) -> int:
    try:
        return int(v)
    except (TypeError, ValueError):
        return default


def poll_names_feed() -> float:
    nc.reset_cycle()
    data = nc.get_json("/names/api/recent")
    events = data.get("events") if isinstance(data, dict) else None
    if not isinstance(events, list):
        return config.NAMES_POLL_SECONDS
    events = [e for e in events if isinstance(e, dict)]
    if not events:
        return config.NAMES_POLL_SECONDS
    newest = db.newest_names_event_at()
    ats = []
    for e in events:
        try:
            ats.append(db.norm_at(e["at"]))
        except (KeyError, TypeError, ValueError, AttributeError):
            pass
    db.store_names_events(events, _now())
    _enqueue(e.get("name") for e in events)
    # FM2: batch doesn't reach back to our newest stored event -> events were missed.
    if newest and ats and min(ats) > newest:
        logger.warning("names feed gap: oldest fetched %s is newer than stored %s", min(ats), newest)
        return 60
    return config.NAMES_POLL_SECONDS


_feed_due = 0.0  # monotonic time the feed is next due; the 60 s interval job only checks it


def run_names_feed() -> None:
    global _feed_due
    now = time.monotonic()
    if now < _feed_due - 2:  # jitter tolerance: a due tick must never be skipped
        return
    _feed_due = now + config.NAMES_POLL_SECONDS  # a raising poll still waits a normal interval
    _feed_due = now + poll_names_feed()


def _requeue(name: str) -> None:
    with _qlock:
        _queue[name] = None


def refresh_names_queue(limit: int = 200) -> int:
    nc.reset_cycle()
    done = 0
    while done < limit:
        with _qlock:
            if not _queue:
                break
            name = next(iter(_queue))
            del _queue[name]
        data = nc.get_json("/names/api/name/" + quote(name))
        if data is not None and isinstance(data, dict):
            try:
                if not isinstance(data.get("history"), list):
                    data = {**data, "history": []}
                db.upsert_names_registry(data, _now())
                if data.get("valid") is False:
                    _invalid.add(name)
                _fails.pop(name, None)
                done += 1
                continue
            except Exception:  # noqa: BLE001  one bad payload must not lose the queue
                logger.exception("names registry upsert failed for %s", name)
        if nc.is_stopped():  # 429/stop: keep it, resume next run
            _requeue(name)
            break
        _fails[name] = _fails.get(name, 0) + 1  # 4xx / junk: bounded retries, then drop
        if _fails[name] < MAX_TRIES:
            _requeue(name)
        else:
            _fails.pop(name)
            logger.warning("names lookup dropped after %d failures: %s", MAX_TRIES, name)
    return done


def seed_names_registry() -> None:
    nc.reset_cycle()
    if db.network_job_at("names_seed"):
        return
    seed = SEED_FILE.read_text().split() if SEED_FILE.exists() else []
    have = db.names_registry_names()
    _enqueue(n for n in [*seed, *db.known_players()] if n.strip().lower() not in have)
    while _queue:
        refresh_names_queue(200)
        if nc.is_stopped():
            return  # stopped mid-way: flag stays unset, next run resumes
    db.record_network_job("names_seed", _now())


def queue_new_player_names() -> int:
    have = db.names_registry_names()
    n = _enqueue(p for p in db.known_players() if p.strip().lower() not in have and p.strip().lower() not in _invalid)
    return n + _enqueue(db.names_stale())  # names whose owner changed primary name


def daily_names_pass() -> None:
    _enqueue(db.names_to_recheck())


def names_head_start_pass() -> None:
    _enqueue(db.names_registry_names("held"))


def run_names_head_start() -> None:
    """Hourly job: once, at/after headStartEndsAt + 60 s, re-check every held name."""
    if db.network_job_at("names_head_start"):
        return
    nc.reset_cycle()
    state = nc.get_json("/names/api/state")
    try:
        ends = datetime.fromisoformat(state["headStartEndsAt"].replace("Z", "+00:00"))
    except (TypeError, KeyError, AttributeError, ValueError):
        return
    if datetime.now(timezone.utc) >= ends + timedelta(seconds=60):
        names_head_start_pass()
        db.record_network_job("names_head_start", _now())


def poll_names_market() -> None:
    nc.reset_cycle()
    state = nc.get_json("/names/api/state")
    if not isinstance(state, dict):
        return
    db.set_network_closed("names", bool(state.get("paused")), _now())
    if state.get("paused"):  # FM8: paused -> store nothing
        return
    stats = nc.get_json("/names/api/stats")
    mstats = nc.get_json("/names/api/market/stats")
    if not isinstance(stats, dict) or not isinstance(mstats, dict):
        return
    at = _now()
    listings = []
    for page in range(1, MAX_MARKET_PAGES + 1):
        d = nc.get_json(f"/names/api/market?sort=new&page={page}")
        if not isinstance(d, dict):
            return  # incomplete listings: write nothing this cycle
        rows = d.get("listings")
        rows = [r for r in rows if isinstance(r, dict)] if isinstance(rows, list) else []
        listings += rows
        if not rows or page * (_int(d.get("perPage")) or len(rows)) >= _int(d.get("total")):
            break
    db.store_names_market(at, stats, mstats, state)
    db.store_names_listings(at, listings)
    queue_names(l.get("name") for l in listings)


def _relay_open() -> bool:
    """FM8: True only when the relay state says on/open/unpaused; records closed-since either way."""
    state = nc.get_json("/relay/api/state")
    if not isinstance(state, dict):
        return False
    closed = state.get("flag") != "on" or not state.get("open") or bool(state.get("paused"))
    if closed and db.network_closed_since("relay") is None:
        logger.warning("relay closed upstream (%s); collecting nothing", state)
    db.set_network_closed("relay", closed, _now())
    return not closed


def _relay_map(full: bool) -> dict | None:
    """Fetch + store the map; the payload, or None when nothing was stored (FM9: missing relays/hubs)."""
    payload = nc.get_json("/relay/api/map")
    if not isinstance(payload, dict) or not isinstance(payload.get("relays"), list) \
            or not isinstance(payload.get("hubs"), list) or not payload["relays"]:
        logger.warning("relay map payload missing/empty relays or hubs; skipped")
        return None
    db.store_relay_map(db.norm_at(_now()), payload, full)
    return payload


def poll_relay_map() -> None:
    nc.reset_cycle()
    if _relay_open():
        _relay_map(False)


def sweep_relays() -> None:
    nc.reset_cycle()
    if not _relay_open():
        return
    payload = _relay_map(True)
    if payload is None:
        return
    for p in payload["relays"]:
        rid = _int(p.get("id"), None) if isinstance(p, dict) else None
        if rid is None:
            continue
        d = nc.get_json(f"/relay/api/relay/{rid}")
        if isinstance(d, dict):
            try:
                db.store_relay_detail(d)
            except Exception:  # noqa: BLE001 - one bad plot must not abort the sweep
                logger.exception("relay %s detail store failed", rid)
        elif nc.is_stopped():
            return  # incomplete: leave the sweep unrecorded so boot retries
    db.record_relay_sweep(_now())


def sweep_relays_if_overdue() -> None:
    last = db.last_relay_sweep_at()
    try:
        due = last is None or datetime.now(timezone.utc) - datetime.fromisoformat(last.replace("Z", "+00:00")) > timedelta(hours=24)
    except ValueError:
        due = True
    if due:
        sweep_relays()
