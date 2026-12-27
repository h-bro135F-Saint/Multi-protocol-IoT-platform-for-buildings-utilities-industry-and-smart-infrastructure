"use client";

import Link from "next/link";
import { useState } from "react";
import { EarlyWarningChart } from "@/components/early-chart";
import { useSubmit } from "@/components/form";
import { Tabs } from "@/components/place";
import { usePlanningTabs } from "@/components/tabs";
import { Pending, Status } from "@/components/ui";
import { call, useApi } from "@/lib/api";
import { useI18n } from "@/lib/i18n";
import { useMe } from "@/lib/me";
import type { EarlyWarning, EarlyWarnings, MetricSpec } from "@/lib/types";

export default function EarlyPage() {
  const { t } = useI18n();
  const e = t.early;
  const tabs = usePlanningTabs();
  const [ended, setEnded] = useState(false);
  const list = useApi<EarlyWarnings>(`early-warnings?ended=${ended}`, ["notification", "work_order"]);
  const metrics = useApi<Record<string, MetricSpec>>("metrics");
  const me = useMe();
  const act = !!me && ["admin", "manager", "operator"].includes(me.role);
  return (
    <>
      <div className="stack"><h1>{e.title}</h1><Tabs links={tabs} current="/early" /></div>
      <p className="soft">{e.hint}</p>
      <div className="row">{[false, true].map((x) => <button key={String(x)} aria-pressed={x === ended} onClick={() => setEnded(x)}>{x ? e.ended : e.now}</button>)}</div>
      {!list.data || !metrics.data ? <Pending error={list.error ?? metrics.error} /> : (
        <>
          {!list.data.items.length && <p className="panel">{ended ? e.noneEnded : list.data.ready ? e.none : e.learning}</p>}
          {list.data.items.map((w) => <Warning key={w.id} warning={w} spec={metrics.data![w.metric]!} act={act} onDone={list.reload} />)}
          {!ended && list.data.watched > 0 && <p className="soft small">{e.watching(list.data.ready, list.data.watched)}</p>}
        </>
      )}
    </>
  );
}

function Warning({ warning: w, spec, act, onDone }: { warning: EarlyWarning; spec: MetricSpec; act: boolean; onDone: () => Promise<void> }) {
  const { t, lang, pick, number, date, day } = useI18n();
  const e = t.early;
  const [open, setOpen] = useState(false);
  const { busy, problem, run } = useSubmit(async () => {});
  // A meter is judged by what it counts in an hour.
  const unit = spec.kind === "counter" && w.kind !== "stuck" ? e.perHour(spec.unit) : spec.unit;
  const show = (v: number) => `${number(v)}${unit === "%" ? "%" : unit && `\u00a0${unit}`}`;
  const soon = !!w.reaches_at && Date.parse(w.reaches_at) - Date.now() < 14 * 86_400_000;
  const answer = (a: "no_fault" | "normal_now") => run(async () => { await call(`early-warnings/${w.id}/answer`, { answer: a }); await onDone(); });
  return (
    <section className="panel stack">
      <div>
        <h2>{e.says[w.kind][w.rising ? "up" : "down"](spec[lang])}{w.channel && <span className="soft"> ({t.channel(w.channel)})</span>}</h2>
        <p className="row small soft"><Link href={`/devices/${w.device_id}`}>{pick(w, "device")}</Link>{w.asset_id && <Link href={`/assets/${w.asset_id}`}>{pick(w, "asset")}</Link>}
          <span>{e.since(w.kind === "trend" ? date(w.since, w.timezone) : day(w.since, w.timezone))}</span>
          {w.ended_at && <span>{e.endedOn(day(w.ended_at, w.timezone))}</span>}</p>
      </div>
      {w.kind === "trend" ? (
        <dl className="facts num">
          <div><dt>{e.nowAt}</dt><dd><bdi>{show(w.value)}</bdi></dd></div>
          <div><dt>{e.change}</dt><dd><bdi dir="ltr">{w.per_day! > 0 ? "+" : "−"}{show(Math.abs(w.per_day!))}</bdi></dd></div>
          <div><dt>{e.reaches(show(w.limit_value!))}</dt><dd>{soon && !w.ended_at ? <Status tone="warning"><bdi>{date(w.reaches_at!, w.timezone)}</bdi></Status> : <bdi>{date(w.reaches_at!, w.timezone)}</bdi>}</dd></div>
          <div><dt>{e.likely}</dt><dd>{w.latest_at ? e.between(date(w.soonest_at!, w.timezone), date(w.latest_at, w.timezone)) : e.notBefore(date(w.soonest_at!, w.timezone))}</dd></div>
        </dl>
      ) : (
        <dl className="facts num">
          <div><dt>{w.whole_day ? e.dayAverage : w.ended_at ? e.lastAt : e.nowAt}</dt><dd><bdi>{w.kind === "stuck" && spec.kind === "counter" ? e.countsNothing : show(w.value)}</bdi></dd></div>
          {w.usual !== null && <div><dt>{w.whole_day ? e.usualAverage : e.usualNow}</dt><dd><bdi>{show(w.usual)}</bdi></dd></div>}
        </dl>
      )}
      {w.answer && <p className="small">{e.answers[w.answer]}{t.comma}{w.answered_name}</p>}
      {w.job_number !== null && <p className="small"><Link href={`/work-orders/${w.work_order_id}`}>{t.workOrder} <bdi>{w.job_number}</bdi></Link></p>}
      <div className="row">
        <button aria-expanded={open} onClick={() => setOpen(!open)}>{open ? e.hideChart : e.showChart}</button>
        {act && !w.ended_at && <>
          {w.job_number === null && <button className="primary" disabled={busy} onClick={() => run(async () => { await call(`early-warnings/${w.id}/work-order`, {}); await onDone(); })}>{t.newJob}</button>}
          <button disabled={busy} title={e.noFaultHint} onClick={() => answer("no_fault")}>{e.noFault}</button>
          {w.kind === "unusual" && <button disabled={busy} title={e.normalHint} onClick={() => answer("normal_now")}>{e.normal}</button>}
        </>}
      </div>
      {act && !w.ended_at && <p className="small soft">{e.noFaultHint}{w.kind === "unusual" && ` ${e.normalHint}`}</p>}
      {problem}
      {open && <EarlyWarningChart warning={w} show={show} />}
    </section>
  );
}
