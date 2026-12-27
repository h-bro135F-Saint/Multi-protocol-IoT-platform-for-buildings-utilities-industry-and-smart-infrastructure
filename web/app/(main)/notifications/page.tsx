"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { useSubmit } from "@/components/form";
import { Field } from "@/components/form";
import { Pending, Status } from "@/components/ui";
import { call, useApi } from "@/lib/api";
import { useI18n } from "@/lib/i18n";
import { useMe } from "@/lib/me";
import { subscription, switchOff, switchOn } from "@/lib/push";
import type { Notice, Preferences } from "@/lib/types";

export default function NotificationsPage() {
  const { t, pick, day } = useI18n();
  const list = useApi<{ unread: number; items: Notice[] }>("notifications", ["notification"]);
  const role = useMe()?.role;
  const unread = list.data?.unread;
  useEffect(() => {
    // Seen means read. The marks stay until the page is opened again.
    if (unread) void call("notifications/read", {}).catch(() => {});
  }, [unread]);
  if (!list.data) return <Pending error={list.error} />;
  const target = (n: Notice) =>
    n.work_order_id && (role === "technician" || n.kind.startsWith("job_")) ? (role === "technician" ? `/jobs?id=${n.work_order_id}` : `/work-orders/${n.work_order_id}`) : n.alarm_id ? "/alarms" : n.kind === "programme_failed" ? "/programmes" : n.kind === "early_warning" ? "/early" : undefined;
  const zone = Intl.DateTimeFormat().resolvedOptions().timeZone;
  return (
    <>
      <h1>{t.nav.notifications}</h1>
      <Settings />
      {!list.data.items.length ? <p className="panel">{t.noNotifications}</p> : (
        <section className="panel"><ul className="plainlist lines">{list.data.items.map((n) => (
          <li key={n.id}>
            <p className="row"><Status tone={n.severity === "info" ? "off" : n.severity}>{t.notices[n.kind]}</Status>{!n.read_at && <strong className="small">{t.unread}</strong>}</p>
            <p>{target(n) ? <Link href={target(n)!}>{pick(n, "subject")}</Link> : pick(n, "subject")}</p>
            <p className="row small soft"><bdi className="num">{day(n.created_at, n.timezone ?? zone)}</bdi>
              {n.deliveries.map((d) => <span key={d.channel}>{t.channels[d.channel]}: {t.deliveryStatus[d.status]}{d.error && ` (${t.deliveryErrors[d.error] ?? d.error})`}</span>)}</p>
          </li>
        ))}</ul></section>
      )}
    </>
  );
}

function Settings() {
  const { t, lang } = useI18n();
  const own = useApi<Preferences>("notifications/preferences");
  const [phone, setPhone] = useState<"on" | "off" | "blocked" | "unsupported">();
  const [sent, setSent] = useState(false);
  useEffect(() => { void subscription().then(setPhone); }, []);
  const save = useSubmit(async (form) => {
    await call("notifications/preferences", { email: form.get("email") === "on", push: form.get("push") === "on", min_severity: form.get("severity"), lang: form.get("lang") }, "PUT");
    await own.reload();
  });
  if (!own.data) return null;
  const p = own.data;
  return (
    <section className="panel">
      <h2>{t.howToReceive}</h2>
      <form className="form" onSubmit={save.onSubmit}>
        <div className="stack">
          <label className="row"><input type="checkbox" name="email" defaultChecked={p.email} />{t.byEmail}</label>
          {!p.email_works && <small className="soft">{t.emailNotSetUp}</small>}
          <label className="row"><input type="checkbox" name="push" defaultChecked={p.push} />{t.byPush}</label>
        </div>
        <Field label={t.alarmsFrom} hint={t.alarmsFromHint}><select name="severity" defaultValue={p.min_severity}>{(["info", "warning", "critical"] as const).map((s) => <option key={s} value={s}>{t.severity[s]}</option>)}</select></Field>
        <Field label={t.language}><select name="lang" defaultValue={p.lang ?? lang}><option value="en">English</option><option value="ar">العربية</option></select></Field>
        <div className="wide row"><button className="primary" disabled={save.busy}>{t.save}</button>{save.done && <span role="status">{t.saved}</span>}{save.problem}</div>
      </form>
      <div className="stack device">
        <h3>{t.thisDevice}</h3>
        {!p.push_key ? <p className="soft">{t.pushNotSetUp}</p> : phone === "unsupported" ? <p className="soft">{t.pushUnsupported}</p> : phone === "blocked" ? <p className="soft">{t.pushBlocked}</p> : (
          <div className="row"><Status tone={phone === "on" ? "good" : "off"}>{phone === "on" ? t.pushOn : t.pushOff}</Status>
            <button disabled={!phone || save.busy} onClick={() => save.run(async () => { setPhone(phone === "on" ? await switchOff() : await switchOn(p.push_key!)); })}>{phone === "on" ? t.turnOff : t.turnOn}</button></div>
        )}
        <div className="row"><button disabled={save.busy} onClick={() => save.run(async () => { await call("notifications/test", {}); setSent(true); })}>{t.sendTest}</button>{sent && <span role="status">{t.testSent}</span>}</div>
      </div>
    </section>
  );
}
