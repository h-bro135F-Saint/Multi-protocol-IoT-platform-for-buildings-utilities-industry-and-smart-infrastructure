"use client";

import Link from "next/link";
import { useEffect, useRef, useState } from "react";
import { Scan } from "@/components/scan";
import { directions } from "@/components/place";
import { Status, useErrorText } from "@/components/ui";
import { useI18n } from "@/lib/i18n";
import { shrink, type JobAction } from "@/lib/phone";
import type { JobNote, JobStatus, Me, WorkOrder } from "@/lib/types";

export function Deadline({ job }: { job: WorkOrder }) {
  const { t, day } = useI18n();
  if (job.status === "closed" || !job.resolve_by) return null;
  if (job.status === "on_hold") return <Status tone="off">{t.clockStopped}</Status>;
  const accept = job.status === "open" && !!job.respond_by && !job.respond_late;
  const by = accept ? job.respond_by! : job.resolve_by;
  const late = new Date(by).getTime() < Date.now();
  return <Status tone={late ? "critical" : "off"}>{late ? t.late : ""} {accept ? t.acceptBy : t.finishBy} <bdi className="num">{day(by, job.timezone)}</bdi></Status>;
}

/** One work order with everything known about it. `act` and `picture` decide how work reaches the server. */
export function JobView({ job, me, act, picture, linked = true, children }: {
  job: WorkOrder; me: Me; act: (action: JobAction) => Promise<void>; picture: (blob: Blob, kind: "photo" | "signature") => Promise<void>;
  linked?: boolean; children?: React.ReactNode;
}) {
  const { t, pick, day } = useI18n();
  const text = useErrorText();
  const [note, setNote] = useState("");
  const [signer, setSigner] = useState("");
  const [busy, setBusy] = useState(false);
  const [scanning, setScanning] = useState(false);
  const [problem, setProblem] = useState<string>();
  const signature = useRef<HTMLCanvasElement>(null);
  const [signed, setSigned] = useState(false);

  const allowed = me.role !== "viewer" && job.status !== "closed" && (me.role !== "technician" || !job.assignee_id || job.assignee_id === me.id);
  const written = !!note.trim();
  const active = job.status === "accepted" || job.status === "in_progress";
  const lastReopened = job.notes.findLast((n) => n.kind === "status" && n.body === "reopened")?.done_at ?? 0;
  const needs = [
    !written && t.needsNote, job.checks.some((c) => !c.done) && t.needsChecks,
    job.photo_required && !job.attachments.some((a) => a.kind === "photo" && new Date(a.taken_at) > new Date(lastReopened)) && t.needsPhoto,
    signed && !signer.trim() && t.needsSigner,
  ].filter((x) => x !== false);
  const openAlarm = job.alarms.some((a) => !a.cleared_at);

  async function run(work: () => Promise<void>) {
    setBusy(true);
    setProblem(undefined);
    try {
      await work();
    } catch (e) {
      setProblem(text(e));
    }
    setBusy(false);
  }
  const step = (action: JobAction, withNote = false) => run(async () => {
    await act(withNote || written ? { ...action, note: note.trim() } : action);
    setNote("");
  });
  const start = (scanned?: string) => {
    setScanning(false);
    if (scanned && scanned !== job.asset_id) setProblem(t.server["The label belongs to another asset"]);
    else void step(scanned ? { kind: "start", scanned_asset_id: scanned } : { kind: "start" });
  };
  const close = () => run(async () => {
    if (signed) await picture(await new Promise<Blob>((done, failed) => signature.current!.toBlob((b) => (b ? done(b) : failed(new Error())), "image/png")), "signature");
    await act({ kind: "close", note: note.trim(), ...(signer.trim() ? { signed_by: signer.trim() } : {}) });
    setNote("");
  });

  return (
    <>
      <div className="row between">
        <h1><bdi>{job.number}</bdi>. {pick(job, "title")}</h1>
        <strong>{t.jobStatus[job.status]}</strong>
      </div>
      {children}
      {problem && <p className="error" role="alert">{problem}</p>}
      <section className="panel stack">
        <p className="row"><span>{t.priority[job.priority]}</span><Deadline job={job} />
          {job.alarms.length > 0 && <Status tone={openAlarm ? "warning" : "good"}>{openAlarm ? t.alarmStillOpen : t.alarmRecovered}</Status>}</p>
        <dl className="facts">
          <div><dt>{t.asset}</dt><dd>{job.asset_id ? linked ? <Link href={`/assets/${job.asset_id}`}>{pick(job, "asset")}</Link> : pick(job, "asset") : t.none}</dd></div>
          {job.device_id && <div><dt>{t.device}</dt><dd>{linked ? <Link href={`/devices/${job.device_id}`}>{pick(job, "device")}</Link> : pick(job, "device")}</dd></div>}
          <div><dt>{t.site}</dt><dd>{pick(job, "site")}</dd></div>
          <div><dt>{t.assignee}</dt><dd>{job.assignee ?? t.noTechnician}</dd></div>
          <div><dt>{t.opened}</dt><dd className="num"><bdi>{day(job.created_at, job.timezone)}</bdi></dd></div>
          {job.alarms.length > 1 && <div><dt>{t.timesRaised}</dt><dd>{job.alarms.length}</dd></div>}
          {job.arrived_at && <div><dt>{t.arrived}</dt><dd className="num"><bdi>{day(job.arrived_at, job.timezone)}</bdi> {job.arrival_scanned && <Status tone="good">{t.labelScanned}</Status>}</dd></div>}
          {job.closed_at && <div><dt>{t.jobStatus.closed}</dt><dd className="num"><bdi>{day(job.closed_at, job.timezone)}</bdi></dd></div>}
          {job.signed_by && <div><dt>{t.signedBy}</dt><dd><bdi>{job.signed_by}</bdi></dd></div>}
        </dl>
      </section>

      {allowed && (job.status === "open" || job.status === "accepted") && !scanning && (
        <div className="row big">
          {job.status === "open" && <button className="primary" disabled={busy} onClick={() => step({ kind: "accept" })}>{t.accept}</button>}
          <button className={job.status === "accepted" ? "primary" : ""} disabled={busy} onClick={() => start()}>{t.arrivedStart}</button>
          {job.asset_id && <button disabled={busy} onClick={() => setScanning(true)}>{t.scanStart}</button>}
        </div>
      )}
      {scanning && <Scan onAsset={start} onCancel={() => setScanning(false)} />}
      {allowed && job.status === "on_hold" && <div className="row big"><button className="primary" disabled={busy} onClick={() => step({ kind: "resume" })}>{t.resume}</button></div>}

      {job.checks.length > 0 && (
        <section className="panel">
          <h2>{t.checklist}</h2>
          <ul className="plainlist">{job.checks.map((c) => (
            <li key={c.id} className="row between"><label className="tick"><input type="checkbox" checked={c.done} disabled={busy || !allowed || !active}
              onChange={() => run(() => act({ kind: c.done ? "uncheck" : "check", check_id: c.id }))} /><span>{pick(c, "text")}</span></label>
              {c.latitude != null && c.longitude != null && <a className="small" href={directions(c.latitude, c.longitude)} target="_blank" rel="noreferrer" aria-label={`${t.planning.directions}: ${pick(c, "text")}`}>{t.planning.directions}</a>}</li>
          ))}</ul>
          {allowed && !active && <p className="soft small">{t.checklistLater}</p>}
        </section>
      )}

      {(job.attachments.length > 0 || allowed) && (
        <section className="panel stack">
          <h2>{t.photos}</h2>
          {job.photo_required && <p className="soft small">{t.photoRequired}</p>}
          {job.attachments.length > 0 && <div className="photos">{job.attachments.map((a) => <Picture key={a.id} item={a} job={job} />)}</div>}
          {allowed && (
            <label className="button upload">{busy ? t.loading : t.addPhoto}
              <input type="file" accept="image/*" disabled={busy} onChange={(e) => {
                const [file] = e.target.files ?? [];
                e.target.value = "";
                if (file) void run(async () => {
                  const small = await shrink(file).catch(() => undefined);
                  if (small) await picture(small, "photo");
                  else setProblem(t.server["This file is not a picture that can be used"]);
                });
              }} /></label>
          )}
        </section>
      )}

      {allowed && (
        <section className="panel stack">
          <label className="field"><span>{t.noteLabel}</span><textarea value={note} onChange={(e) => setNote(e.target.value)} maxLength={4000} /></label>
          <div className="row">
            <button disabled={busy || !written} onClick={() => step({ kind: "note" }, true)}>{t.addNote}</button>
            {job.status !== "on_hold" && <button disabled={busy || !written} onClick={() => step({ kind: "hold" }, true)}>{t.hold}</button>}
            {job.assignee_id && <button disabled={busy || !written} onClick={() => step({ kind: "reject" }, true)}>{t.handBack}</button>}
            {!written && <span className="soft small">{t.noteFirst}</span>}
          </div>
          {job.status === "in_progress" && (
            <>
              <details>
                <summary>{t.signOff}</summary>
                <div className="stack">
                  <label className="field"><span>{t.signerName}</span><input value={signer} onChange={(e) => setSigner(e.target.value)} maxLength={200} /></label>
                  <Signature canvas={signature} onChange={setSigned} />
                </div>
              </details>
              {openAlarm && <p className="soft">{t.closeWithAlarm}</p>}
              <div className="row big">
                <button className="primary" disabled={busy || needs.length > 0} onClick={close}>{t.close}</button>
                {needs.length > 0 && <span className="soft small">{t.beforeClosing} {needs.join(t.comma)}</span>}
              </div>
            </>
          )}
        </section>
      )}

      <section className="panel job">
        <h2>{t.log}</h2>
        <ol>{job.notes.map((n) => (
          <li key={n.id}><Entry note={n} job={job} /> <span className="soft small">{n.author && <><bdi>{n.author}</bdi>{t.comma}</>}<bdi className="num">{day(n.done_at, job.timezone)}</bdi>
            {new Date(n.created_at).getTime() - new Date(n.done_at).getTime() > 120_000 && <> ({t.sentAt} <bdi className="num">{day(n.created_at, job.timezone)}</bdi>)</>}</span></li>
        ))}</ol>
      </section>
    </>
  );
}

function Entry({ note, job }: { note: JobNote; job: WorkOrder }) {
  const { t, pick } = useI18n();
  const step = job.checks.find((c) => c.id === note.body);
  switch (note.kind) {
    case "status": return <>{note.body === "reopened" ? t.reopened : `${t.movedTo}: ${t.jobStatus[note.body as JobStatus]}`}</>;
    case "assignment": return <>{t.assignedTo} <bdi>{note.body}</bdi></>;
    case "rejection": return <>{t.handedBack}: <bdi>{note.body}</bdi></>;
    case "check": return <>{t.ticked}: {step && pick(step, "text")}</>;
    case "uncheck": return <>{t.unticked}: {step && pick(step, "text")}</>;
    case "photo": return <>{t.photoAdded}</>;
    case "signature": return <>{t.signedBy} <bdi>{note.body}</bdi></>;
    case "late": return <>{note.body === "respond" ? t.lateAccept : t.lateFinish}</>;
    default: return <bdi className="written">{note.body}</bdi>;
  }
}

function Picture({ item, job }: { item: WorkOrder["attachments"][number]; job: WorkOrder }) {
  const { t, day } = useI18n();
  const [local, setLocal] = useState<string>();
  useEffect(() => {
    if (!item.blob) return;
    const url = URL.createObjectURL(item.blob);
    setLocal(url);
    return () => URL.revokeObjectURL(url);
  }, [item.blob]);
  const label = `${item.kind === "photo" ? t.photo : t.signature}, ${day(item.taken_at, job.timezone)}`;
  const address = item.blob ? local : `/api/v1/pictures/${item.id}`;
  return <a href={address} target="_blank" rel="noreferrer">{address && <img src={address} alt={label} title={label} className={item.kind} loading="lazy" />}</a>;
}

/** Drawn with a finger, a pen or the mouse. */
function Signature({ canvas, onChange }: { canvas: React.RefObject<HTMLCanvasElement | null>; onChange: (signed: boolean) => void }) {
  const { t } = useI18n();
  const last = useRef<[number, number]>(null);
  const place = (e: React.PointerEvent<HTMLCanvasElement>): [number, number] => {
    const box = e.currentTarget.getBoundingClientRect();
    return [((e.clientX - box.left) * e.currentTarget.width) / box.width, ((e.clientY - box.top) * e.currentTarget.height) / box.height];
  };
  return (
    <div className="stack">
      <canvas ref={canvas} width={800} height={260} className="signature" role="img" aria-label={t.signature}
        onPointerDown={(e) => { e.currentTarget.setPointerCapture(e.pointerId); last.current = place(e); }}
        onPointerMove={(e) => {
          if (!last.current) return;
          const g = e.currentTarget.getContext("2d")!;
          const to = place(e);
          g.lineWidth = 4;
          g.lineCap = "round";
          g.strokeStyle = "#12262b";
          g.beginPath();
          g.moveTo(...last.current);
          g.lineTo(...to);
          g.stroke();
          last.current = to;
          onChange(true);
        }}
        onPointerUp={() => { last.current = null; }} onPointerCancel={() => { last.current = null; }} />
      <p className="row between small soft"><span>{t.signHere}</span>
        <button type="button" className="plain" onClick={() => { canvas.current!.getContext("2d")!.clearRect(0, 0, 800, 260); onChange(false); }}>{t.clear}</button></p>
    </div>
  );
}
