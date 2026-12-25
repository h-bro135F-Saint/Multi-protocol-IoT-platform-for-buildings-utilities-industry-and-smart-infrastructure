"use client";

import Link from "next/link";
import { useState } from "react";
import { Pending, Severity, useErrorText } from "@/components/ui";
import { call, useApi } from "@/lib/api";
import { useI18n } from "@/lib/i18n";
import type { Alarm, Me, MetricSpec } from "@/lib/types";

export default function AlarmsPage() {
  const { t, pick, time, reading } = useI18n();
  const alarms = useApi<Alarm[]>("alarms", ["alarm", "work_order"]);
  const metrics = useApi<Record<string, MetricSpec>>("metrics").data;
  const me = useApi<Me>("auth/me").data;
  const [error, setError] = useState<unknown>();
  const text = useErrorText();
  if (!alarms.data) return <Pending error={alarms.error} />;

  async function acknowledge(id: string) {
    try {
      await call(`alarms/${id}/acknowledge`, {});
      setError(undefined);
    } catch (e) {
      setError(e);
    }
    void alarms.reload();
  }

  return (
    <>
      <h1>{t.nav.alarms}</h1>
      {error !== undefined && <p className="notice" role="alert">{text(error)}</p>}
      <section className="panel">
        {!alarms.data.length ? <p>{t.noAlarms}</p> : (
          <div className="scroll"><table>
            <thead><tr>{[t.status, t.alarm, t.value, t.opened, t.cleared, t.workOrder].map((h) => <th key={h}>{h}</th>)}</tr></thead>
            <tbody>{alarms.data.map((a) => (
              <tr key={a.id}>
                <td>{a.status === "cleared" ? <span className="soft small">{t.alarmStatus.cleared}</span> : <><Severity alarm={a} /><div className="soft small">{t.alarmStatus[a.status]}</div></>}</td>
                <td><Link href={`/devices/${a.device_id}`}>{pick(a, "rule")}</Link><div className="soft small">{pick(a, "device")}{a.channel && `${t.comma}${t.channel(a.channel)}`}</div></td>
                <td className="num">{a.trigger_value !== null && a.metric && <bdi>{reading(metrics?.[a.metric], { value: a.trigger_value, unit: metrics?.[a.metric]?.unit ?? "" })}</bdi>}</td>
                <td className="num"><bdi>{time(a.opened_at, a.timezone)}</bdi></td>
                <td className="num">{a.cleared_at && <bdi>{time(a.cleared_at, a.timezone)}</bdi>}</td>
                <td><div className="row">
                  {a.work_order_number && <Link href={`/work-orders#wo-${a.work_order_number}`}>{a.work_order_number}</Link>}
                  {a.status === "active" && me && me.role !== "viewer" && <button onClick={() => acknowledge(a.id)}>{t.acknowledge}</button>}
                </div></td>
              </tr>
            ))}</tbody>
          </table></div>
        )}
      </section>
    </>
  );
}
