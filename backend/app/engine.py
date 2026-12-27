"""Rules engine: decides when an alarm opens and clears, and raises one work order per incident."""

from datetime import UTC, datetime, timedelta

from psycopg import Connection

from app.db import notify
from app.notices import tell
from app.work import create_job

PRIORITY = {"critical": "high", "warning": "medium", "info": "low"}


def breaches(rule: dict, value: float) -> bool:
    return value < rule["threshold"] if rule["comparator"] == "lt" else value > rule["threshold"]


def recovered(rule: dict, value: float) -> bool:
    return value > rule["clear_threshold"] if rule["comparator"] == "lt" else value < rule["clear_threshold"]


def in_schedule(conn: Connection, rule: dict, site_id, at: datetime) -> bool:
    """A window that ends before it starts runs past midnight and belongs to the day it started."""
    if not rule["active_days"] and rule["active_from"] is None:
        return True
    local = conn.execute("SELECT %s::timestamptz AT TIME ZONE timezone AS t FROM sites WHERE id = %s",
                         [at, site_id]).fetchone()["t"]
    days, start, end, clock = rule["active_days"] or range(1, 8), rule["active_from"], rule["active_to"], local.time()
    today, yesterday = local.isoweekday() in days, (local - timedelta(days=1)).isoweekday() in days
    if start is None or start == end:
        return today
    if start < end:
        return today and start <= clock < end
    return (today and clock >= start) or (yesterday and clock < end)


def silenced(conn: Connection, device: dict, at: datetime) -> bool:
    """During planned maintenance of the device, of its asset, or of anything its asset is inside."""
    return conn.execute(
        """WITH RECURSIVE above AS (SELECT id, parent_id FROM assets WHERE id = %(asset)s
             UNION ALL SELECT a.id, a.parent_id FROM assets a JOIN above ON a.id = above.parent_id)
           SELECT EXISTS (SELECT 1 FROM silences WHERE tenant_id = %(tenant)s AND until > %(at)s
             AND (device_id = %(device)s OR asset_id IN (SELECT id FROM above))) AS yes""",
        {"asset": device["asset_id"], "tenant": device["tenant_id"], "device": device["id"], "at": at}).fetchone()["yes"]


def others(conn: Connection, rule: dict, at: datetime) -> str:
    """The rule's further conditions together: "met", "recovered" once one of them has ended, or "unclear".

    A reading that is missing, bad or older than three reporting intervals says nothing, so it opens no alarm and ends none.
    """
    result = "met"
    for condition in conn.execute("SELECT * FROM rule_conditions WHERE rule_id = %s ORDER BY position", [rule["id"]]).fetchall():
        values = [r["value"] for r in conn.execute(
            """SELECT l.value FROM latest_device_state l JOIN devices d ON d.id = l.device_id
               WHERE l.device_id = %s AND l.metric = %s AND l.quality = 'good' AND l.value IS NOT NULL
                 AND l.observed_at > %s - make_interval(secs => 3 * d.expected_interval_s)""",
            [condition["device_id"], condition["metric"], at]).fetchall()]
        if values and all(recovered(condition, v) for v in values):
            return "recovered"
        if not any(breaches(condition, v) for v in values):
            result = "unclear"
    return result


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
        if recovered(rule, value) or others(conn, rule, observed_at) == "recovered":
            clear_alarm(conn, device["tenant_id"], alarm["id"], observed_at, value)
    elif (breaches(rule, value) and in_schedule(conn, rule, device["site_id"], observed_at)
          and others(conn, rule, observed_at) == "met"):
        pending = pending or observed_at
        # During maintenance the wait goes on, so a problem that is still there afterwards is raised at once.
        if observed_at - pending >= timedelta(seconds=rule["duration_s"]) and not silenced(conn, device, observed_at):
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
    """Silence is its own alarm, judged against each device's own reporting interval.

    When a gateway goes silent, the devices behind it do too. That is one incident, so only the gateway raises an alarm,
    provided a rule covers it at all hours. A device still silent after its gateway is back raises its own.
    """
    rules = {r["id"]: r for r in conn.execute("SELECT * FROM rules WHERE kind = 'offline' AND enabled").fetchall()}
    rows = conn.execute(
        """SELECT d.*, r.id AS rule_id, a.id AS alarm_id,
                  d.last_seen_at < %(now)s - make_interval(
                    secs => GREATEST(r.duration_s, 3 * d.expected_interval_s)) AS silent,
                  EXISTS (SELECT 1 FROM devices g JOIN rules gr ON gr.tenant_id = g.tenant_id AND gr.kind = 'offline'
                      AND gr.enabled AND gr.active_days IS NULL AND gr.active_from IS NULL
                      AND (gr.device_id IS NULL OR gr.device_id = g.id) AND (gr.asset_id IS NULL OR gr.asset_id = g.asset_id)
                    WHERE g.id = d.gateway_device_id AND (
                      g.last_seen_at < %(now)s - make_interval(secs => 3 * g.expected_interval_s)
                      -- Not heard since the device was: wait a moment to see which of the two it is.
                      OR (g.last_seen_at <= d.last_seen_at + make_interval(secs => d.expected_interval_s)
                          AND g.expected_interval_s <= GREATEST(d.expected_interval_s, 300)))) AS cut_off
           FROM devices d
           JOIN rules r ON r.tenant_id = d.tenant_id AND r.kind = 'offline' AND r.enabled
             AND (r.device_id IS NULL OR r.device_id = d.id) AND (r.asset_id IS NULL OR r.asset_id = d.asset_id)
           LEFT JOIN alarms a ON a.rule_id = r.id AND a.device_id = d.id AND a.status <> 'cleared'
           WHERE d.last_seen_at IS NOT NULL AND d.retired_at IS NULL""", {"now": now}).fetchall()
    for row in rows:
        rule = rules.get(row["rule_id"])
        if row["alarm_id"] and not row["silent"]:
            clear_alarm(conn, row["tenant_id"], row["alarm_id"], now, None)
        elif (rule and row["silent"] and not row["alarm_id"] and not row["cut_off"]
              and in_schedule(conn, rule, row["site_id"], now) and not silenced(conn, row, now)):
            open_alarm(conn, rule, row, "", None, now)


def follow_up(conn: Connection, now: datetime) -> None:
    """Escalates alarms nobody has acknowledged, and brings back those whose snooze has ended."""
    named = """FROM alarms a JOIN rules r ON r.id = a.rule_id JOIN devices d ON d.id = a.device_id
               LEFT JOIN work_orders w ON w.id = a.work_order_id WHERE """
    fields = """SELECT a.*, r.name_en || ': ' || d.name_en AS title_en, r.name_ar || ': ' || d.name_ar AS title_ar, w.assignee_id """
    for alarm in conn.execute(fields + named + "a.status <> 'cleared' AND a.snoozed_until <= %s FOR UPDATE OF a", [now]).fetchall():
        conn.execute("UPDATE alarms SET snoozed_until = NULL WHERE id = %s", [alarm["id"]])
        if alarm["status"] == "active":
            tell(conn, alarm["tenant_id"], "alarm_reminder", alarm["severity"], (alarm["title_en"], alarm["title_ar"]), office=True,
                 alarm_id=alarm["id"], work_order_id=alarm["work_order_id"])
    for alarm in conn.execute(fields + named + """a.status = 'active' AND a.escalate_at <= %s AND a.escalated_at IS NULL
                                                  AND a.snoozed_until IS NULL FOR UPDATE OF a""", [now]).fetchall():
        conn.execute("UPDATE alarms SET escalated_at = %s WHERE id = %s", [now, alarm["id"]])
        conn.execute("INSERT INTO alarm_events (tenant_id, alarm_id, event, at) VALUES (%s,%s,'escalated',%s)",
                     [alarm["tenant_id"], alarm["id"], now])
        tell(conn, alarm["tenant_id"], "alarm_escalated", alarm["severity"], (alarm["title_en"], alarm["title_ar"]), office=True,
             people=[alarm["assignee_id"]], alarm_id=alarm["id"], work_order_id=alarm["work_order_id"])
        notify(conn, alarm["tenant_id"], "alarm")


def open_alarm(conn, rule, device, channel, value, at) -> None:
    tenant = device["tenant_id"]
    alarm = conn.execute(
        """INSERT INTO alarms (tenant_id, rule_id, device_id, asset_id, channel, severity, trigger_value, opened_at,
             escalate_at)
           VALUES (%s,%s,%s,%s,%s,%s,%s,%s, GREATEST(now(), %s) + make_interval(secs => %s))
           ON CONFLICT (rule_id, device_id, channel) WHERE status <> 'cleared' DO NOTHING RETURNING id""",
        [tenant, rule["id"], device["id"], device["asset_id"], channel, rule["severity"], value, at, at,
         rule["escalate_after_s"]]).fetchone()
    if not alarm:
        return
    conn.execute("INSERT INTO alarm_events (tenant_id, alarm_id, event, value, at) VALUES (%s,%s,'opened',%s,%s)",
                 [tenant, alarm["id"], value, at])
    job = _work_order_for(conn, rule, device, channel, at) if rule["create_work_order"] else {"id": None, "assignee_id": None}
    conn.execute("UPDATE alarms SET work_order_id = %s WHERE id = %s", [job["id"], alarm["id"]])
    tell(conn, tenant, "alarm_opened", rule["severity"], _title(rule, device), office=True, people=[job["assignee_id"]],
         alarm_id=alarm["id"], work_order_id=job["id"])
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


def _title(rule, device) -> tuple[str, str]:
    return f"{rule['name_en']}: {device['name_en']}", f"{rule['name_ar']}: {device['name_ar']}"


def _work_order_for(conn, rule, device, channel, at) -> dict:
    """Reuses the unfinished job if the same problem came back before it was closed.

    The technician of a reused job hears about the new alarm. The technician of a new job hears about the job instead.
    """
    existing = conn.execute(
        "SELECT id, assignee_id FROM work_orders WHERE rule_id=%s AND device_id=%s AND channel=%s AND status <> 'closed'",
        [rule["id"], device["id"], channel]).fetchone()
    return existing or {"assignee_id": None, "id": create_job(
        conn, device["tenant_id"], title=_title(rule, device), priority=PRIORITY[rule["severity"]], at=at,
        asset_id=device["asset_id"], device_id=device["id"], rule_id=rule["id"], channel=channel,
        assignee_id=rule["assignee_id"], checklist=rule["checklist"], photo_required=rule["photo_required"])}


def clear_alarm(conn, tenant, alarm_id, at, value) -> None:
    """Recovery clears the alarm only. The work order stays open until a person closes it."""
    conn.execute("UPDATE alarms SET status='cleared', cleared_at=%s WHERE id=%s", [at, alarm_id])
    conn.execute("INSERT INTO alarm_events (tenant_id, alarm_id, event, value, at) VALUES (%s,%s,'cleared',%s,%s)",
                 [tenant, alarm_id, value, at])
    notify(conn, tenant, "alarm")
