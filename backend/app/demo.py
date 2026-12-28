"""The demo without a message broker, a worker or ChirpStack, for a host that only runs code while someone is asking.

While a dashboard is open, the API itself plays the simulated devices: their messages take the normal path through `ingest`,
only not over MQTT. When nobody looks, nothing runs. The hours nobody looked are filled in afterwards, so charts have no holes.
Real devices cannot connect to it. See docs/vercel.md.
"""

import logging
import threading
import time
from datetime import UTC, datetime

from fastapi import APIRouter, HTTPException, Request

from app import early
from app.collectors import desired
from app.commands import close_overdue, dispatch_next
from app.config import settings
from app.db import notify
from app.engine import check_offline, follow_up
from app.ingest import ingest
from app.maintenance import make_planned_jobs
from app.notifications import deliver_next
from app.programmes import run_programmes
from app.watch import tidy
from app.work import check_deadlines
from simulator.encode import as_bytes, message, mqtt_messages, profile_of
from simulator.fleet import EDGE, FARM_GATEWAY, FLEET, GATEWAY, OTHER_FLEET, SPARE
from simulator.physics import DAY, LEAKING_METER, WORN_PUMP, obey, play

log = logging.getLogger("demo")
router = APIRouter(prefix="/demo", tags=["demo"])
EVERY_S = 20
CYCLE = 720
# The same silent bin as in simulator/run.py, so that a "not reporting" alarm can be seen.
SILENT, SILENT_AT = "a84041000181c005", range(420, 620)
# What is filled in: the whole fleet over a day, and weeks of the two devices that early warnings have something to say about.
RECENT_S, RECENT_STEP = DAY, 900
# Not 30 days or more: a wired device that reports something that old is taken to have a wrong clock, and its reading counts as new.
WEEKS_S, WEEKS_STEP = 29 * DAY, 1800
KEEP_S = 36 * DAY
# The newest quarter of an hour is not filled in: readings that recent would raise alarms, out of order.
NOT_YET_S = 1000
LIVE_LOCK, FILL_LOCK = 7301, 7302
KNOWN = {d["external_id"]: d for d in [*FLEET, *SPARE, *OTHER_FLEET]}
TOLD = {WORN_PUMP, LEAKING_METER}


class DemoNetwork:
    """In the place of ChirpStack. Everything succeeds; `_answer` then plays the device that obeys."""

    def __getattr__(self, name):
        return lambda *args, **kwargs: None


def _begin(conn, lock: int) -> bool:
    """One at a time across all copies of the API. A copy that is put to sleep halfway must not hold the others up."""
    conn.execute("SET LOCAL idle_in_transaction_session_timeout = '15s'")
    conn.execute("SET LOCAL statement_timeout = '20s'")
    return conn.execute("SELECT pg_try_advisory_xact_lock(%s) AS ok", [lock]).fetchone()["ok"]


def _registered(conn) -> dict:
    """What the messages need to know about the devices that are registered now."""
    rows = conn.execute("""SELECT d.id, d.external_id, d.tenant_id, l.username FROM devices d
                           LEFT JOIN mqtt_logins l ON l.device_id = d.id AND l.revoked_at IS NULL
                           WHERE d.external_id = ANY(%s) AND d.retired_at IS NULL""", [list(KNOWN)]).fetchall()
    access = conn.execute("""SELECT a.id, a.gateway_device_id FROM collector_access a JOIN devices d ON d.id = a.gateway_device_id
                             WHERE d.external_id = %s AND a.revoked_at IS NULL""", [EDGE]).fetchone()
    begun = conn.execute("SELECT extract(epoch FROM min(created_at))::float AS at FROM devices WHERE external_id = %s", [WORN_PUMP]).fetchone()["at"]
    obeyed: dict[str, dict] = {}
    for r in conn.execute("""SELECT DISTINCT ON (d.external_id, c.metric, c.channel) d.external_id, c.metric, c.channel, c.value
                             FROM device_commands c JOIN devices d ON d.id = c.device_id WHERE c.status = 'acknowledged'
                             ORDER BY d.external_id, c.metric, c.channel, c.created_at DESC"""):
        obeyed.setdefault(r["external_id"], {})[r["metric"], r["channel"]] = r["value"]
    return {"devices": {r["external_id"]: r for r in rows}, "access": access, "begun": begun, "obeyed": obeyed}


def _play(conn, now: dict, ext: str, when: float, live: bool) -> None:
    d = KNOWN[ext]
    values = play(d, when, when % CYCLE if live else None, now["begun"])
    at = datetime.fromtimestamp(when, UTC)
    protocol = profile_of(d["model_key"])["protocol"]
    if protocol == "lorawan":
        values = obey(values, now["obeyed"].get(ext, {}))
    behind = now["devices"].get(d.get("via"), {})
    if username := now["devices"][ext]["username"] or behind.get("username"):
        messages = [m for m in mqtt_messages(d, values, at, username) if not m[0].endswith("bridge/state")]
    elif protocol != "lorawan" and not now["access"]:
        return  # someone took the collector's access away, so its meters are not read
    else:
        messages = [message(d, values, at, FARM_GATEWAY if d in OTHER_FLEET else GATEWAY, str(now["access"] and now["access"]["id"]))]
    for topic, body in messages:
        if ext == EDGE and live:
            body |= _collector_report(conn, now, at)
        ingest(conn, topic, as_bytes(body))


def _collector_report(conn, now: dict, at: datetime) -> dict:
    """What the collector at the site would say about itself."""
    read = conn.execute("""SELECT d.external_id FROM wired_devices w JOIN devices d ON d.id = w.device_id
                           WHERE d.gateway_device_id = %s AND d.retired_at IS NULL AND d.external_id = ANY(%s)""",
                        [now["access"]["gateway_device_id"], list(KNOWN)]).fetchall()
    return {"version": "demo", "revision": desired(conn, now["access"]["gateway_device_id"])["revision"],
            "devices": [{"id": r["external_id"], "ok_at": at.isoformat(), "response_ms": 24, "ok": 1, "failed": 0} for r in read]}


def _answer(conn, at: datetime) -> None:
    """The radio side: sensors have joined the network, and carry out what they were sent."""
    conn.execute("""INSERT INTO lorawan_links (device_id, joined_at, status_at, margin_db, battery_pct)
                    SELECT d.id, %s, %s, 12, 96 FROM devices d JOIN device_profiles p ON p.model_key = d.model_key AND p.version = d.profile_version
                    WHERE p.protocol = 'lorawan' AND d.external_id = ANY(%s) AND d.retired_at IS NULL
                    ON CONFLICT (device_id) DO NOTHING""", [at, at, [e for e in KNOWN if e not in (GATEWAY, FARM_GATEWAY)]])
    for r in conn.execute("""UPDATE device_commands SET status = 'acknowledged', sent_at = queued_at, finished_at = %s
                             WHERE status IN ('pending','sent') AND queued_at IS NOT NULL RETURNING tenant_id""", [at]).fetchall():
        notify(conn, r["tenant_id"], "telemetry")


def live(pool) -> bool:
    """One round of readings and everything the worker would do with them. False when it is not time yet, or another copy does it."""
    with pool.connection(timeout=5) as conn:
        if not _begin(conn, LIVE_LOCK):
            return False
        at = conn.execute("SELECT now() AS at").fetchone()["at"]
        beat = conn.execute("SELECT beat_at FROM worker_heartbeat WHERE name = 'ingest'").fetchone()
        if beat and (at - beat["beat_at"]).total_seconds() < EVERY_S - 2:
            return False
        while dispatch_next(conn):
            pass
        _answer(conn, at)
        now, when = _registered(conn), at.timestamp()
        for ext in now["devices"]:
            if not (ext == SILENT and int(when % CYCLE) in SILENT_AT):
                _play(conn, now, ext, when, live=True)
        conn.execute("""INSERT INTO worker_heartbeat VALUES ('ingest', now(), true) ON CONFLICT (name)
                        DO UPDATE SET beat_at = excluded.beat_at, broker_connected = true""")
        for step in (check_offline, follow_up, check_deadlines, run_programmes, make_planned_jobs):
            step(conn, at)
        close_overdue(conn)
    for _ in range(50):
        with pool.connection(timeout=5) as conn:
            if not deliver_next(conn):
                break
    return True


def missing(conn, now: float) -> list[tuple[float, bool]]:
    """Times without readings, newest first, and whether the whole fleet is meant. The pump monitor tells: it never stops."""
    last = now - NOT_YET_S
    out = []
    for span, step, whole in ((RECENT_S, RECENT_STEP, True), (WEEKS_S, WEEKS_STEP, False)):
        end = last // step if whole else (last - RECENT_S) // step
        times = [n * step for n in range(int((now - span) // step) + 1, int(end) + 1)]
        if not times:
            continue
        # The tank is in every round of the whole fleet; of the weeks before, only the pump is known.
        have = {r["n"] for r in conn.execute(
            """SELECT DISTINCT floor(extract(epoch FROM r.observed_at) / %s)::bigint AS n FROM telemetry_readings r JOIN devices d ON d.id = r.device_id
               WHERE d.external_id = %s AND r.observed_at >= to_timestamp(%s)""", [step, "a84041000181c001" if whole else WORN_PUMP, times[0]])}
        out += [(t, whole) for t in reversed(times) if t // step not in have]
    return out


def fill(pool, seconds: float, tried: set | None = None) -> int:
    """Fills in history for so many seconds. Returns how many times are still missing. Can be cut off at any moment.

    `tried` remembers what was played before. A visitor may have removed the device that shows what is missing, and
    playing the same hours forever would use up the free computing time.
    """
    tried = set() if tried is None else tried
    until = time.monotonic() + seconds
    with pool.connection(timeout=5) as conn:
        gaps = [g for g in missing(conn, time.time()) if g not in tried]
    for n, (when, whole) in enumerate(gaps):
        if time.monotonic() > until:
            return len(gaps) - n
        with pool.connection(timeout=5) as conn:
            if not _begin(conn, FILL_LOCK):
                return len(gaps) - n
            now = _registered(conn)
            for ext in now["devices"]:
                if whole or ext in TOLD:
                    _play(conn, now, ext, when, live=False)
        tried.add((when, whole))
    return 0


class Player:
    """Runs beside the API while a dashboard is open."""

    def __init__(self, pool):
        self.pool = pool
        self.busy, self.waiting = threading.Lock(), threading.Lock()
        self.tidied = self.looked = 0.0
        self.tried: set = set()

    def _free(self, wait: float) -> bool:
        """Only one request may wait, because each one that waits takes a thread from the visitors."""
        if self.busy.acquire(blocking=False):
            return True
        if not wait or not self.waiting.acquire(blocking=False):
            return False
        try:
            return self.busy.acquire(timeout=wait)
        finally:
            self.waiting.release()

    def turn(self, wait: float = 0) -> dict:
        if not self._free(wait):
            return {"played": False}
        try:
            played = live(self.pool)
            left = fill(self.pool, 8, self.tried) if played else None
            # The early warnings learn once a day, so they wait until there is something to learn from.
            if left == 0 and time.monotonic() - self.looked > 60:
                self.looked = time.monotonic()
                early.watch(self.pool, datetime.now(UTC))
            if time.monotonic() - self.tidied > 600:
                self.tidied = time.monotonic()
                with self.pool.connection(timeout=5) as conn:
                    tidy(conn)
                    conn.execute("DELETE FROM quarantined_messages WHERE received_at < now() - interval '1 day'")
                    conn.execute("DELETE FROM telemetry_readings WHERE observed_at < now() - make_interval(secs => %s)", [KEEP_S])
            return {"played": played, "still_to_fill": left}
        except Exception:
            log.exception("the demo could not play")
            return {"played": False}
        finally:
            self.busy.release()


@router.get("/warm")
def warm(request: Request):
    """Plays one round without anyone signed in, so that the demo can be made ready before it is shown. Says nothing about the data."""
    if not settings().demo_live:
        raise HTTPException(404)
    # The host freezes this copy when no request is open. A round that was cut off that way needs time to finish first.
    return request.app.state.player.turn(wait=40)


# A visitor who changes a password, or locks people out, would end the demo for everyone else.
KEPT = ("/api/v1/auth/password", "/api/v1/auth/two-step", "/api/v1/auth/forgot", "/api/v1/auth/link", "/api/v1/auth/sessions", "/api/v1/people")


def kept(request: Request) -> bool:
    return request.method not in ("GET", "HEAD", "OPTIONS") and request.url.path.startswith(KEPT)
