"use client";

import Link from "next/link";
import { use, useState } from "react";
import type { Person } from "../page";
import { useSubmit } from "@/components/form";
import { JobView } from "@/components/job";
import { Pending } from "@/components/ui";
import { call, useApi } from "@/lib/api";
import { useI18n } from "@/lib/i18n";
import { useMe } from "@/lib/me";
import { sendPicture, uuid, type JobAction } from "@/lib/phone";
import type { WorkOrder } from "@/lib/types";

export default function WorkOrderPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = use(params);
  const { t } = useI18n();
  const job = useApi<WorkOrder>(`work-orders/${id}`, ["alarm", "work_order"]);
  const people = useApi<Person[]>("technicians").data ?? [];
  const me = useMe();
  const [person, setPerson] = useState("");
  const [reason, setReason] = useState("");
  const office = useSubmit(async () => {});
  if (!job.data || !me) return <Pending error={job.error} />;
  const { data } = job;
  async function act(action: JobAction) {
    try {
      await call(`work-orders/${id}/actions`, { id: uuid(), ...action });
    } finally {
      await job.reload();
    }
  }
  const manages = ["admin", "manager", "operator"].includes(me.role);
  return (
    <>
      <p><Link href="/work-orders"><span className="flip" aria-hidden>←</span> {t.nav.workOrders}</Link></p>
      <JobView job={data} me={me} act={act} picture={async (blob, kind) => { await sendPicture(id, uuid(), blob, kind); await job.reload(); }}>
        {manages && (
          <section className="panel stack">
            {data.status === "closed" ? (
              <div className="row">
                <label className="field grow"><span>{t.reopenReason}</span><input value={reason} onChange={(e) => setReason(e.target.value)} maxLength={4000} /></label>
                <button disabled={office.busy || !reason.trim()} onClick={() => office.run(async () => { await act({ kind: "reopen", note: reason.trim() }); setReason(""); })}>{t.reopen}</button>
              </div>
            ) : (
              <div className="row">
                <select aria-label={t.assignee} value={person} onChange={(e) => setPerson(e.target.value)}>
                  <option value="">{t.chooseTechnician}</option>
                  {people.filter((p) => p.id !== data.assignee_id).map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}
                </select>
                <button className={data.assignee_id ? "" : "primary"} disabled={office.busy || !person} onClick={() => office.run(async () => { await act({ kind: "assign", assignee_id: person }); setPerson(""); })}>{data.assignee_id ? t.reassign : t.assign}</button>
              </div>
            )}
            {office.problem}
          </section>
        )}
      </JobView>
    </>
  );
}
