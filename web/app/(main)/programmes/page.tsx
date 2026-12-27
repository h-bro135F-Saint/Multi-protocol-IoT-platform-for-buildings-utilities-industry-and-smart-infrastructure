"use client";

import Link from "next/link";
import { useState } from "react";
import { Field, Names, text, useSubmit, Week, WEEK } from "@/components/form";
import { Tabs, useSite } from "@/components/place";
import { Remove, usePlanningTabs } from "@/components/tabs";
import { Pending, Status } from "@/components/ui";
import { call, useApi } from "@/lib/api";
import { useI18n } from "@/lib/i18n";
import { useMe } from "@/lib/me";
import type { CommandSpec, Device, MetricSpec, Programme, ReportSettings, TimedStep } from "@/lib/types";

type Metrics = Record<string, MetricSpec>;
const TONES = { waiting: "off", sent: "off", done: "good", failed: "warning" } as const;

/** What a command sets, and how a value of it is written. */
function useSettingWords(devices: Device[], metrics: Metrics) {
  const { lang, reading } = useI18n();
  const spec = (kind: string) => devices.flatMap((d) => d.commands).find((c) => c.kind === kind);
  return {
    spec,
    name: (kind: string) => metrics[spec(kind)?.metric ?? ""]?.[lang] ?? kind,
    value: (kind: string, value: number) => { const m = metrics[spec(kind)?.metric ?? ""]; return reading(m, { value, unit: m?.unit ?? "" }); },
  };
}

export default function ProgrammesPage() {
  const { t, pick, day } = useI18n();
  const p = t.planning;
  const tabs = usePlanningTabs();
  const list = useApi<Programme[]>("programmes", ["telemetry"]);
  const devices = useApi<Device[]>("devices");
  const metrics = useApi<Metrics>("metrics");
  const me = useMe();
  const manage = !!me && ["admin", "manager"].includes(me.role);
  const [editing, setEditing] = useState<string>();
  const [setting, setSetting] = useState<string>();
  const act = useSubmit(async () => {});
  const words = useSettingWords(devices.data ?? [], metrics.data ?? {});
  const done = async (changed: boolean) => { if (changed) await list.reload(); setEditing(undefined); };
  const when = (s: TimedStep) => {
    const days = s.days.length === 7 ? "" : `${WEEK.filter((d) => s.days.includes(d)).map((d) => t.days[d - 1]).join(t.comma)} `;
    if (s.at) return `${days}\u2068${s.at.slice(0, 5)}\u2069`;
    const sun = p[s.sun!];
    return days + (s.offset_min === 0 ? sun : s.offset_min < 0 ? p.beforeSun(-s.offset_min, sun) : p.afterSun(s.offset_min, sun));
  };
  const ready = list.data && devices.data && metrics.data;
  return (
    <>
      <div className="stack"><h1>{p.programmes}</h1><Tabs links={tabs} current="/programmes" /></div>
      <div className="row between"><p className="soft grow">{p.programmesHint}</p>
        {manage && ready && editing !== "new" && <button className="primary" onClick={() => setEditing("new")}>{p.add}</button>}</div>
      {act.problem}
      {!ready ? <Pending error={list.error ?? devices.error ?? metrics.error} /> : (
        <>
          {editing === "new" && <section className="panel"><h2>{p.add}</h2><ProgrammeForm devices={devices.data!} metrics={metrics.data!} onDone={done} /></section>}
          {!list.data!.length && editing !== "new" && <p className="panel">{p.none}</p>}
          {list.data!.map((x) => (
            <section className="panel stack" key={x.id}>
              <div className="row between"><div><h2>{pick(x, "name")}</h2><p className="row small soft"><span>{words.name(x.kind)}</span><span>{x.enabled ? p.active : p.paused}</span></p></div>
                {editing !== x.id && <div className="row">
                  {me && me.role !== "viewer" && me.role !== "technician" && setting !== x.id && <button onClick={() => setSetting(x.id)}>{p.setAll}</button>}
                  {manage && <><button aria-label={`${t.edit}: ${pick(x, "name")}`} onClick={() => setEditing(x.id)}>{t.edit}</button>
                    <Remove label={`${t.delete}: ${pick(x, "name")}`} busy={act.busy} onRemove={() => act.run(async () => { await call(`programmes/${x.id}`, {}, "DELETE"); await list.reload(); })} /></>}</div>}
              </div>
              {editing === x.id ? <ProgrammeForm programme={x} devices={devices.data!} metrics={metrics.data!} onDone={done} /> : (
                <>
                  {setting === x.id && <SetAll programme={x} spec={words.spec(x.kind)} metrics={metrics.data!} onDone={async () => { await list.reload(); }} onClose={() => setSetting(undefined)} />}
                  <ul className="plainlist num">{x.steps.map((s, i) => <li key={i} className="row"><strong className="moment">{words.value(x.kind, s.value)}</strong><span>{when(s)}</span></li>)}</ul>
                  {x.enabled && <dl className="facts num">
                    {x.current && <div><dt>{p.now}</dt><dd>{words.value(x.kind, x.current.value)}</dd></div>}
                    {x.following && <div><dt>{p.next}</dt><dd>{words.value(x.kind, x.following.value)}{t.comma}<bdi>{day(x.following.at, x.timezone)}</bdi></dd></div>}
                  </dl>}
                  <ul className="plainlist">{x.targets.map((d) => (
                    <li key={d.device_id + d.channel} className="row"><Link href={`/devices/${d.device_id}`}>{pick(d, "name")}{d.channel && `${t.comma}${t.channel(d.channel)}`}</Link>
                      {!d.control_enabled ? <Status tone="off">{p.controlIsOff}</Status> : x.enabled && <Status tone={TONES[d.state]}>{p.states[d.state]}</Status>}
                      {d.control_enabled && d.problem && <span className="soft small">{t.server[d.problem as keyof typeof t.server] ?? d.problem}</span>}</li>))}</ul>
                </>
              )}
            </section>
          ))}
        </>
      )}
    </>
  );
}

function ValueInput({ spec, metrics, name, value, onChange }: { spec?: CommandSpec; metrics: Metrics; name?: string; value?: number | string; onChange?: (value: string) => void }) {
  const { t, lang } = useI18n();
  const words = metrics[spec?.metric ?? ""];
  const shared = { name, required: true, ...(onChange ? { value: value ?? "", onChange: (e: { target: { value: string } }) => onChange(e.target.value) } : { defaultValue: value ?? "" }) };
  return (
    <Field label={words?.unit ? `${t.planning.setTo} (${words.unit})` : t.planning.setTo} hint={spec?.min != null && spec.max != null ? t.valueRange(String(spec.min), String(spec.max)) : undefined}>
      {spec?.options ? <select {...shared}><option value="">{t.planning.choose}</option>{spec.options.map((o) => <option key={o} value={o}>{words?.states?.[String(o)]?.[lang] ?? o}</option>)}</select>
        : <input {...shared} type="number" min={spec?.min ?? undefined} max={spec?.max ?? undefined} step={spec?.step ?? "any"} dir="ltr" />}
    </Field>
  );
}

function SetAll({ programme, spec, metrics, onDone, onClose }: { programme: Programme; spec?: CommandSpec; metrics: Metrics; onDone: () => Promise<void>; onClose: () => void }) {
  const { t, pick } = useI18n();
  const [results, setResults] = useState<{ device_id: string; channel: string; problem: string | null }[]>();
  const { busy, onSubmit, problem } = useSubmit(async (form) => {
    setResults(await call(`programmes/${programme.id}/send`, { value: Number(form.get("value")), reason: text(form, "reason") }));
    await onDone();
  });
  return (
    <form className="form notice" onSubmit={onSubmit}>
      <p className="wide">{t.planning.setAllHint(programme.targets.length)}</p>
      <ValueInput spec={spec} metrics={metrics} name="value" />
      <Field label={t.reason}><input name="reason" required minLength={3} maxLength={500} /></Field>
      <div className="wide row"><button className="primary" disabled={busy}>{t.planning.setAll}</button><button type="button" onClick={onClose}>{t.cancel}</button>{problem}
        {results && <span role="status">{t.planning.sentTo(results.filter((r) => !r.problem).length, results.length)}</span>}</div>
      {results?.some((r) => r.problem) && <ul className="wide plainlist small">{results.filter((r) => r.problem).map((r) => {
        const target = programme.targets.find((x) => x.device_id === r.device_id && x.channel === r.channel);
        return <li key={r.device_id + r.channel}>{target && pick(target, "name")}: {t.server[r.problem as keyof typeof t.server] ?? r.problem}</li>;
      })}</ul>}
    </form>
  );
}

type Draft = { days: number[]; moment: "clock" | "sunrise" | "sunset"; at: string; offset: string; value: string };
const draft = (s?: TimedStep): Draft => ({ days: s?.days ?? WEEK, moment: s?.sun ?? "clock", at: s?.at?.slice(0, 5) ?? "18:00", offset: String(s?.offset_min ?? 0), value: s ? String(s.value) : "" });

function ProgrammeForm({ programme, devices, metrics, onDone }: { programme?: Programme; devices: Device[]; metrics: Metrics; onDone: (changed: boolean) => Promise<void> }) {
  const { t, pick } = useI18n();
  const p = t.planning;
  const { site, picker } = useSite(programme?.site_id);
  const place = useApi<ReportSettings>(site ? `reports/settings?site_id=${site.id}` : null).data;
  const words = useSettingWords(devices, metrics);
  const here = devices.filter((d) => d.site_id === site?.id && d.commands.length);
  const kinds = [...new Set(here.flatMap((d) => d.commands.map((c) => c.kind)))];
  const [chosen, setKind] = useState(programme?.kind ?? "");
  const kind = kinds.includes(chosen) ? chosen : "";
  const [targets, setTargets] = useState<string[]>(programme?.targets.map((x) => `${x.device_id}|${x.channel}`) ?? []);
  const [steps, setSteps] = useState<Draft[]>(programme?.steps.map(draft) ?? [draft()]);
  const change = (at: number, part: Partial<Draft>) => setSteps(steps.map((s, i) => (i === at ? { ...s, ...part } : s)));
  const choices = here.flatMap((d) => d.commands.filter((c) => c.kind === kind).flatMap((c) => (c.channels ?? [""]).map((channel) => ({ key: `${d.id}|${channel}`, device: d, channel }))));
  const picked = targets.filter((x) => choices.some((c) => c.key === x));
  const { busy, onSubmit, problem } = useSubmit(async (form) => {
    await call(programme ? `programmes/${programme.id}` : "programmes", {
      site_id: site!.id, name_en: text(form, "name_en"), name_ar: text(form, "name_ar"), kind, enabled: form.get("enabled") === "on",
      steps: steps.map((s) => ({ days: s.days, value: Number(s.value), ...(s.moment === "clock" ? { at: s.at } : { sun: s.moment, offset_min: Number(s.offset) }) })),
      targets: picked.map((x) => ({ device_id: x.split("|")[0], channel: x.split("|")[1] })),
    }, programme ? "PUT" : "POST");
    await onDone(true);
  });
  return (
    <form className="form" onSubmit={onSubmit}>
      <Names en={programme?.name_en} ar={programme?.name_ar} />
      {picker()}
      <Field label={p.setting}><select required value={kind} onChange={(e) => { setKind(e.target.value); setTargets([]); setSteps(steps.map((s) => ({ ...s, value: "" }))); }}>
        <option value="">{p.choose}</option>{kinds.map((k) => <option key={k} value={k}>{words.name(k)}</option>)}</select></Field>
      {site && !kinds.length && <p className="wide soft">{p.noDevices}</p>}
      {kind && <fieldset><legend>{p.devices}</legend><div className="stack">{choices.map((c) => (
        <label key={c.key} className="row"><input type="checkbox" checked={targets.includes(c.key)} onChange={() => setTargets(targets.includes(c.key) ? targets.filter((x) => x !== c.key) : [...targets, c.key])} />
          <span>{pick(c.device, "name")}{c.channel && `${t.comma}${t.channel(c.channel)}`}</span>{!c.device.control_enabled && <span className="soft small">{p.controlIsOff}</span>}</label>))}</div></fieldset>}
      {kind && steps.map((s, i) => (
        <fieldset key={i} className="form">
          <legend className="row between"><span>{p.steps} <bdi>{i + 1}</bdi></span>{steps.length > 1 && <button type="button" className="plain small" onClick={() => setSteps(steps.filter((_, x) => x !== i))}>{t.removePoint}</button>}</legend>
          <Week label={p.steps} days={s.days} change={(days) => change(i, { days })} />
          <Field label={p.at}><select value={s.moment} onChange={(e) => change(i, { moment: e.target.value as Draft["moment"] })}>
            <option value="clock">{p.clock}</option>{(["sunrise", "sunset"] as const).map((x) => <option key={x} value={x} disabled={place?.latitude == null && s.moment !== x}>{p[x]}</option>)}</select></Field>
          {s.moment === "clock" ? <Field label={t.time}><input type="time" required dir="ltr" value={s.at} onChange={(e) => change(i, { at: e.target.value })} /></Field>
            : <Field label={p.minutesFrom}><input type="number" required min={-180} max={180} step={1} dir="ltr" value={s.offset} onChange={(e) => change(i, { offset: e.target.value })} /></Field>}
          <ValueInput spec={words.spec(kind)} metrics={metrics} value={s.value} onChange={(value) => change(i, { value })} />
        </fieldset>
      ))}
      {kind && steps.length < 20 && <div className="wide row"><button type="button" onClick={() => setSteps([...steps, draft()])}>{p.addTime}</button>
        {place && place.latitude === null && <span className="soft small">{p.needsPlace} <Link href="/reports/settings">{t.reports.settings}</Link></span>}</div>}
      <label className="wide row"><input type="checkbox" name="enabled" defaultChecked={programme?.enabled ?? true} />{p.active}</label>
      <p className="wide soft small">{p.saveSends}</p>
      <div className="wide row"><button className="primary" disabled={busy || !kind || !picked.length || steps.some((s) => !s.days.length)}>{programme ? t.save : p.add}</button><button type="button" onClick={() => onDone(false)}>{t.cancel}</button>{problem}</div>
    </form>
  );
}
