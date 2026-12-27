"""Records who has to be told about something. Sending by email and push happens later, in notifications.py."""

from datetime import timedelta

from psycopg import Connection

from app.config import settings
from app.db import notify

OFFICE = ["admin", "manager", "operator"]
RANK = {"info": 0, "warning": 1, "critical": 2}
# People can limit these by severity. The others are about their own work and always come through.
LIMITED = {"alarm_opened", "alarm_reminder", "early_warning"}
# Several alarms at once go out as one email.
GATHER = {"email": timedelta(seconds=15), "push": timedelta(seconds=2)}


def tell(conn: Connection, tenant_id, kind: str, severity: str, subject: tuple[str, str], *, office: bool = False,
         people=(), alarm_id=None, work_order_id=None) -> None:
    """office: everyone who runs operations. people: named users as well, such as the technician."""
    readers = conn.execute(
        """SELECT r.user_id, coalesce(p.email, true) AS email, coalesce(p.push, true) AS push,
             coalesce(p.min_severity, 'warning') AS min_severity,
             EXISTS (SELECT 1 FROM push_subscriptions s WHERE s.user_id = r.user_id AND s.tenant_id = r.tenant_id) AS phone
           FROM user_tenant_roles r JOIN users u ON u.id = r.user_id AND u.active
           LEFT JOIN notification_preferences p ON p.user_id = r.user_id AND p.tenant_id = r.tenant_id
           WHERE r.tenant_id = %s AND ((%s AND r.role = ANY(%s)) OR r.user_id = ANY(%s::uuid[]))""",
        [tenant_id, office, OFFICE, [p for p in people if p]]).fetchall()
    for reader in readers:
        row = conn.execute(
            """INSERT INTO notifications (tenant_id, user_id, kind, severity, subject_en, subject_ar, alarm_id, work_order_id)
               VALUES (%s,%s,%s,%s,%s,%s,%s,%s) RETURNING id, created_at""",
            [tenant_id, reader["user_id"], kind, severity, *subject, alarm_id, work_order_id]).fetchone()
        if kind in LIMITED and RANK[severity] < RANK[reader["min_severity"]]:
            continue
        channels = {"email": reader["email"] and settings().smtp_host, "push": reader["push"] and reader["phone"]}
        for channel in (c for c, wanted in channels.items() if wanted):
            conn.execute("INSERT INTO notification_deliveries (notification_id, channel, next_at) VALUES (%s,%s,%s)",
                         [row["id"], channel, row["created_at"] + GATHER[channel]])
    if readers:
        notify(conn, tenant_id, "notification")
