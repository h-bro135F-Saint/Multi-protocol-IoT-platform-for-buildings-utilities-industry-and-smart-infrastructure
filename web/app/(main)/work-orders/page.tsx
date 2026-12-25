"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";
import { Duration, Field, readDuration, text, useSubmit } from "@/components/form";
import { Deadline } from "@/components/job";
import { Pending, Status } from "@/components/ui";
import { call, useApi } from "@/lib/api";
import { useI18n } from "@/lib/i18n";
import { useMe } from "@/lib/me";
import type { Asset, Device, JobStatus, Priority, WorkOrder } from "@/lib/types";

export type Person = { id: string; name: string };
const STAGES: JobStatus[] = ["open", "accepted", "in_progress", "on_hold"];

export default function WorkOrdersPage() {
  const { t, pick, day } = useI18n();
  const [closed, setClosed] = useState(false);
  const [person, setPerson] = useState("");
  const [late, setLate] = useState(false);
  const [panel, setPanel] = useState<"new" | "targets">();
  const jobs = useApi<WorkOrder[]>(`work-orders?status=${closed ? "closed" : "unfinished"}`, ["alarm", "work_order"]);
  const people = useApi<Person[]>("technicians").data ?? [];
  const role = useMe()?.role ?? "viewer";
  if (!jobs.data) return <Pending error={jobs.error} />;
  const office = ["admin", "manager", "operator"].includes(role);
  const shown = jobs.data.filter((j) => (!person || (person === "nobody" ? !j.assignee_id : j.assignee_id === person)) && (!late || j.respond_late || j.resolve_late));
  const table = (rows: WorkOrder[]) => (
    <div className="scroll"><table>
      <thead><tr>{[t.workOrder, t.assignee, t.priorityLabel, closed ? t.jobStatus.closed : t.deadline, t.alarm].map((h) => <th key={h}>{h}</th>)}</tr></thead>
      <tbody>{rows.map((j) => (
        <tr key={j.id}>
          <td><Link href={`/work-orders/${j.id}`}><bdi>{j.number}</bdi>. {pick(j, "title")}</Link><div className="soft small">{pick(j, "asset")}</div></td>
          <td>{j.assignee ? <bdi>{j.assignee}</bdi> : <Status tone="warning">{t.noTechnician}</Status>}</td>
          <td>{t.priority[j.priority]}</td>
          <td>{closed ? <><bdi className="num">{day(j.closed_at!, j.timezone)}</bdi>{j.resolve_late && <div><Status tone="critical">{t.late}</Status></div>}</> : <Deadline job={j} />}</td>
          <td>{j.alarms.length > 0 && <Status tone={j.alarms.some((a) => !a.cleared_at) ? "warning" : "good"}>{j.alarms.some((a) => !a.cleared_at) ? t.stillOpen : t.alarmStatus.cleared}</Status>}</td>
        </tr>
      ))}</tbody>
    </table></div>
  );
  return (
    <>
      <div className="row between">
        <h1>{t.nav.workOrders}</h1>
        {office && <div className="row">
          {role !== "operator" && <button aria-pressed={panel === "targets"} onClick={() => setPanel(panel === "targets" ? undefined : "targets")}>{t.targets}</button>}
          <button className="primary" onClick={() => setPanel(panel === "new" ? undefined : "new")}>{t.newJob}</button>
        </div>}
      </div>
      {panel === "new" && <section className="panel"><h2>{t.newJob}</h2><NewJob people={people} onCancel={() => setPanel(undefined)} /></section>}
      {panel === "targets" && <Targets />}
      <div className="row">
        <div className="row" role="group" aria-label={t.status}>
          <button aria-pressed={!closed} onClick={() => setClosed(false)}>{t.unfinished}</button><button aria-pressed={closed} onClick={() => setClosed(true)}>{t.jobStatus.closed}</button>
        </div>
        <label className="row">{t.assignee}
          <select value={person} onChange={(e) => setPerson(e.target.value)}>
            <option value="">{t.all}</option><option value="nobody">{t.noTechnician}</option>{people.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}
          </select></label>
        <label className="row"><input type="checkbox" checked={late} onChange={(e) => setLate(e.target.checked)} />{t.onlyLate}</label>
      </div>
      {!shown.length && <p className="panel">{jobs.data.length ? t.noMatch : t.noWorkOrders}</p>}
      {closed ? shown.length > 0 && <section className="panel">{table(shown)}</section> : STAGES.map((stage) => {
        const rows = shown.filter((j) => j.status === stage);
        return rows.length > 0 && <section className="panel" key={stage}><h2>{t.stages[stage as keyof typeof t.stages]} <span className="soft">{rows.length}</span></h2>{table(rows)}</section>;
      })}
    </>
  );
}

function NewJob({ people, onCancel }: { people: Person[]; onCancel: () => void }) {
  const { t, pick } = useI18n();
  const router = useRouter();
  const assets = useApi<Asset[]>("assets").data ?? [];
  const devices = useApi<Device[]>("devices").data ?? [];
  const { busy, onSubmit, problem } = useSubmit(async (form) => {
    const [type, id] = text(form, "place").split(":");
    const made = await call<WorkOrder>("work-orders", {
      title: text(form, "title"), description: text(form, "description"), [type === "asset" ? "asset_id" : "device_id"]: id, priority: text(form, "priority"),
      assignee_id: text(form, "assignee") || null, checklist: text(form, "checklist").split("\n").map((l) => l.trim()).filter(Boolean), photo_required: form.get("photo") === "on",
    });
    router.push(`/work-orders/${made.id}`);
  });
  return (
    <form className="form" onSubmit={onSubmit}>
      <Field label={t.whatToDo}><input name="title" required maxLength={300} /></Field>
      <Field label={t.where}>
        <select name="place" required defaultValue=""><option value="">{t.chooseTarget}</option>
          <optgroup label={t.asset}>{assets.map((a) => <option key={a.id} value={`asset:${a.id}`}>{pick(a, "name")}</option>)}</optgroup>
          <optgroup label={t.device}>{devices.map((d) => <option key={d.id} value={`device:${d.id}`}>{pick(d, "name")}</option>)}</optgroup>
        </select></Field>
      <Field label={t.priorityLabel}><select name="priority" defaultValue="medium">{(["high", "medium", "low"] as Priority[]).map((p) => <option key={p} value={p}>{t.priority[p]}</option>)}</select></Field>
      <Field label={t.assignee}><select name="assignee"><option value="">{t.assignLater}</option>{people.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}</select></Field>
      <Field label={t.description}><textarea name="description" maxLength={4000} /></Field>
      <Field label={t.checklist} hint={t.oneStepPerLine}><textarea name="checklist" /></Field>
      <label className="wide row"><input type="checkbox" name="photo" />{t.photoRequired}</label>
      <div className="wide row"><button className="primary" disabled={busy}>{t.createJob}</button><button type="button" onClick={onCancel}>{t.cancel}</button>{problem}</div>
    </form>
  );
}

function Targets() {
  const { t } = useI18n();
  const targets = useApi<Record<Priority, { respond_s: number; resolve_s: number }>>("job-targets");
  if (!targets.data) return <Pending error={targets.error} />;
  return (
    <section className="panel stack">
      <h2>{t.targets}</h2>
      <p className="soft">{t.targetsHint}</p>
      {(["high", "medium", "low"] as Priority[]).map((p) => <Target key={p} priority={p} value={targets.data![p]} />)}
    </section>
  );
}

function Target({ priority, value }: { priority: Priority; value: { respond_s: number; resolve_s: number } }) {
  const { t } = useI18n();
  const { busy, done, onSubmit, problem } = useSubmit(async (form) => {
    await call(`job-targets/${priority}`, { respond_s: readDuration(form, "respond"), resolve_s: readDuration(form, "resolve") }, "PUT");
  });
  return (
    <form className="form" onSubmit={onSubmit}>
      <strong className="wide">{t.priority[priority]}</strong>
      <Duration name="respond" label={t.acceptWithin} seconds={value.respond_s} min={0} />
      <Duration name="resolve" label={t.finishWithin} seconds={value.resolve_s} min={0} />
      <div className="row wide"><button disabled={busy}>{t.save}</button>{done && <span role="status">{t.saved}</span>}{problem}</div>
    </form>
  );
}
