"use client";

import { useState } from "react";
import { Field, text, useSubmit } from "@/components/form";
import { PlaceForm, Tabs, useSite } from "@/components/place";
import { Remove, useReportTabs } from "@/components/tabs";
import { Pending } from "@/components/ui";
import { call, useApi } from "@/lib/api";
import { useI18n } from "@/lib/i18n";
import { useMe } from "@/lib/me";
import type { ReportSettings, Utility } from "@/lib/types";

export default function SettingsPage() {
  const { t, lang, pick, number, calendar } = useI18n();
  const tabs = useReportTabs();
  const { site, error, picker } = useSite();
  const settings = useApi<ReportSettings>(site ? `reports/settings?site_id=${site.id}` : null);
  const me = useMe();
  const manage = !!me && ["admin", "manager"].includes(me.role);
  const save = useSubmit(async () => {});
  const [editing, setEditing] = useState<string>();
  const s = settings.data;
  const act = (path: string, body: unknown, method: string) => save.run(async () => { await call(path, body, method); await settings.reload(); });
  const r = t.reports;
  return (
    <>
      <div className="stack"><h1>{r.settings}</h1><Tabs links={tabs} current="/reports/settings" /></div>
      {picker()}
      {save.problem}
      {!s || !site ? <Pending error={error ?? settings.error} /> : (
        <>
          <section className="panel"><h2>{r.prices}</h2><p className="soft">{r.pricesHint}</p>
            {!s.prices.length ? <p>{r.noPrices}</p> : <ul className="plainlist lines">{s.prices.map((p) => (
              <li key={p.utility + p.valid_from} className="row between"><span><strong>{r.utility[p.utility]}</strong> <bdi className="num">{r.validFrom} {calendar(p.valid_from)}</bdi>
                <span className="num">{t.comma}{r.priceLine(number(p.price, 4), r.unitOf[p.utility])}{p.step_above !== null && `${t.comma}${r.stepLine(number(p.step_above), number(p.step_price!, 4), r.unitOf[p.utility])}`}</span></span>
                {manage && <Remove label={`${t.delete}: ${r.utility[p.utility]} ${calendar(p.valid_from)}`} busy={save.busy} onRemove={() => act(`reports/prices?site_id=${site.id}&utility=${p.utility}&valid_from=${p.valid_from}`, {}, "DELETE")} />}</li>))}</ul>}
            {manage && <PriceForm key={site.id} site={site.id} onSaved={settings.reload} />}
          </section>
          <section className="panel"><h2>{r.meters}</h2><p className="soft">{r.metersHint}</p>
            {!s.meters.length ? <p>{r.noMeters}</p> : <ul className="plainlist">{s.meters.map((m) => (
              <li key={m.id}><label className="tick"><input type="checkbox" checked={m.in_site_total} disabled={!manage || save.busy} onChange={() => act(`reports/meters/${m.id}`, { counts: !m.in_site_total }, "PUT")} />
                <span>{pick(m, "name")}{pick(m, "place") && <span className="soft">{t.comma}{pick(m, "place")}</span>}</span></label></li>))}</ul>}
          </section>
          <section className="panel"><h2>{r.limits}</h2><p className="soft">{r.limitsHint}</p>
            <div className="scroll"><table className="num"><thead><tr><th>{t.reading}</th><th>{r.lowest}</th><th>{r.highest}</th><th>{r.judgedOver}</th><th /></tr></thead>
              <tbody>{s.limits.map((l) => editing === l.metric ? (
                <tr key={l.metric}><td colSpan={5}><LimitForm limit={l} site={site.id} onDone={async (changed) => { if (changed) await settings.reload(); setEditing(undefined); }} /></td></tr>
              ) : (
                <tr key={l.metric}><td>{l[lang]} {l.unit && <bdi className="soft">({l.unit})</bdi>}</td><td>{l.low === null ? "–" : number(l.low)}</td><td>{l.high === null ? "–" : number(l.high)}</td><td>{r.overHours(l.over_h)}</td>
                  <td><span className="row"><span className="soft small">{l.own ? r.own : r.suggested}</span>{manage && <button className="plain small" aria-label={`${t.edit}: ${l[lang]}`} onClick={() => setEditing(l.metric)}>{t.edit}</button>}
                    {manage && l.own && <button className="plain small" disabled={save.busy} onClick={() => act(`reports/limits/${site.id}/${l.metric}`, {}, "DELETE")}>{r.useSuggested}</button>}</span></td></tr>
              ))}</tbody></table></div>
          </section>
          <section className="panel"><h2>{r.position}</h2><p className="soft">{r.positionHint}</p>
            {manage ? <PlaceForm key={site.id} path={`reports/places/sites/${site.id}`} latitude={s.latitude} longitude={s.longitude} onSaved={settings.reload} />
              : <p className="num"><bdi>{s.latitude === null ? r.noPosition : `${s.latitude}, ${s.longitude}`}</bdi></p>}
          </section>
        </>
      )}
    </>
  );
}

function PriceForm({ site, onSaved }: { site: string; onSaved: () => Promise<void> }) {
  const { t } = useI18n();
  const r = t.reports;
  const [utility, setUtility] = useState<Utility>("electricity");
  const [step, setStep] = useState(false);
  const [open, setOpen] = useState(false);
  const { busy, onSubmit, problem } = useSubmit(async (form) => {
    await call("reports/prices", { site_id: site, utility, valid_from: text(form, "from"), price: Number(form.get("price")),
      ...(step ? { step_above: Number(form.get("above")), step_price: Number(form.get("then")) } : {}) }, "PUT");
    await onSaved();
    setOpen(false);
  });
  if (!open) return <button onClick={() => setOpen(true)}>{r.addPrice}</button>;
  const unit = r.unitOf[utility];
  return (
    <form className="form" onSubmit={onSubmit}>
      <Field label={r.utilityLabel}><select value={utility} onChange={(e) => setUtility(e.target.value as Utility)}><option value="electricity">{r.utility.electricity}</option><option value="water">{r.utility.water}</option></select></Field>
      <Field label={r.validFrom}><input type="date" name="from" required dir="ltr" /></Field>
      <Field label={r.price(unit)}><input type="number" name="price" min={0} step="any" required dir="ltr" /></Field>
      <label className="wide row"><input type="checkbox" checked={step} onChange={(e) => setStep(e.target.checked)} />{r.step}</label>
      {step && <><Field label={r.stepAbove(unit)}><input type="number" name="above" min={0.001} step="any" required dir="ltr" /></Field>
        <Field label={r.stepPrice(unit)}><input type="number" name="then" min={0} step="any" required dir="ltr" /></Field></>}
      <div className="wide row"><button className="primary" disabled={busy}>{r.addPrice}</button><button type="button" onClick={() => setOpen(false)}>{t.cancel}</button>{problem}</div>
    </form>
  );
}

function LimitForm({ limit, site, onDone }: { limit: ReportSettings["limits"][number]; site: string; onDone: (changed: boolean) => Promise<void> }) {
  const { t, lang } = useI18n();
  const { busy, onSubmit, problem } = useSubmit(async (form) => {
    const value = (name: string) => (text(form, name) ? Number(text(form, name)) : null);
    await call(`reports/limits/${site}/${limit.metric}`, { low: value("low"), high: value("high") }, "PUT");
    await onDone(true);
  });
  return (
    <form className="form flush" onSubmit={onSubmit}>
      <strong className="wide">{limit[lang]} {limit.unit && <bdi className="soft">({limit.unit})</bdi>}</strong>
      <Field label={t.reports.lowest}><input type="number" step="any" name="low" defaultValue={limit.low ?? ""} dir="ltr" /></Field>
      <Field label={t.reports.highest}><input type="number" step="any" name="high" defaultValue={limit.high ?? ""} dir="ltr" /></Field>
      <div className="wide row"><button className="primary" disabled={busy}>{t.save}</button><button type="button" onClick={() => onDone(false)}>{t.cancel}</button>{problem}</div>
    </form>
  );
}
