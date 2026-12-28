import json
from collections.abc import Iterator

from fastapi import Request
from psycopg import Connection
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
from psycopg_pool import ConnectionPool

# A connection that died without a word is noticed within seconds, not after a quarter of an hour.
ALIVE = {"keepalives_idle": 20, "keepalives_interval": 5, "keepalives_count": 3, "tcp_user_timeout": 15000}


def make_pool(url: str, size: int = 10) -> ConnectionPool:
    return ConnectionPool(url, min_size=1, max_size=size, open=False, check=ConnectionPool.check_connection,
                          kwargs={"row_factory": dict_row, "options": "-c timezone=UTC", **ALIVE})


def get_db(request: Request) -> Iterator[Connection]:
    """One transaction per request: committed on success, rolled back on any error."""
    with request.app.state.pool.connection() as conn:
        yield conn


def notify(conn: Connection, tenant_id, kind: str) -> None:
    """Tells open dashboards of this tenant that something changed. Sent when the transaction commits."""
    conn.execute("SELECT pg_notify('tenant_events', %s)",
                 [json.dumps({"tenant_id": str(tenant_id), "kind": kind})])


def audit(conn: Connection, tenant_id, actor_id, action: str, subject="", detail: dict | None = None) -> None:
    conn.execute("INSERT INTO audit_events (tenant_id, actor_id, action, subject, detail) VALUES (%s,%s,%s,%s,%s)",
                 [tenant_id, actor_id, action, str(subject), Jsonb(detail or {})])
