"use client";

import Link from "next/link";
import { useState } from "react";
import { Pending, Status, useErrorText } from "@/components/ui";
import { call, useApi } from "@/lib/api";
import { useI18n } from "@/lib/i18n";
import type { JobStatus, Me, WorkOrder } from "@/lib/types";

type Person = { id: string; name: string };

export default function WorkOrdersPage() {
  const { t } = useI18n();
  const jobs = useApi<WorkOrder[]>("work-orders", ["alarm", "work_order"]);
  const people = useApi<Person[]>("technicians").data ?? [];
  const me = useApi<Me>("auth/me").data;
  if (!jobs.data) return <Pending error={jobs.error} />;
  return (
    <>
      <h1>{t.nav.workOrders}</h1>
      {!jobs.data.length && <p className="panel">{t.noWorkOrders}</p>}
      {jobs.data.map((job) => <Job key={job.id} job={job} people={people} role={me?.role ?? "viewer"} reload={jobs.reload} />)}
    </>
  );
}

function Job({ job, people, role, reload }: { job: WorkOrder; people: Person[]; role: Me["role"]; reload: () => Promise<void> }) {
  const { t, pick, time } = useI18n();
  const text = useErrorText();
  const [note, setNote] = useState("");
  const [person, setPerson] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>();
  const open = job.status !== "closed";
  const canWork = open && role !== "viewer";
  const canAssign = open && ["admin", "manager", "operator"].includes(role);

  async function act(action: string, body: unknown) {
    setBusy(true);
    try {
      await call(`work-orders/${job.id}/${action}`, body);
      setNote("");
      setError(undefined);
    } catch (e) {
      setError(e);
    }
    await reload();
    setBusy(false);
  }
  const move = (status: JobStatus) => act("status", { status, note });
  const entry = (n: WorkOrder["notes"][number]) =>
    n.kind === "assignment" ? `${t.assignedTo} ${n.body}` : n.kind === "status" ? `${t.movedTo}: ${t.jobStatus[n.body as JobStatus]}` : n.body;

  return (
    <article className="panel job" id={`wo-${job.number}`}>
      <div className="row between">
        <h2><bdi>{job.number}</bdi>. {job.device_id ? <Link href={`/devices/${job.device_id}`}>{pick(job, "title")}</Link> : pick(job, "title")}</h2>
        <strong>{t.jobStatus[job.status]}</strong>
      </div>
      <p className="row soft small">
        <span>{t.priority[job.priority]}</span>
        {job.asset_en && <span>{pick(job, "asset")}</span>}
        <span>{t.opened} <bdi className="num">{time(job.created_at, job.timezone)}</bdi></span>
        <span>{t.assignee}: {job.assignee ? <bdi>{job.assignee}</bdi> : t.noTechnician}</span>
        <Status tone={job.alarm_open ? "warning" : "good"}>{job.alarm_open ? t.alarmStillOpen : t.alarmRecovered}</Status>
      </p>
      {job.notes.length > 0 && (
        <details open={open}>
          <summary>{t.log}</summary>
          <ol>{job.notes.map((n) => <li key={n.id}><bdi>{entry(n)}</bdi> <span className="soft small"><bdi>{n.author}</bdi>{t.comma}<bdi className="num">{time(n.created_at, job.timezone)}</bdi></span></li>)}</ol>
        </details>
      )}
      {error !== undefined && <p className="error" role="alert">{text(error)}</p>}
      {canAssign && (
        <div className="row">
          <select aria-label={t.assignee} value={person} onChange={(e) => setPerson(e.target.value)}>
            <option value="">{t.chooseTechnician}</option>
            {people.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}
          </select>
          <button disabled={busy || !person} onClick={() => act("assign", { assignee_id: person })}>{t.assign}</button>
        </div>
      )}
      {canWork && (
        <>
          <label>{t.noteLabel}<textarea value={note} onChange={(e) => setNote(e.target.value)} maxLength={4000} /></label>
          <div className="row">
            {job.status === "open" && <button className="primary" disabled={busy} onClick={() => move("in_progress")}>{t.start}</button>}
            {job.status === "on_hold" && <button className="primary" disabled={busy} onClick={() => move("in_progress")}>{t.resume}</button>}
            {job.status === "in_progress" && <button className="primary" disabled={busy || !note.trim()} onClick={() => move("closed")}>{t.close}</button>}
            {job.status !== "on_hold" && <button disabled={busy} onClick={() => move("on_hold")}>{t.hold}</button>}
            <button disabled={busy || !note.trim()} onClick={() => act("notes", { body: note })}>{t.addNote}</button>
            {job.status === "in_progress" && !note.trim() && <span className="soft small">{t.closeHint}</span>}
          </div>
        </>
      )}
    </article>
  );
}
