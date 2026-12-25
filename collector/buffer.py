"""Readings waiting to be delivered, and the last settings received. Kept on disk, so a power cut loses nothing."""

import json
import sqlite3
import threading

MAX_MESSAGES = 1_000_000


class Buffer:
    def __init__(self, path: str, limit: int = MAX_MESSAGES):
        self.limit = limit
        self.lock = threading.Lock()
        self.db = sqlite3.connect(path, check_same_thread=False, isolation_level=None)
        self.db.execute("PRAGMA journal_mode = WAL")
        self.db.execute("PRAGMA synchronous = FULL")
        self.db.execute("CREATE TABLE IF NOT EXISTS outbox (id INTEGER PRIMARY KEY AUTOINCREMENT, device TEXT NOT NULL, "
                        "payload TEXT NOT NULL, observed_at TEXT NOT NULL)")
        self.db.execute("CREATE TABLE IF NOT EXISTS facts (key TEXT PRIMARY KEY, value TEXT NOT NULL)")
        self.waiting = self.db.execute("SELECT count(*) FROM outbox").fetchone()[0]

    def put(self, device: str, payload: str, observed_at: str) -> None:
        with self.lock:
            self.db.execute("BEGIN")
            if self.waiting >= self.limit:
                # A full disk would stop everything, so the oldest reading makes room and the loss is counted.
                self.db.execute("DELETE FROM outbox WHERE id = (SELECT min(id) FROM outbox)")
                self.db.execute("INSERT INTO facts VALUES ('dropped', '1') ON CONFLICT (key) "
                                "DO UPDATE SET value = CAST(value AS INTEGER) + 1")
                self.waiting -= 1
            self.db.execute("INSERT INTO outbox (device, payload, observed_at) VALUES (?,?,?)",
                            [device, payload, observed_at])
            self.db.execute("COMMIT")
            self.waiting += 1

    def after(self, last_id: int, count: int) -> list[tuple[int, str, str]]:
        with self.lock:
            return self.db.execute("SELECT id, device, payload FROM outbox WHERE id > ? ORDER BY id LIMIT ?",
                                   [last_id, count]).fetchall()

    def delivered(self, row_id: int) -> None:
        with self.lock:
            self.waiting -= self.db.execute("DELETE FROM outbox WHERE id = ?", [row_id]).rowcount

    def oldest(self) -> str | None:
        with self.lock:
            row = self.db.execute("SELECT observed_at FROM outbox ORDER BY id LIMIT 1").fetchone()
        return row and row[0]

    def dropped(self) -> int:
        return int(self.read("dropped") or 0)

    def read(self, key: str):
        with self.lock:
            row = self.db.execute("SELECT value FROM facts WHERE key = ?", [key]).fetchone()
        return row and json.loads(row[0])

    def write(self, key: str, value) -> None:
        with self.lock:
            self.db.execute("INSERT INTO facts VALUES (?,?) ON CONFLICT (key) DO UPDATE SET value = excluded.value",
                            [key, json.dumps(value)])

    def close(self) -> None:
        with self.lock:
            self.db.close()
