"use client";

import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useState } from "react";
import { Deadline, JobView } from "@/components/job";
import { Scan } from "@/components/scan";
import { Pending, Status, useErrorText } from "@/components/ui";
import { ApiError, signIn } from "@/lib/api";
import { useI18n } from "@/lib/i18n";
import { usePhone, type Entry } from "@/lib/phone";
import type { WorkOrder } from "@/lib/types";

export default function JobsPage() {
  return <Suspense><Jobs /></Suspense>;
}

/** The technician's own page. The address changes without asking the server, so it also works without signal. */
const go = (id?: string) => {
  window.history.pushState(null, "", id ? `/jobs?id=${id}` : "/jobs");
  window.scrollTo(0, 0);
};

function Jobs() {
  const { t, pick, time } = useI18n();
  const text = useErrorText();
  const router = useRouter();
  const phone = usePhone();
  const [scanning, setScanning] = useState(false);
  const chosen = useSearchParams().get("id");
  const { me, jobs } = phone;
  const expired = phone.error instanceof ApiError && phone.error.status === 401;
  if (!me || !jobs) return expired ? <SignInAgain /> : <Pending error={phone.error} />;

  const mine = jobs.filter((j) => j.assignee_id === me.id);
  const job = mine.find((j) => j.id === chosen);
  const refused = phone.waiting.filter((e) => e.problem);
  const pending = phone.waiting.length - refused.length;
  const zone = jobs[0]?.timezone ?? Intl.DateTimeFormat().resolvedOptions().timeZone;

  const state = (
    <>
      {expired ? <SignInAgain /> : phone.offline ? (
        <p className="notice" role="status">{t.noSignal(time(new Date(phone.savedAt!).toISOString(), zone, "short"))} {pending > 0 && t.waitingToSend(pending)}</p>
      ) : pending > 0 && <p className="notice" role="status">{t.waitingToSend(pending)}</p>}
      {refused.map((e) => <Refused key={e.key} entry={e} job={jobs.find((j) => j.id === e.job)} reason={text(new ApiError(409, e.problem))}
        onDiscard={() => phone.discard(e)}
        onKeep={e.action?.note ? async () => { await phone.write(e.job, { action: { kind: "note", note: e.action!.note } }); await phone.discard(e); } : undefined} />)}
    </>
  );

  if (job) return (
    <>
      <p><button className="plain" onClick={() => go()}><span className="flip" aria-hidden>←</span> {t.nav.jobs}</button></p>
      {state}
      <JobView key={job.id} job={job} me={me} linked={!phone.offline} act={(action) => phone.write(job.id, { action })} picture={(blob, kind) => phone.write(job.id, { picture: { blob, kind } })} />
    </>
  );

  const open = mine.filter((j) => j.status !== "closed");
  const closed = mine.filter((j) => j.status === "closed");
  const list = (rows: WorkOrder[]) => (
    <ul className="cards">{rows.map((j) => (
      <li key={j.id}><button className="card" onClick={() => go(j.id)}>
        <span className="row between"><b><bdi>{j.number}</bdi>. {pick(j, "title")}</b><span>{t.jobStatus[j.status]}</span></span>
        <span className="row small soft"><span>{pick(j, "asset") || pick(j, "device")}</span><span>{t.priority[j.priority]}</span><Deadline job={j} />
          {phone.waiting.some((e) => e.job === j.id) && <Status tone="warning">{t.notSentYet}</Status>}</span>
      </button></li>
    ))}</ul>
  );
  return (
    <>
      <div className="row between"><h1>{t.nav.jobs}</h1><button onClick={() => setScanning(!scanning)}>{t.scanLabel}</button></div>
      {state}
      {scanning && <Scan onCancel={() => setScanning(false)} onAsset={(asset) => {
        setScanning(false);
        const here = open.filter((j) => j.asset_id === asset);
        if (here.length === 1) go(here[0].id);
        else router.push(`/assets/${asset}`);
      }} />}
      {chosen && !job && <p className="notice">{t.jobNotYours}</p>}
      {open.length ? list(open) : <p className="panel">{t.noJobs}</p>}
      {closed.length > 0 && <><h2>{t.closedToday}</h2>{list(closed)}</>}
    </>
  );
}

function SignInAgain() {
  const { t } = useI18n();
  return <p className="notice row between" role="alert"><span>{t.signInAgain}</span><button className="primary" onClick={signIn}>{t.signIn}</button></p>;
}

/** Something the server did not accept, for example because the office gave the job to someone else in the meantime. */
function Refused({ entry, job, reason, onDiscard, onKeep }: { entry: Entry; job?: WorkOrder; reason: string; onDiscard: () => void; onKeep?: () => void }) {
  const { t, pick } = useI18n();
  return (
    <div className="notice stack" role="alert">
      <p><bdi>{entry.title.number}</bdi>. {pick(entry.title, "title")}: {entry.picture ? t.photo : t.actions[entry.action!.kind]}{t.comma}{t.notAccepted}</p>
      <p>{reason}</p>
      {entry.action?.note && <p className="written"><bdi>{entry.action.note}</bdi></p>}
      <div className="row">{onKeep && job?.status !== "closed" && <button onClick={onKeep}>{t.keepAsNote}</button>}<button onClick={onDiscard}>{t.discard}</button></div>
    </div>
  );
}
