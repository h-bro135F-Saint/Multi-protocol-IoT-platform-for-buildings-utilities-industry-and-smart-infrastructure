"use client";

import { useState } from "react";
import { Duration, Field, Names, readDuration, text, useSubmit } from "@/components/form";
import { Pending, Severity } from "@/components/ui";
import { call, useApi } from "@/lib/api";
import { useI18n } from "@/lib/i18n";
import type { Asset, Device, Me, MetricSpec, Rule } from "@/lib/types";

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
    const spec = metrics.data![r.metric!];
    const wait = r.duration_s ? ` ${t.forDuration(t.duration(r.duration_s))}` : "";
    if (isSwitch(spec)) return `${spec[lang]} ${t.is} ${spec.states![r.comparator === "gt" ? "1" : "0"][lang]}${wait}`;
    const show = (value: number) => reading(undefined, { value, unit: spec.unit });
    return `${spec[lang]} ${r.comparator === "lt" ? t.below : t.above} ${show(r.threshold!)}${wait}. ${r.comparator === "lt" ? t.clearsAbove : t.clearsBelow} ${show(r.clear_threshold!)}.`;
  };
  const form = (rule?: Rule) => (
    <RuleForm key={rule?.id ?? "new"} rule={rule} assets={assets.data!} devices={devices.data!} metrics={metrics.data!}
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
              <p className="row small soft"><span>{t.appliesTo} {target(r)}</span><Severity alarm={r} /><span>{r.enabled ? t.on : t.off}</span></p>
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

function RuleForm({ rule, assets, devices, metrics, onDone }: {
  rule?: Rule; assets: Asset[]; devices: Device[]; metrics: Metrics; onDone: (changed: boolean) => Promise<void>;
}) {
  const { t, lang, pick } = useI18n();
  const [kind, setKind] = useState<Rule["kind"]>(rule?.kind ?? "threshold");
  const [target, setTarget] = useState(rule?.asset_id ? `asset:${rule.asset_id}` : rule?.device_id ? `device:${rule.device_id}` : "");
  const [metric, setMetric] = useState(rule?.metric ?? "");
  const [comparator, setComparator] = useState<"lt" | "gt">(rule?.comparator ?? "lt");
  const [limit, setLimit] = useState(rule?.threshold?.toString() ?? "");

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
      duration_s: readDuration(form, "duration"), severity: form.get("severity"), create_work_order: form.get("job") === "on",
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
      <Duration name="duration" label={t.lasting} seconds={rule?.duration_s ?? 300} min={0} hint={kind === "offline" ? t.offlineHint : undefined} />
      <Field label={t.severityLabel}>
        <select name="severity" defaultValue={rule?.severity ?? "warning"}>{(["info", "warning", "critical"] as const).map((s) => <option key={s} value={s}>{t.severity[s]}</option>)}</select>
      </Field>
      <label className="wide row"><input type="checkbox" name="job" defaultChecked={rule?.create_work_order ?? true} />{t.createsJob}</label>
      {rule && <p className="wide soft small">{t.editEndsAlarm}</p>}
      <div className="wide row">
        <button className="primary" disabled={busy}>{rule ? t.save : t.addRule}</button>
        <button type="button" onClick={() => onDone(false)}>{t.cancel}</button>
        {problem}
      </div>
    </form>
  );
}
