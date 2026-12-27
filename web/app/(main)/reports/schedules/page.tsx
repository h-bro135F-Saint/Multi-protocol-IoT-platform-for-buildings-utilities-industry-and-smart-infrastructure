"use client";

import { useState } from "react";
import { Field, useSubmit } from "@/components/form";
import { Tabs, useSite } from "@/components/place";
import { Remove, useReportTabs } from "@/components/tabs";
import { Pending, Status } from "@/components/ui";
import { call, useApi } from "@/lib/api";
import { useI18n } from "@/lib/i18n";
import { useMe } from "@/lib/me";
import type { Period, ReportKind, Schedule } from "@/lib/types";

type All = { email_works: boolean; schedules: Schedule[]; people: { id: string; name: string }[] };

export default function SchedulesPage() {
  const { t, pick, day } = useI18n();
  const tabs = useReportTabs();
  const all = useApi<All>("report-schedules");
  const me = useMe();
  const manage = !!me && ["admin", "manager"].includes(me.role);
  const [editing, setEditing] = useState<string>();
  const act = useSubmit(async () => {});
  const r = t.reports;
  const done = async (changed: boolean) => { if (changed) await all.reload(); setEditing(undefined); };
  return (
    <>
      <div className="stack"><h1>{r.schedules}</h1><Tabs links={tabs} current="/reports/schedules" /></div>
      <div className="row between"><p className="soft grow">{r.schedulesHint} {r.weekNote}</p>
        {manage && editing !== "new" && <button className="primary" onClick={() => setEditing("new")}>{r.addSchedule}</button>}</div>
      {act.problem}
      {!all.data ? <Pending error={all.error} /> : (
        <>
          {!all.data.email_works && <p className="notice">{t.emailNotSetUp}</p>}
          {editing === "new" && <section className="panel"><h2>{r.addSchedule}</h2><ScheduleForm people={all.data.people} onDone={done} /></section>}
          {!all.data.schedules.length && editing !== "new" && <p className="panel">{r.noSchedules}</p>}
          {all.data.schedules.map((s) => (
            <section className="panel stack" key={s.id}>
              {editing === s.id ? <ScheduleForm schedule={s} people={all.data!.people} onDone={done} /> : (
                <div className="row between"><div>
                  <h2>{s.kinds.map((k) => r.kinds[k]).join(t.comma)}</h2>
                  <p>{pick(s, "site")}{t.comma}{r.every[s.period]}{t.comma}<bdi className="num">{String(s.send_hour).padStart(2, "0")}:00</bdi></p>
                  <p className="soft">{s.recipients.map((p) => all.data!.people.find((x) => x.id === p)?.name).filter(Boolean).join(t.comma)}</p>
                  <p className="row small">{!s.enabled && <span>{t.planning.paused}</span>}
                    {s.last?.failed ? <Status tone="warning">{r.someFailed(s.last.failed)}</Status> : null}
                    <span className="soft">{s.last?.at ? <>{r.lastSent} <bdi className="num">{day(s.last.at, s.timezone)}</bdi></> : r.notYet}</span></p>
                </div>
                {manage && <div className="row"><button onClick={() => setEditing(s.id)}>{t.edit}</button>
                  <Remove label={t.delete} busy={act.busy} onRemove={() => act.run(async () => { await call(`report-schedules/${s.id}`, {}, "DELETE"); await all.reload(); })} /></div>}
                </div>
              )}
            </section>
          ))}
        </>
      )}
    </>
  );
}

function ScheduleForm({ schedule, people, onDone }: { schedule?: Schedule; people: All["people"]; onDone: (changed: boolean) => Promise<void> }) {
  const { t } = useI18n();
  const r = t.reports;
  const { site, picker } = useSite(schedule?.site_id);
  const [kinds, setKinds] = useState<string[]>(schedule?.kinds ?? ["energy"]);
  const [to, setTo] = useState<string[]>(schedule?.recipients.filter((id) => people.some((p) => p.id === id)) ?? []);
  const flip = (list: string[], item: string) => (list.includes(item) ? list.filter((x) => x !== item) : [...list, item]);
  const { busy, onSubmit, problem } = useSubmit(async (form) => {
    await call(schedule ? `report-schedules/${schedule.id}` : "report-schedules", {
      site_id: site!.id, kinds, period: form.get("period"), send_hour: Number(form.get("hour")), recipients: to, enabled: form.get("enabled") === "on",
    }, schedule ? "PUT" : "POST");
    await onDone(true);
  });
  return (
    <form className="form" onSubmit={onSubmit}>
      {picker()}
      <Field label={r.period}><select name="period" defaultValue={schedule?.period ?? "month"}>{(["day", "week", "month"] as Period[]).map((p) => <option key={p} value={p}>{r.every[p]}</option>)}</select></Field>
      <Field label={r.sendAt}><select name="hour" defaultValue={schedule?.send_hour ?? 7} dir="ltr">{Array.from({ length: 24 }, (_, h) => <option key={h} value={h}>{String(h).padStart(2, "0")}:00</option>)}</select></Field>
      <fieldset><legend>{r.which}</legend><div className="row">{(Object.keys(r.kinds) as ReportKind[]).map((k) => <label key={k} className="row tight"><input type="checkbox" checked={kinds.includes(k)} onChange={() => setKinds(flip(kinds, k))} />{r.kinds[k]}</label>)}</div></fieldset>
      <fieldset><legend>{r.people}</legend><div className="row">{people.map((p) => <label key={p.id} className="row tight"><input type="checkbox" checked={to.includes(p.id)} onChange={() => setTo(flip(to, p.id))} /><bdi>{p.name}</bdi></label>)}</div><small className="soft">{r.peopleHint}</small></fieldset>
      <label className="wide row"><input type="checkbox" name="enabled" defaultChecked={schedule?.enabled ?? true} />{t.planning.active}</label>
      <div className="wide row"><button className="primary" disabled={busy || !site || !kinds.length || !to.length}>{schedule ? t.save : r.addSchedule}</button><button type="button" onClick={() => onDone(false)}>{t.cancel}</button>{problem}</div>
    </form>
  );
}
