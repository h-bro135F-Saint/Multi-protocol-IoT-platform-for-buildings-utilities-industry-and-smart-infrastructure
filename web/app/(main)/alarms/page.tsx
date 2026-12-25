"use client";

import Link from "next/link";
import { useState } from "react";
import { Field, text, useSubmit } from "@/components/form";
import { Pending, Severity, Status } from "@/components/ui";
import { call, useApi } from "@/lib/api";
import { useI18n } from "@/lib/i18n";
import { useMe } from "@/lib/me";
import type { Alarm, Asset, Device, MetricSpec, Silence } from "@/lib/types";

type Show = "open" | "cleared" | "all";

export default function AlarmsPage() {
  const { t, pick, time, day, reading } = useI18n();
  const [show, setShow] = useState<Show>("open");
  const [severity, setSeverity] = useState("");
  const alarms = useApi<Alarm[]>(`alarms?status=${show}`, ["alarm", "work_order"]);
  const metrics = useApi<Record<string, MetricSpec>>("metrics").data;
  const role = useMe()?.role ?? "viewer";
  const change = useSubmit(async () => {});
  const office = ["admin", "manager", "operator"].includes(role);
  const act = (path: string, body: unknown) => change.run(async () => {
    try {
      await call(path, body);
    } finally {
      await alarms.reload();
    }
  });
  const shown = alarms.data?.filter((a) => !severity || a.severity === severity);

  return (
    <>
      <h1>{t.nav.alarms}</h1>
      <div className="row">
        <div className="row" role="group" aria-label={t.status}>{(["open", "cleared", "all"] as Show[]).map((s) => <button key={s} aria-pressed={show === s} onClick={() => setShow(s)}>{t.alarmFilter[s]}</button>)}</div>
        <label className="row">{t.severityLabel}
          <select value={severity} onChange={(e) => setSeverity(e.target.value)}><option value="">{t.all}</option>{(["critical", "warning", "info"] as const).map((s) => <option key={s} value={s}>{t.severity[s]}</option>)}</select></label>
      </div>
      {change.problem}
      {!shown ? <Pending error={alarms.error} /> : !shown.length ? <p className="panel">{show === "open" ? t.allClear : t.noAlarms}</p> : (
        <section className="panel">{shown.map((a) => (
          <article className="alarm" key={a.id}>
            <div className="row between">
              <div className="grow">
                <p className="row"><Severity alarm={a} /><strong>{pick(a, "rule")}</strong>
                  {a.trigger_value !== null && a.metric && <bdi className="num">{reading(metrics?.[a.metric], { value: a.trigger_value, unit: metrics?.[a.metric]?.unit ?? "" })}</bdi>}</p>
                <p className="row small soft">
                  <span>{t.alarmStatus[a.status]}</span>
                  <span><Link href={`/devices/${a.device_id}`}>{pick(a, "device")}</Link>{a.channel && `${t.comma}${t.channel(a.channel)}`}</span>
                  {a.asset_en && <span>{pick(a, "asset")}</span>}
                  <span>{t.opened} <bdi className="num">{time(a.opened_at, a.timezone)}</bdi></span>
                  {a.escalated_at && a.status === "active" && <Status tone="critical">{t.escalated}</Status>}
                  {a.snoozed_until && a.status !== "cleared" && <Status tone="off">{t.snoozedUntil} <bdi className="num">{day(a.snoozed_until, a.timezone)}</bdi></Status>}
                </p>
              </div>
              <div className="row">
                {a.work_order_id && <Link href={`/work-orders/${a.work_order_id}`}>{t.workOrder} <bdi>{a.work_order_number}</bdi></Link>}
                {a.status === "active" && office && (
                  <select aria-label={`${t.snooze}: ${pick(a, "rule")}`} value="" disabled={change.busy} onChange={(e) => act(`alarms/${a.id}/snooze`, { minutes: Number(e.target.value) })}>
                    <option value="">{t.snooze}</option>{[30, 120, 480].map((m) => <option key={m} value={m}>{t.duration(m * 60)}</option>)}
                  </select>
                )}
                {a.status === "active" && role !== "viewer" && <button disabled={change.busy} onClick={() => act(`alarms/${a.id}/acknowledge`, {})}>{t.acknowledge}</button>}
              </div>
            </div>
            <details><summary className="small">{t.log}</summary>
              <ol className="plainlist small">{a.events.map((e, i) => <li key={i}>{t.alarmEvents[e.event]} <span className="soft">{e.actor && <><bdi>{e.actor}</bdi>{t.comma}</>}<bdi className="num">{time(e.at, a.timezone)}</bdi></span></li>)}</ol>
            </details>
          </article>
        ))}</section>
      )}
      <Silences office={office} />
    </>
  );
}

function Silences({ office }: { office: boolean }) {
  const { t, pick, day } = useI18n();
  const silences = useApi<Silence[]>("silences", ["alarm"]);
  const assets = useApi<Asset[]>("assets").data ?? [];
  const devices = useApi<Device[]>("devices").data ?? [];
  const [adding, setAdding] = useState(false);
  const { busy, onSubmit, problem, run } = useSubmit(async (form) => {
    const [type, id] = text(form, "place").split(":");
    await call("silences", { [type === "asset" ? "asset_id" : "device_id"]: id, minutes: Number(form.get("minutes")), reason: text(form, "reason") });
    await silences.reload();
    setAdding(false);
  });
  if (!silences.data || (!office && !silences.data.length)) return null;
  return (
    <section className="panel stack">
      <div className="row between"><h2>{t.maintenance}</h2>{office && !adding && <button onClick={() => setAdding(true)}>{t.addSilence}</button>}</div>
      <p className="soft">{t.maintenanceHint}</p>
      {adding && (
        <form className="form" onSubmit={onSubmit}>
          <Field label={t.where}>
            <select name="place" required defaultValue=""><option value="">{t.chooseTarget}</option>
              <optgroup label={t.asset}>{assets.map((a) => <option key={a.id} value={`asset:${a.id}`}>{pick(a, "name")}</option>)}</optgroup>
              <optgroup label={t.device}>{devices.map((d) => <option key={d.id} value={`device:${d.id}`}>{pick(d, "name")}</option>)}</optgroup>
            </select></Field>
          <Field label={t.howLong}><select name="minutes" defaultValue={120}>{[30, 60, 120, 240, 480, 1440, 4320, 10080].map((m) => <option key={m} value={m}>{t.duration(m * 60)}</option>)}</select></Field>
          <Field label={t.reason}><input name="reason" required maxLength={300} /></Field>
          <div className="wide row"><button className="primary" disabled={busy}>{t.addSilence}</button><button type="button" onClick={() => setAdding(false)}>{t.cancel}</button></div>
        </form>
      )}
      {problem}
      {silences.data.length > 0 && <ul className="plainlist">{silences.data.map((s) => (
        <li key={s.id} className="row between">
          <span><strong>{pick(s, "device") || pick(s, "asset")}</strong>{t.comma}<bdi>{s.reason}</bdi> <span className="soft small">{t.until} <bdi className="num">{day(s.until, s.timezone)}</bdi>{t.comma}<bdi>{s.created_by_name}</bdi></span></span>
          {office && <button disabled={busy} onClick={() => run(async () => { await call(`silences/${s.id}`, undefined, "DELETE"); await silences.reload(); })}>{t.endNow}</button>}
        </li>
      ))}</ul>}
    </section>
  );
}
