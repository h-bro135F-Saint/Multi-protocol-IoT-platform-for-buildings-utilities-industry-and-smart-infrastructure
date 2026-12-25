"""Rules engine: decides when an alarm opens and clears, and raises one work order per incident."""

from datetime import UTC, datetime, timedelta

from psycopg import Connection

from app.db import notify

PRIORITY = {"critical": "high", "warning": "medium", "info": "low"}


def breaches(rule: dict, value: float) -> bool:
    return value < rule["threshold"] if rule["comparator"] == "lt" else value > rule["threshold"]


def recovered(rule: dict, value: float) -> bool:
    return value > rule["clear_threshold"] if rule["comparator"] == "lt" else value < rule["clear_threshold"]


def evaluate_readings(conn: Connection, device: dict, readings: list, observed_at: datetime,
                      homes: dict) -> None:
    """homes: the asset of a reading that does not belong to the device's own asset."""
    good = {(m.name, m.channel): m.value for m in readings if m.quality == "good"}
    rules = conn.execute(
        """SELECT * FROM rules WHERE tenant_id = %s AND enabled AND kind = 'threshold'
           AND metric = ANY(%s) AND (device_id = %s OR asset_id = ANY(%s))""",
        [device["tenant_id"], [name for name, _ in good], device["id"], [device["asset_id"], *homes.values()]]).fetchall()
    for rule in rules:
        for (name, channel), value in good.items():
            home = homes.get((name, channel), device["asset_id"])
            if name == rule["metric"] and (not rule["asset_id"] or rule["asset_id"] == home):
                _evaluate(conn, rule, {**device, "asset_id": home}, channel, value, observed_at)


def _evaluate(conn, rule, device, channel, value, observed_at) -> None:
    key = [rule["id"], device["id"], channel]
    state = conn.execute("SELECT * FROM rule_states WHERE rule_id=%s AND device_id=%s AND channel=%s FOR UPDATE",
                         key).fetchone()
    if state and observed_at <= state["last_observed_at"]:
        return  # late arrival: newer data has already been judged
    pending = state["pending_since"] if state else None
    # "Continuously below" cannot be claimed across a silence, so the wait starts again after a gap.
    if state and observed_at - state["last_observed_at"] > timedelta(seconds=3 * device["expected_interval_s"]):
        pending = None

    alarm = conn.execute(
        "SELECT id FROM alarms WHERE rule_id=%s AND device_id=%s AND channel=%s AND status <> 'cleared'",
        key).fetchone()
    if alarm:
        pending = None
        if recovered(rule, value):
            clear_alarm(conn, device["tenant_id"], alarm["id"], observed_at, value)
    elif breaches(rule, value):
        pending = pending or observed_at
        if observed_at - pending >= timedelta(seconds=rule["duration_s"]):
            open_alarm(conn, rule, device, channel, value, observed_at)
            pending = None
    else:
        pending = None

    conn.execute(
        """INSERT INTO rule_states (rule_id, device_id, channel, pending_since, last_observed_at)
           VALUES (%s,%s,%s,%s,%s) ON CONFLICT (rule_id, device_id, channel)
           DO UPDATE SET pending_since = excluded.pending_since, last_observed_at = excluded.last_observed_at""",
        [*key, pending, observed_at])


def check_offline(conn: Connection, now: datetime) -> None:
    """Silence is its own alarm, judged against each device's own reporting interval."""
    rows = conn.execute(
        """SELECT d.*, r.id AS rule_id, r.name_en AS rule_en, r.name_ar AS rule_ar, r.severity,
                  r.create_work_order, a.id AS alarm_id,
                  d.last_seen_at < %(now)s - make_interval(
                    secs => GREATEST(r.duration_s, 3 * d.expected_interval_s)) AS silent
           FROM devices d
           JOIN rules r ON r.tenant_id = d.tenant_id AND r.kind = 'offline' AND r.enabled
             AND (r.device_id IS NULL OR r.device_id = d.id) AND (r.asset_id IS NULL OR r.asset_id = d.asset_id)
           LEFT JOIN alarms a ON a.rule_id = r.id AND a.device_id = d.id AND a.status <> 'cleared'
           WHERE d.last_seen_at IS NOT NULL""", {"now": now}).fetchall()
    for row in rows:
        if row["silent"] and not row["alarm_id"]:
            rule = {"id": row["rule_id"], "name_en": row["rule_en"], "name_ar": row["rule_ar"],
                    "severity": row["severity"], "create_work_order": row["create_work_order"]}
            open_alarm(conn, rule, row, "", None, now)
        elif row["alarm_id"] and not row["silent"]:
            clear_alarm(conn, row["tenant_id"], row["alarm_id"], now, None)


def open_alarm(conn, rule, device, channel, value, at) -> None:
    tenant = device["tenant_id"]
    alarm = conn.execute(
        """INSERT INTO alarms (tenant_id, rule_id, device_id, asset_id, channel, severity, trigger_value, opened_at)
           VALUES (%s,%s,%s,%s,%s,%s,%s,%s)
           ON CONFLICT (rule_id, device_id, channel) WHERE status <> 'cleared' DO NOTHING RETURNING id""",
        [tenant, rule["id"], device["id"], device["asset_id"], channel, rule["severity"], value, at]).fetchone()
    if not alarm:
        return
    conn.execute("INSERT INTO alarm_events (tenant_id, alarm_id, event, value, at) VALUES (%s,%s,'opened',%s,%s)",
                 [tenant, alarm["id"], value, at])
    if rule["create_work_order"]:
        conn.execute("UPDATE alarms SET work_order_id = %s WHERE id = %s",
                     [_work_order_for(conn, rule, device, channel, at), alarm["id"]])
    notify(conn, tenant, "alarm")


def reset_rule(conn, tenant, rule_id, device_id=None) -> None:
    """Ends what a rule was tracking after the rule or the device's place changed.

    Without this an alarm could stay open for ever, because nothing would judge it again. If the problem is still
    there the rule raises it afresh, joined to the same unfinished work order.
    """
    now = datetime.now(UTC)
    for alarm in conn.execute(
            """SELECT id FROM alarms WHERE rule_id = %(r)s AND status <> 'cleared'
               AND (%(d)s::uuid IS NULL OR device_id = %(d)s)""", {"r": rule_id, "d": device_id}).fetchall():
        clear_alarm(conn, tenant, alarm["id"], now, None)
    conn.execute("DELETE FROM rule_states WHERE rule_id = %(r)s AND (%(d)s::uuid IS NULL OR device_id = %(d)s)",
                 {"r": rule_id, "d": device_id})


def _work_order_for(conn, rule, device, channel, at):
    """Reuses the unfinished job if the same problem came back before it was closed."""
    existing = conn.execute(
        "SELECT id FROM work_orders WHERE rule_id=%s AND device_id=%s AND channel=%s AND status <> 'closed'",
        [rule["id"], device["id"], channel]).fetchone()
    if existing:
        return existing["id"]
    number = conn.execute("UPDATE tenants SET last_work_order = last_work_order + 1 WHERE id = %s "
                          "RETURNING last_work_order", [device["tenant_id"]]).fetchone()["last_work_order"]
    return conn.execute(
        """INSERT INTO work_orders (tenant_id, number, title_en, title_ar, asset_id, device_id, rule_id, channel,
             priority, created_at) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) RETURNING id""",
        [device["tenant_id"], number, f"{rule['name_en']}: {device['name_en']}",
         f"{rule['name_ar']}: {device['name_ar']}", device["asset_id"], device["id"], rule["id"], channel,
         PRIORITY[rule["severity"]], at]).fetchone()["id"]


def clear_alarm(conn, tenant, alarm_id, at, value) -> None:
    """Recovery clears the alarm only. The work order stays open until a person closes it."""
    conn.execute("UPDATE alarms SET status='cleared', cleared_at=%s WHERE id=%s", [at, alarm_id])
    conn.execute("INSERT INTO alarm_events (tenant_id, alarm_id, event, value, at) VALUES (%s,%s,'cleared',%s,%s)",
                 [tenant, alarm_id, value, at])
    notify(conn, tenant, "alarm")
