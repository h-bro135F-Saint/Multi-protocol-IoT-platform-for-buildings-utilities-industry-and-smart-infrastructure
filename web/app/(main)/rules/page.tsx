"use client";

import { useState } from "react";
import { Duration, Field, Names, readDuration, text, useSubmit } from "@/components/form";
import { Pending, Severity } from "@/components/ui";
import { call, useApi } from "@/lib/api";
import { useI18n } from "@/lib/i18n";
import type { Asset, Device, Me, MetricSpec, Rule } from "@/lib/types";

type Person = { id: string; name: string };

type Extra = { device_id: string; metric: string; comparator: "lt" | "gt"; limit: string; clear: string };
const WEEK = [7, 1, 2, 3, 4, 5, 6]; // Sunday first, as in Saudi Arabia
type Metrics = Record<string, MetricSpec>;
/** On/off readings are 0 or 1, so a limit of one half between them separates the two states. */
const isSwitch = (spec?: MetricSpec) => !!spec?.states && Object.keys(spec.states).length === 2;

export default function RulesPage() {
  const { t, lang, pick, reading } = useI18n();
  const rules = useApi<Rule[]>("rules");
  const assets = useApi<Asset[]>("assets");
  const devices = useApi<Device[]>("devices");
  const metrics = useApi<Metrics>("metrics");
  const me = useApi<Me>("auth/me").data;
  const people = useApi<Person[]>("technicians").data ?? [];
  const [editing, setEditing] = useState<string>();
  const toggle = useSubmit(async () => {});
  if (!rules.data || !assets.data || !devices.data || !metrics.data) return <Pending error={rules.error ?? assets.error ?? devices.error ?? metrics.error} />;
  const manage = !!me && ["admin", "manager"].includes(me.role);

  const target = (r: Rule) => {
    const row = assets.data!.find((a) => a.id === r.asset_id) ?? devices.data!.find((d) => d.id === r.device_id);
    return row ? pick(row, "name") : t.allDevices;
  };
  const describe = (r: Rule) => {
    if (r.kind === "offline") return t.offlineRule(t.duration(r.duration_s));
    const more = r.also.map((c) => {
      const s = metrics.data![c.metric];
      const device = devices.data!.find((d) => d.id === c.device_id);
      const value = isSwitch(s) ? `${t.is} ${s.states![c.comparator === "gt" ? "1" : "0"][lang]}` : `${c.comparator === "lt" ? t.below : t.above} ${reading(undefined, { value: c.threshold, unit: s.unit })}`;
      return ` ${t.and} ${s[lang]}${device ? ` (${pick(device, "name")})` : ""} ${value}`;
    }).join("");
    const spec = metrics.data![r.metric!];
    const wait = r.duration_s ? ` ${t.forDuration(t.duration(r.duration_s))}` : "";
    if (isSwitch(spec)) return `${spec[lang]} ${t.is} ${spec.states![r.comparator === "gt" ? "1" : "0"][lang]}${more}${wait}`;
    const show = (value: number) => reading(undefined, { value, unit: spec.unit });
    return `${spec[lang]} ${r.comparator === "lt" ? t.below : t.above} ${show(r.threshold!)}${more}${wait}. ${r.comparator === "lt" ? t.clearsAbove : t.clearsBelow} ${show(r.clear_threshold!)}.`;
  };
  const when = (r: Rule) => [
    r.active_days && WEEK.filter((d) => r.active_days!.includes(d)).map((d) => t.days[d - 1]).join(t.comma),
    r.active_from && t.fromTo(r.active_from.slice(0, 5), r.active_to!.slice(0, 5)),
  ].filter(Boolean).join(" ");
  const form = (rule?: Rule) => (
    <RuleForm key={rule?.id ?? "new"} rule={rule} assets={assets.data!} devices={devices.data!} metrics={metrics.data!} people={people}
      onDone={async (changed) => { if (changed) await rules.reload(); setEditing(undefined); }} />
  );

  return (
    <>
      <div className="row between">
        <div><h1>{t.nav.rules}</h1><p className="soft">{t.rulesIntro}</p></div>
        {manage && editing !== "new" && <button className="primary" onClick={() => setEditing("new")}>{t.addRule}</button>}
      </div>
      {toggle.problem}
      {editing === "new" && <section className="panel"><h2>{t.addRule}</h2>{form()}</section>}
      {!rules.data.length && <p className="panel">{t.noRules}</p>}
      {rules.data.map((r) => (
        <section className="panel" key={r.id}>
          <div className="row between">
            <div className={r.enabled ? "" : "soft"}>
              <h2>{pick(r, "name")}</h2>
              <p>{describe(r)}</p>
              <p className="row small soft"><span>{t.appliesTo} {target(r)}</span><Severity alarm={r} /><span>{r.enabled ? t.on : t.off}</span>
                {when(r) && <span>{when(r)}</span>}{r.escalate_after_s && <span>{t.escalatesAfter(t.duration(r.escalate_after_s))}</span>}
                {r.create_work_order && r.assignee_id && <span>{t.assignedTo} {people.find((p) => p.id === r.assignee_id)?.name ?? t.noTechnician}</span>}</p>
            </div>
            {manage && editing !== r.id && (
              <div className="row">
                <button aria-label={`${t.edit}: ${pick(r, "name")}`} onClick={() => setEditing(r.id)}>{t.edit}</button>
                <button disabled={toggle.busy} aria-label={`${r.enabled ? t.turnOff : t.turnOn}: ${pick(r, "name")}`}
                  onClick={() => toggle.run(async () => { await call(`rules/${r.id}`, { enabled: !r.enabled }, "PATCH"); await rules.reload(); })}>{r.enabled ? t.turnOff : t.turnOn}</button>
              </div>
            )}
          </div>
          {editing === r.id && <>{form(r)}</>}
        </section>
      ))}
    </>
  );
}

function RuleForm({ rule, assets, devices, metrics, people, onDone }: {
  rule?: Rule; assets: Asset[]; devices: Device[]; metrics: Metrics; people: Person[]; onDone: (changed: boolean) => Promise<void>;
}) {
  const { t, lang, pick } = useI18n();
  const [kind, setKind] = useState<Rule["kind"]>(rule?.kind ?? "threshold");
  const [target, setTarget] = useState(rule?.asset_id ? `asset:${rule.asset_id}` : rule?.device_id ? `device:${rule.device_id}` : "");
  const [metric, setMetric] = useState(rule?.metric ?? "");
  const [comparator, setComparator] = useState<"lt" | "gt">(rule?.comparator ?? "lt");
  const [limit, setLimit] = useState(rule?.threshold?.toString() ?? "");

  const [extras, setExtras] = useState<Extra[]>(rule?.also.map((c) => ({ device_id: c.device_id, metric: c.metric, comparator: c.comparator, limit: String(c.threshold), clear: String(c.clear_threshold) })) ?? []);
  const [days, setDays] = useState<number[]>(rule?.active_days ?? WEEK);
  const [hours, setHours] = useState(!!rule?.active_from);
  const [job, setJob] = useState(rule?.create_work_order ?? true);
  const [escalate, setEscalate] = useState(!!rule?.escalate_after_s);
  const [steps, setSteps] = useState(rule?.checklist ?? []);
  const change = (at: number, part: Partial<Extra>) => setExtras(extras.map((e, i) => (i === at ? { ...e, ...part } : e)));

  const [type, id] = target.split(":");
  const covered = devices.filter((d) => (type === "asset" ? d.asset_id === id : d.id === id));
  // Only readings the chosen device really sends; coded values with more than two states have no higher or lower.
  const options = [...new Set([...covered.flatMap((d) => d.capabilities), ...(rule?.metric && target.endsWith(rule.asset_id ?? rule.device_id ?? "-") ? [rule.metric] : [])])]
    .filter((m) => metrics[m] && (metrics[m].kind !== "state" || isSwitch(metrics[m]))).sort((a, b) => metrics[a][lang].localeCompare(metrics[b][lang], lang));
  const spec = kind === "threshold" && options.includes(metric) ? metrics[metric] : undefined;
  const withUnit = (label: string) => (spec?.unit ? `${label} (${spec.unit})` : label);

  const { busy, onSubmit, problem } = useSubmit(async (form) => {
    const bounds = kind === "offline" ? { metric: null, comparator: null, threshold: null, clear_threshold: null }
      : isSwitch(spec) ? { metric, comparator, threshold: 0.5, clear_threshold: 0.5 }
        : { metric, comparator, threshold: Number(limit), clear_threshold: Number(form.get("clear")) };
    await call(rule ? `rules/${rule.id}` : "rules", {
      name_en: text(form, "name_en"), name_ar: text(form, "name_ar"), kind, ...bounds,
      asset_id: type === "asset" ? id : null, device_id: type === "device" ? id : null,
      duration_s: readDuration(form, "duration"), severity: form.get("severity"), create_work_order: job,
      also: kind === "offline" ? [] : extras.map((e) => ({ device_id: e.device_id, metric: e.metric, comparator: e.comparator,
        ...(isSwitch(metrics[e.metric]) ? { threshold: 0.5, clear_threshold: 0.5 } : { threshold: Number(e.limit), clear_threshold: Number(e.clear) }) })),
      active_days: days.length === 7 || !days.length ? null : days, active_from: hours ? form.get("from") : null, active_to: hours ? form.get("to") : null,
      escalate_after_s: escalate ? readDuration(form, "escalate") : null,
      assignee_id: (job && text(form, "assignee")) || null, checklist: job ? steps.filter((s) => s.en.trim() || s.ar.trim()) : [], photo_required: job && form.get("photo") === "on",
    }, rule ? "PUT" : "POST");
    await onDone(true);
  });

  return (
    <form className="form" onSubmit={onSubmit}>
      <Names en={rule?.name_en} ar={rule?.name_ar} />
      <Field label={t.ruleKind}>
        <select value={kind} onChange={(e) => setKind(e.target.value as Rule["kind"])}>
          <option value="threshold">{t.kinds.threshold}</option><option value="offline">{t.kinds.offline}</option>
        </select>
      </Field>
      <Field label={t.appliesTo}>
        <select required={kind === "threshold"} value={target} onChange={(e) => setTarget(e.target.value)}>
          <option value="">{kind === "offline" ? t.allDevices : t.chooseTarget}</option>
          <optgroup label={t.asset}>{assets.filter((a) => devices.some((d) => d.asset_id === a.id) || a.id === rule?.asset_id).map((a) => <option key={a.id} value={`asset:${a.id}`}>{pick(a, "name")}</option>)}</optgroup>
          <optgroup label={t.device}>{devices.map((d) => <option key={d.id} value={`device:${d.id}`}>{pick(d, "name")}</option>)}</optgroup>
        </select>
      </Field>
      {kind === "threshold" && (
        <Field label={t.reading}>
          <select required value={spec ? metric : ""} disabled={!target} onChange={(e) => setMetric(e.target.value)}>
            <option value="">{t.chooseReading}</option>
            {options.map((m) => <option key={m} value={m}>{metrics[m][lang]}</option>)}
          </select>
        </Field>
      )}
      {spec && isSwitch(spec) && (
        <Field label={t.condition}>
          <select value={comparator} onChange={(e) => setComparator(e.target.value as "lt" | "gt")}>
            <option value="gt">{t.is} {spec.states!["1"][lang]}</option><option value="lt">{t.is} {spec.states!["0"][lang]}</option>
          </select>
        </Field>
      )}
      {spec && !isSwitch(spec) && (
        <>
          <Field label={t.condition}>
            <select value={comparator} onChange={(e) => setComparator(e.target.value as "lt" | "gt")}><option value="lt">{t.below}</option><option value="gt">{t.above}</option></select>
          </Field>
          <Field label={withUnit(t.limit)}><input type="number" step="any" required value={limit} onChange={(e) => setLimit(e.target.value)} dir="ltr" /></Field>
          <Field label={withUnit(comparator === "lt" ? t.clearsAbove : t.clearsBelow)}>
            <input name="clear" type="number" step="any" required defaultValue={rule?.clear_threshold ?? ""} min={comparator === "lt" ? limit : undefined} max={comparator === "gt" ? limit : undefined} dir="ltr" />
          </Field>
        </>
      )}
      {kind === "threshold" && extras.map((e, i) => {
        const device = devices.find((d) => d.id === e.device_id);
        const usable = (device?.capabilities ?? []).filter((m) => metrics[m] && (metrics[m].kind !== "state" || isSwitch(metrics[m])));
        const s = metrics[e.metric];
        return (
          <fieldset key={i} className="form">
            <legend className="row between"><span>{t.andAlso}</span><button type="button" className="plain small" onClick={() => setExtras(extras.filter((_, x) => x !== i))}>{t.removePoint}</button></legend>
            <Field label={t.device}><select required value={e.device_id} onChange={(x) => change(i, { device_id: x.target.value, metric: "" })}><option value="">{t.chooseDevice}</option>{devices.map((d) => <option key={d.id} value={d.id}>{pick(d, "name")}</option>)}</select></Field>
            <Field label={t.reading}><select required value={e.metric} disabled={!device} onChange={(x) => change(i, { metric: x.target.value })}><option value="">{t.chooseReading}</option>{usable.map((m) => <option key={m} value={m}>{metrics[m][lang]}</option>)}</select></Field>
            {s && <Field label={t.condition}><select value={e.comparator} onChange={(x) => change(i, { comparator: x.target.value as "lt" | "gt" })}>
              {isSwitch(s) ? <><option value="gt">{t.is} {s.states!["1"][lang]}</option><option value="lt">{t.is} {s.states!["0"][lang]}</option></> : <><option value="lt">{t.below}</option><option value="gt">{t.above}</option></>}</select></Field>}
            {s && !isSwitch(s) && <>
              <Field label={s.unit ? `${t.limit} (${s.unit})` : t.limit}><input type="number" step="any" required dir="ltr" value={e.limit} onChange={(x) => change(i, { limit: x.target.value })} /></Field>
              <Field label={e.comparator === "lt" ? t.clearsAbove : t.clearsBelow}><input type="number" step="any" required dir="ltr" value={e.clear} min={e.comparator === "lt" ? e.limit : undefined} max={e.comparator === "gt" ? e.limit : undefined} onChange={(x) => change(i, { clear: x.target.value })} /></Field>
            </>}
          </fieldset>
        );
      })}
      {kind === "threshold" && extras.length < 4 && <div className="wide row"><button type="button" onClick={() => setExtras([...extras, { device_id: "", metric: "", comparator: "gt", limit: "", clear: "" }])}>{t.addCondition}</button><span className="soft small">{t.addConditionHint}</span></div>}
      <Duration name="duration" label={t.lasting} seconds={rule?.duration_s ?? 300} min={0} hint={kind === "offline" ? t.offlineHint : undefined} />
      <Field label={t.severityLabel}>
        <select name="severity" defaultValue={rule?.severity ?? "warning"}>{(["info", "warning", "critical"] as const).map((s) => <option key={s} value={s}>{t.severity[s]}</option>)}</select>
      </Field>
      <fieldset className="form">
        <legend>{t.whenActive}</legend>
        <div className="wide row" role="group" aria-label={t.whenActive}>{WEEK.map((d) => <label key={d} className="row tight"><input type="checkbox" checked={days.includes(d)} onChange={(e) => setDays(e.target.checked ? [...days, d] : days.filter((x) => x !== d))} />{t.days[d - 1]}</label>)}</div>
        <label className="wide row"><input type="checkbox" checked={hours} onChange={(e) => setHours(e.target.checked)} />{t.onlyHours}</label>
        {hours && <><Field label={t.from}><input type="time" name="from" required defaultValue={rule?.active_from?.slice(0, 5) ?? "08:00"} dir="ltr" /></Field>
          <Field label={t.to} hint={t.hoursHint}><input type="time" name="to" required defaultValue={rule?.active_to?.slice(0, 5) ?? "17:00"} dir="ltr" /></Field></>}
      </fieldset>
      <fieldset className="form">
        <legend>{t.whatHappens}</legend>
        <label className="wide row"><input type="checkbox" checked={escalate} onChange={(e) => setEscalate(e.target.checked)} />{t.escalateLabel}</label>
        {escalate && <Duration name="escalate" label={t.escalateAfter} seconds={rule?.escalate_after_s ?? 900} min={0} />}
        <label className="wide row"><input type="checkbox" name="job" checked={job} onChange={(e) => setJob(e.target.checked)} />{t.createsJob}</label>
        {job && <>
          <Field label={t.assignee}><select name="assignee" defaultValue={rule?.assignee_id ?? ""}><option value="">{t.assignLater}</option>{people.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}</select></Field>
          <label className="wide row"><input type="checkbox" name="photo" defaultChecked={rule?.photo_required} />{t.photoRequired}</label>
          <div className="wide stack"><span>{t.checklist}</span>
            {steps.map((step, i) => <div className="row step" key={i}>
              <input aria-label={`${t.nameEn} ${i + 1}`} placeholder={t.stepEn} required dir="ltr" lang="en" maxLength={300} value={step.en} onChange={(e) => setSteps(steps.map((s, x) => (x === i ? { ...s, en: e.target.value } : s)))} />
              <input aria-label={`${t.nameAr} ${i + 1}`} placeholder={t.stepAr} required dir="rtl" lang="ar" maxLength={300} value={step.ar} onChange={(e) => setSteps(steps.map((s, x) => (x === i ? { ...s, ar: e.target.value } : s)))} />
              <button type="button" className="plain" onClick={() => setSteps(steps.filter((_, x) => x !== i))}>{t.removePoint}</button></div>)}
            <div><button type="button" onClick={() => setSteps([...steps, { en: "", ar: "" }])}>{t.addStep}</button></div>
          </div>
        </>}
      </fieldset>
      {rule && <p className="wide soft small">{t.editEndsAlarm}</p>}
      <div className="wide row">
        <button className="primary" disabled={busy}>{rule ? t.save : t.addRule}</button>
        <button type="button" onClick={() => onDone(false)}>{t.cancel}</button>
        {problem}
      </div>
    </form>
  );
}
