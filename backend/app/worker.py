"""Ingestion worker: reads the broker, stores readings, watches for silent devices.

A message is acknowledged to the broker only after its database transaction commits. If the worker or the
database stops, the broker keeps the message and delivers it again; duplicates are recognised by event id.
"""

import logging
import queue
import signal
import threading
import time
from datetime import UTC, datetime

import paho.mqtt.client as mqtt
import psycopg
from psycopg_pool import PoolTimeout

from app import early
from app.accounts import send_account_mail
from app.collectors import Dispatcher
from app.commands import close_overdue, dispatch_next
from app.config import settings
from app.db import make_pool
from app.engine import check_offline, follow_up
from app.external import Sharer, write_logins
from app.ingest import ingest, quarantine
from app.maintenance import make_planned_jobs
from app.notifications import deliver_next
from app.programmes import run_programmes
from app.report_mail import queue_reports, send_next
from app.watch import tidy, watch
from app.work import check_deadlines
from connectors.parse import SUBSCRIPTIONS

log = logging.getLogger("worker")
CHECK_EVERY_S = 5
QUARANTINE_DAYS = 7
# After a start or reconnect, wait for the backlog before calling any device silent.
SETTLE_S = 20


class Worker:
    def __init__(self):
        self.pool = make_pool(settings().database_url, 7)
        self.inbox: queue.Queue = queue.Queue()
        self.session = 0
        self.connected_at: float | None = None
        self.running = True
        # A fixed client id with clean_session off makes the broker queue messages while we are away.
        self.client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id="iot-ingest-worker",
                                  clean_session=False, manual_ack=True)
        self.client.username_pw_set(settings().mqtt_username, settings().mqtt_password)
        self.client.on_connect = self._on_connect
        self.client.on_disconnect = self._on_disconnect
        self.client.on_message = lambda c, u, m: self.inbox.put((self.session, m))

    def _on_connect(self, client, userdata, flags, reason, properties):
        if reason.is_failure:
            log.error("broker refused the connection: %s", reason)
            return
        client.subscribe([(t, 1) for t in SUBSCRIPTIONS])
        self.connected_at = time.monotonic()
        log.info("connected to broker")

    def _on_disconnect(self, client, userdata, flags, reason, properties):
        # Unacknowledged messages come again in the next session, so queued copies are dropped.
        self.session += 1
        self.connected_at = None
        log.warning("disconnected from broker: %s", reason)

    def handle(self, message: mqtt.MQTTMessage) -> None:
        delay = 1
        while self.running:
            try:
                with self.pool.connection() as conn:
                    outcome = ingest(conn, message.topic, message.payload, retained=message.retain)
                if outcome == "quarantined":
                    log.debug("quarantined message on %s", message.topic)
                elif outcome == "rejected":
                    log.warning("%s message on %s", outcome, message.topic)
                break
            except (psycopg.OperationalError, PoolTimeout) as exc:
                log.warning("database unavailable, retrying in %ss: %s", delay, type(exc).__name__)
                time.sleep(delay)
                delay = min(delay * 2, 15)
            except Exception as exc:  # one bad message must not stop the others
                log.exception("could not process message on %s", message.topic)
                try:
                    with self.pool.connection() as conn:
                        quarantine(conn, message.topic, message.payload, f"internal error: {type(exc).__name__}")
                    break
                except psycopg.OperationalError:
                    continue
        else:
            return
        self.client.ack(message.mid, message.qos)

    def housekeeping(self) -> None:
        connected = self.connected_at is not None
        settled = connected and time.monotonic() - self.connected_at > SETTLE_S and self.inbox.empty()
        try:
            with self.pool.connection(timeout=5) as conn:
                now = datetime.now(UTC)
                conn.execute(
                    """INSERT INTO worker_heartbeat VALUES ('ingest', %s, %s) ON CONFLICT (name)
                       DO UPDATE SET beat_at = excluded.beat_at, broker_connected = excluded.broker_connected""",
                    [now, connected])
                conn.execute("DELETE FROM quarantined_messages WHERE received_at < now() - make_interval(days => %s)",
                             [QUARANTINE_DAYS])
                # With no broker every device looks silent; that is our fault, not theirs.
                if settled:
                    check_offline(conn, now)
                follow_up(conn, now)
                check_deadlines(conn, now)
        except (psycopg.OperationalError, PoolTimeout) as exc:
            log.warning("housekeeping skipped, database unavailable: %s", type(exc).__name__)

    def watch_itself(self) -> None:
        """Runs beside the rest, because telling the operator may wait for a slow mail server."""
        next_tidy = 0.0
        while self.running:
            try:
                with self.pool.connection(timeout=5) as conn:
                    watch(conn, self.connected_at is not None, self.inbox.qsize())
                if time.monotonic() >= next_tidy:
                    with self.pool.connection(timeout=5) as conn:
                        tidy(conn)
                    next_tidy = time.monotonic() + 600
            except (psycopg.OperationalError, PoolTimeout) as exc:
                log.warning("cannot watch, database unavailable: %s", type(exc).__name__)
            except Exception:
                log.exception("could not watch the platform")
            for _ in range(60):
                if self.running:
                    time.sleep(1)

    def send_commands(self) -> None:
        """Runs beside ingestion, so a slow network server never holds up readings."""
        while self.running:
            try:
                with self.pool.connection(timeout=5) as conn:
                    close_overdue(conn)
                more = True
                while more and self.running:
                    with self.pool.connection(timeout=5) as conn:
                        more = dispatch_next(conn)
            except (psycopg.OperationalError, PoolTimeout) as exc:
                log.warning("commands wait, database unavailable: %s", type(exc).__name__)
            except Exception:
                log.exception("could not send commands")
            time.sleep(1)

    def send_notifications(self) -> None:
        """Runs beside the rest, so a slow mail server holds up neither readings nor commands."""
        while self.running:
            more = False
            try:
                for step in (send_account_mail, deliver_next, send_next):
                    with self.pool.connection(timeout=5) as conn:
                        more = step(conn) or more
            except (psycopg.OperationalError, PoolTimeout) as exc:
                log.warning("notifications wait, database unavailable: %s", type(exc).__name__)
            except Exception:
                log.exception("could not send notifications")
            if not more:
                time.sleep(1)

    def plan_ahead(self) -> None:
        """Timed programmes, planned maintenance and scheduled reports. A fault in one leaves the others running."""
        while self.running:
            for step in (run_programmes, make_planned_jobs, queue_reports):
                try:
                    with self.pool.connection(timeout=5) as conn:
                        step(conn, datetime.now(UTC))
                except (psycopg.OperationalError, PoolTimeout) as exc:
                    log.warning("planned work waits, database unavailable: %s", type(exc).__name__)
                except Exception:
                    log.exception("%s failed", step.__name__)
            time.sleep(5)

    def look_for_early_signs(self) -> None:
        """Each hour, whether a reading is not as usual. On its own, because it reads weeks of history."""
        while self.running:
            try:
                early.watch(self.pool, datetime.now(UTC))
            except (psycopg.OperationalError, PoolTimeout) as exc:
                log.warning("early warnings wait, database unavailable: %s", type(exc).__name__)
            except Exception:
                log.exception("could not look for early signs")
            time.sleep(30)

    def direct_collectors(self) -> None:
        """Settings and requests for site collectors, logins for the broker, and readings for converters."""
        def publish(topic: str, body: bytes, keep: bool) -> None:
            self.client.publish(topic, body, qos=1, retain=keep)
        dispatcher, sharer = Dispatcher(publish), Sharer(publish)
        while self.running:
            if self.connected_at is not None:
                try:
                    with self.pool.connection(timeout=5) as conn:
                        dispatcher.run(conn)
                    with self.pool.connection(timeout=5) as conn:
                        write_logins(conn)
                        sharer.run(conn)
                except (psycopg.OperationalError, PoolTimeout) as exc:
                    log.warning("collectors wait, database unavailable: %s", type(exc).__name__)
                except Exception:
                    log.exception("could not direct the collectors and converters")
            time.sleep(1)

    def run(self) -> None:
        self.pool.open()
        helpers = [threading.Thread(target=f, daemon=True) for f in (self.send_commands, self.send_notifications, self.plan_ahead, self.watch_itself,
                                                                     self.direct_collectors, self.look_for_early_signs)]
        for helper in helpers:
            helper.start()
        self.client.connect_async(settings().mqtt_host, settings().mqtt_port, keepalive=60)
        self.client.loop_start()
        next_check = 0.0
        while self.running:
            if time.monotonic() >= next_check:
                self.housekeeping()
                next_check = time.monotonic() + CHECK_EVERY_S
            try:
                session, message = self.inbox.get(timeout=1)
            except queue.Empty:
                continue
            if session == self.session:
                self.handle(message)
        self.client.disconnect()
        self.client.loop_stop()
        for helper in helpers:
            helper.join(timeout=8)
        self.pool.close()

    def stop(self, *_):
        self.running = False


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    worker = Worker()
    signal.signal(signal.SIGTERM, worker.stop)
    signal.signal(signal.SIGINT, worker.stop)
    worker.run()
