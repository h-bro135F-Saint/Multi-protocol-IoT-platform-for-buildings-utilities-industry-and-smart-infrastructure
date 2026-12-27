"use client";

import Link from "next/link";
import { use } from "react";
import { Deadline } from "@/components/job";
import { directions, PlaceForm } from "@/components/place";
import { Pending, Severity, Status } from "@/components/ui";
import { useApi } from "@/lib/api";
import { useI18n } from "@/lib/i18n";
import { useMe } from "@/lib/me";
import type { Alarm, Asset, Device, MetricSpec, Site, WorkOrder } from "@/lib/types";

/** Where a scanned label leads: what is on this equipment, how it is doing and what has to be done. */
export default function AssetPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = use(params);
  const { t, pick, reading, time } = useI18n();
  const assets = useApi<Asset[]>("assets");
  const site = useApi<Site[]>("sites").data;
  const devices = useApi<Device[]>("devices", ["telemetry"]);
  const metrics = useApi<Record<string, MetricSpec>>("metrics").data;
  const alarms = useApi<(Alarm & { asset_id: string | null })[]>("alarms?status=open", ["alarm"]).data?.filter((a) => a.asset_id === id);
  const jobs = useApi<WorkOrder[]>("work-orders?status=unfinished", ["alarm", "work_order"]).data?.filter((j) => j.asset_id === id);
  const me = useMe();
  if (!assets.data || !devices.data) return <Pending error={assets.error ?? devices.error} />;
  const asset = assets.data.find((a) => a.id === id);
  if (!asset) return <p className="notice">{t.errors.notFound}</p>;
  const parent = assets.data.find((a) => a.id === asset.parent_id);
  const inside = assets.data.filter((a) => a.parent_id === id);
  const place = site?.find((s) => s.id === asset.site_id);
  return (
    <>
      <div className="row between">
        <div><h1>{pick(asset, "name")}</h1>
          <p className="row soft"><span>{t.assetTypes[asset.asset_type] ?? asset.asset_type}</span>{place && <span>{pick(place, "name")}</span>}{parent && <span>{t.insideOf} <Link href={`/assets/${parent.id}`}>{pick(parent, "name")}</Link></span>}</p></div>
        <Link href={`/assets/labels?asset=${id}`}>{t.label}</Link>
      </div>
      {!!alarms?.length && <section className="panel"><h2>{t.needsAttention}</h2><ul className="plainlist">{alarms.map((a) => (
        <li key={a.id} className="row"><Severity alarm={a} /><span>{pick(a, "rule")}</span><span className="soft small num"><bdi>{time(a.opened_at, a.timezone)}</bdi></span></li>))}</ul></section>}
      <section className="panel"><h2>{t.openJobs}</h2>
        {!jobs?.length ? <p className="soft">{t.noOpenJobs}</p> : <ul className="plainlist">{jobs.map((j) => (
          <li key={j.id} className="row"><Link href={me?.role === "technician" && j.assignee_id === me.id ? `/jobs?id=${j.id}` : `/work-orders/${j.id}`}><bdi>{j.number}</bdi>. {pick(j, "title")}</Link>
            <span className="small">{t.jobStatus[j.status]}</span><span className="soft small">{j.assignee ?? t.noTechnician}</span><Deadline job={j} /></li>))}</ul>}
      </section>
      {devices.data.filter((d) => d.asset_id === id).map((d) => (
        <section className="panel" key={d.id}>
          <div className="row between"><h2><Link href={`/devices/${d.id}`}>{pick(d, "name")}</Link></h2><Status tone={d.online ? "good" : "off"}>{d.online ? t.online : t.offline}</Status></div>
          <dl className="facts num">{d.latest.slice(0, 12).map((l) => <div key={`${l.metric}|${l.channel}`}><dt>{metrics?.[l.metric] ? pick({ m_en: metrics[l.metric].en, m_ar: metrics[l.metric].ar }, "m") : l.metric}{l.channel && `${t.comma}${t.channel(l.channel)}`}</dt>
            <dd><bdi>{l.quality === "good" ? reading(metrics?.[l.metric], l) : t.quality[l.quality]}</bdi></dd></div>)}</dl>
        </section>
      ))}
      <section className="panel"><h2>{t.reports.assetPosition}</h2>
        <p className="row num">{asset.latitude !== null && asset.longitude !== null
          ? <><bdi>{asset.latitude}, {asset.longitude}</bdi><a href={directions(asset.latitude, asset.longitude)} target="_blank" rel="noreferrer">{t.reports.openMap}</a></>
          : <span className="soft">{t.reports.noPosition}</span>}</p>
        {me && ["admin", "manager"].includes(me.role) && <details><summary>{t.edit}</summary><PlaceForm path={`reports/places/assets/${id}`} latitude={asset.latitude} longitude={asset.longitude} onSaved={assets.reload} /></details>}
      </section>
      {inside.length > 0 && <section className="panel"><h2>{t.contains}</h2><ul className="plainlist">{inside.map((a) => <li key={a.id}><Link href={`/assets/${a.id}`}>{pick(a, "name")}</Link></li>)}</ul></section>}
    </>
  );
}
