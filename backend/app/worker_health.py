"""Exit code 0 when the worker is alive and connected to the broker. Used by the container health check."""

import sys

import psycopg

from app.config import settings

with psycopg.connect(settings().database_url, connect_timeout=3) as conn:
    row = conn.execute("""SELECT broker_connected AND beat_at > now() - interval '30 seconds'
                          FROM worker_heartbeat WHERE name = 'ingest'""").fetchone()
sys.exit(0 if row and row[0] else 1)
