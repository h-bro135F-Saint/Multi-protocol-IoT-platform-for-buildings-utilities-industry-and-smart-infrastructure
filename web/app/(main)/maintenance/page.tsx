"use client";

import Link from "next/link";
import { useState } from "react";
import { Field, Steps, text, useSubmit } from "@/components/form";
import { Tabs } from "@/components/place";
import { Remove, usePlanningTabs } from "@/components/tabs";
import { Pending, Status } from "@/components/ui";
import { call, useApi } from "@/lib/api";
import { useI18n } from "@/lib/i18n";
import { useMe } from "@/lib/me";
import type { Asset, Device, Plan } from "@/lib/types";

type Person = { id: string; name: string };

export default function MaintenancePage() {
  const { t, pick, calendar, date } = useI18n();
  const p = t.planning;
  const tabs = usePlanningTabs();
  const plans = useApi<Plan[]>("maintenance-plans", ["work_order"]);
  const assets = useApi<Asset[]>("assets");
  const devices = useApi<Device[]>("devices");
  const people = useApi<Person[]>("technicians").data ?? [];
  const me = useMe();
  const manage = !!me && ["admin", "manager"].includes(me.role);
  const [editing, setEditing] = useState<string>();
  const act = useSubmit(async () => {});
  const form = (plan?: Plan) => <PlanForm key={plan?.id ?? "new"} plan={plan} assets={assets.data!} devices={devices.data!} people={people}
    onDone={async (changed) => { if (changed) await plans.reload(); setEditing(undefined); }} />;
  const ready = plans.data && assets.data && devices.data;
  return (
    <>
      <div className="stack"><h1>{t.maintenance}</h1><Tabs links={tabs} current="/maintenance" /></div>
      <div className="row between"><p className="soft grow">{p.plansHint}</p>
        {manage && ready && editing !== "new" && <button className="primary" onClick={() => setEditing("new")}>{p.addPlan}</button>}</div>
      {act.problem}
      {!ready ? <Pending error={plans.error ?? assets.error ?? devices.error} /> : (
        <>
          {editing === "new" && <section className="panel"><h2>{p.addPlan}</h2>{form()}</section>}
          {!plans.data!.length && editing !== "new" && <p className="panel">{p.noPlans}</p>}
          {plans.data!.map((m) => (
            <section className="panel stack" key={m.id}>
              <div className="row between"><div><h2>{pick(m, "title")}</h2>
                <p className="row small soft">{m.asset_id ? <Link href={`/assets/${m.asset_id}`}>{pick(m, "asset")}</Link> : <Link href={`/devices/${m.device_id}`}>{pick(m, "device")}</Link>}
                  <span>{p.every(m.every, m.unit)}</span><span>{t.priority[m.priority]}</span><span>{m.assignee ?? t.noTechnician}</span>{!m.enabled && <span>{p.paused}</span>}</p></div>
                {manage && editing !== m.id && <div className="row"><button aria-label={`${t.edit}: ${pick(m, "title")}`} onClick={() => setEditing(m.id)}>{t.edit}</button>
                  <Remove label={`${t.delete}: ${pick(m, "title")}`} busy={act.busy} onRemove={() => act.run(async () => { await call(`maintenance-plans/${m.id}`, {}, "DELETE"); await plans.reload(); })} /></div>}
              </div>
              {editing === m.id ? form(m) : <dl className="facts num">
                {m.open_job && <div><dt>{p.openNow}</dt><dd><Link href={`/work-orders/${m.open_job.id}`}>{t.workOrder} <bdi>{m.open_job.number}</bdi></Link>{" "}
                  {new Date(`${m.open_job.planned_for}T23:59:59Z`).getTime() < Date.now() ? <Status tone="warning">{p.dueOn(calendar(m.open_job.planned_for))}</Status> : <span className="soft">{p.dueOn(calendar(m.open_job.planned_for))}</span>}</dd></div>}
                {m.enabled && <div><dt>{p.nextDue}</dt><dd><bdi>{calendar(m.next_due)}</bdi></dd></div>}
                <div><dt>{p.lastDone}</dt><dd><bdi>{m.last_done_at ? date(m.last_done_at, m.timezone) : t.never}</bdi></dd></div>
              </dl>}
            </section>
          ))}
        </>
      )}
    </>
  );
}

function PlanForm({ plan, assets, devices, people, onDone }: { plan?: Plan; assets: Asset[]; devices: Device[]; people: Person[]; onDone: (changed: boolean) => Promise<void> }) {
  const { t, pick } = useI18n();
  const p = t.planning;
  const [steps, setSteps] = useState(plan?.checklist ?? []);
  const { busy, onSubmit, problem } = useSubmit(async (form) => {
    const [type, id] = text(form, "target").split(":");
    await call(plan ? `maintenance-plans/${plan.id}` : "maintenance-plans", {
      title_en: text(form, "title_en"), title_ar: text(form, "title_ar"), asset_id: type === "asset" ? id : null, device_id: type === "device" ? id : null,
      every: Number(form.get("every")), unit: form.get("unit"), first_due: form.get("first"), lead_days: Number(form.get("lead")), priority: form.get("priority"),
      assignee_id: text(form, "assignee") || null, checklist: steps, photo_required: form.get("photo") === "on", enabled: form.get("enabled") === "on",
    }, plan ? "PUT" : "POST");
    await onDone(true);
  });
  return (
    <form className="form" onSubmit={onSubmit}>
      <Field label={p.titleEn}><input name="title_en" required maxLength={200} defaultValue={plan?.title_en} dir="ltr" lang="en" /></Field>
      <Field label={p.titleAr}><input name="title_ar" required maxLength={200} defaultValue={plan?.title_ar} dir="rtl" lang="ar" /></Field>
      <Field label={p.on}><select name="target" required defaultValue={plan ? (plan.asset_id ? `asset:${plan.asset_id}` : `device:${plan.device_id}`) : ""}>
        <option value="">{t.chooseTarget}</option>
        <optgroup label={t.asset}>{assets.map((a) => <option key={a.id} value={`asset:${a.id}`}>{pick(a, "name")}</option>)}</optgroup>
        <optgroup label={t.device}>{devices.map((d) => <option key={d.id} value={`device:${d.id}`}>{pick(d, "name")}</option>)}</optgroup></select></Field>
      <Field label={p.repeat}><span className="pair"><input name="every" type="number" min={1} max={366} step={1} required defaultValue={plan?.every ?? 3} dir="ltr" />
        <select name="unit" aria-label={p.repeat} defaultValue={plan?.unit ?? "month"}>{(["day", "week", "month"] as const).map((u) => <option key={u} value={u}>{p.units[u]}</option>)}</select></span></Field>
      <Field label={p.firstDue}><input name="first" type="date" required defaultValue={plan?.first_due} dir="ltr" /></Field>
      <Field label={p.lead}><input name="lead" type="number" min={0} max={90} step={1} required defaultValue={plan?.lead_days ?? 3} dir="ltr" /></Field>
      <Field label={t.priorityLabel}><select name="priority" defaultValue={plan?.priority ?? "medium"}>{(["low", "medium", "high"] as const).map((x) => <option key={x} value={x}>{t.priority[x]}</option>)}</select></Field>
      <Field label={t.assignee}><select name="assignee" defaultValue={plan?.assignee_id ?? ""}><option value="">{t.assignLater}</option>{people.map((x) => <option key={x.id} value={x.id}>{x.name}</option>)}</select></Field>
      <Steps steps={steps} change={setSteps} />
      <label className="wide row"><input type="checkbox" name="photo" defaultChecked={plan?.photo_required} />{t.photoRequired}</label>
      <label className="wide row"><input type="checkbox" name="enabled" defaultChecked={plan?.enabled ?? true} />{p.active}</label>
      <div className="wide row"><button className="primary" disabled={busy}>{plan ? t.save : p.addPlan}</button><button type="button" onClick={() => onDone(false)}>{t.cancel}</button>{problem}</div>
    </form>
  );
}
