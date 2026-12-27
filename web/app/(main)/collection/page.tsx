"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { Field, useSubmit } from "@/components/form";
import { Tabs, useSite } from "@/components/place";
import { usePlanningTabs } from "@/components/tabs";
import { Pending } from "@/components/ui";
import { call, useApi } from "@/lib/api";
import { useI18n } from "@/lib/i18n";
import { useMe } from "@/lib/me";
import type { Bin, Collection, Route } from "@/lib/types";

export default function CollectionPage() {
  const { t, pick, number, day } = useI18n();
  const p = t.planning;
  const tabs = usePlanningTabs();
  const { site, error, picker } = useSite();
  const state = useApi<Collection>(site ? `collection?site_id=${site.id}` : null, ["telemetry", "work_order"]);
  const people = useApi<{ id: string; name: string }[]>("technicians").data ?? [];
  const me = useMe();
  const works = !!me && ["admin", "manager", "operator"].includes(me.role);
  const [chosen, setChosen] = useState<string[]>([]);
  const [from, setFrom] = useState("70");
  const [vehicle, setVehicle] = useState("");
  const [route, setRoute] = useState<Route>();
  const [job, setJob] = useState<string>();
  const act = useSubmit(async () => {});
  // Another choice makes the earlier round wrong, so it is taken away.
  useEffect(() => setRoute(undefined), [chosen, vehicle]);
  useEffect(() => { setChosen([]); setVehicle(""); }, [site?.id]);
  const bins = state.data?.bins ?? [];
  const zone = state.data?.site.timezone ?? "UTC";
  const flip = (id: string) => setChosen(chosen.includes(id) ? chosen.filter((x) => x !== id) : [...chosen, id]);
  const plan = () => act.run(async () => { setJob(undefined); setRoute(await call<Route>("collection/route", { site_id: site!.id, asset_ids: chosen, vehicle_id: vehicle || null })); });
  const send = useSubmit(async (form) => {
    const made = await call<{ id: string }>("collection/jobs", { site_id: site!.id, asset_ids: route!.asset_ids, assignee_id: form.get("assignee") || null, priority: form.get("priority"), photo_required: form.get("photo") === "on" });
    setJob(made.id);
    setChosen([]);
    await state.reload();
  });
  const order = (id: string) => (route ? route.asset_ids.indexOf(id) + 1 : 0);
  return (
    <>
      <div className="stack"><h1>{p.rounds}</h1><Tabs links={tabs} current="/collection" /></div>
      <p className="soft">{p.roundsHint}</p>
      {picker()}
      {!state.data ? <Pending error={error ?? state.error} /> : !bins.length ? <p className="panel">{p.noBins}</p> : (
        <>
          {job && <p className="notice row" role="status">{p.made} <Link href={`/work-orders/${job}`}>{p.openJob}</Link></p>}
          <div className="two">
            <section className="panel stack">
              <BinMap data={state.data} chosen={chosen} route={route} onChoose={works ? flip : undefined} />
            </section>
            <section className="panel stack">
              {works && <div className="form flush">
                <Field label={p.atLeast}><span className="pair"><select value={from} onChange={(e) => setFrom(e.target.value)} dir="ltr">{[50, 60, 70, 80, 90].map((x) => <option key={x} value={x}>{x}%</option>)}</select>
                  <button type="button" onClick={() => setChosen(bins.filter((b) => !b.job && (b.fill ?? 0) >= Number(from)).map((b) => b.asset_id))}>{p.choose}</button></span></Field>
                <Field label={p.startFrom}><select value={vehicle} onChange={(e) => setVehicle(e.target.value)}><option value="">{p.siteItself}</option>{state.data.vehicles.map((v) => <option key={v.id} value={v.id}>{pick(v, "name")}</option>)}</select></Field>
              </div>}
              <ul className="plainlist lines num">{bins.map((b) => (
                <li key={b.asset_id} className="row between">
                  <label className="tick"><input type="checkbox" disabled={!works || !!b.job} checked={chosen.includes(b.asset_id)} onChange={() => flip(b.asset_id)} />
                    <span>{order(b.asset_id) > 0 && <strong><bdi>{order(b.asset_id)}.</bdi> </strong>}{pick(b, "name")}
                      <span className="soft small block">{b.job ? <Link href={`/work-orders/${b.job.id}`}>{p.onRound(b.job.number)}</Link> : b.full_at ? <>{p.fullAround} <bdi>{day(b.full_at, zone)}</bdi></> : b.emptied_at ? <>{p.emptiedAt} <bdi>{day(b.emptied_at, zone)}</bdi></> : null}
                        {b.latitude === null && <> <Link href={`/assets/${b.asset_id}`}>{t.reports.noPosition}</Link></>}</span></span></label>
                  <span className={b.fresh ? "" : "soft"}><Level fill={b.fill} />{b.weight !== null && <span className="soft small"> <bdi>{number(b.weight, 0)} kg</bdi></span>}{!b.fresh && <span className="small block">{p.old}</span>}</span>
                </li>))}</ul>
              {works && <div className="row"><button className="primary" disabled={!chosen.length || act.busy} onClick={plan}>{p.plan}</button><span className="soft">{p.chosen(chosen.length)}</span>{act.problem}</div>}
            </section>
          </div>
          {route && (
            <section className="panel"><h2>{p.makeRound}</h2>
              <p className="num">{p.stops(route.asset_ids.length)}{t.comma}{p.length}: <bdi>{number(route.kilometres, 1)} km</bdi></p>
              {route.without_place.length > 0 && <p className="soft">{p.withoutPlace}</p>}
              <form className="form" onSubmit={send.onSubmit}>
                <Field label={t.assignee}><select name="assignee"><option value="">{t.assignLater}</option>{people.map((x) => <option key={x.id} value={x.id}>{x.name}</option>)}</select></Field>
                <Field label={t.priorityLabel}><select name="priority" defaultValue="medium">{(["low", "medium", "high"] as const).map((x) => <option key={x} value={x}>{t.priority[x]}</option>)}</select></Field>
                <label className="wide row"><input type="checkbox" name="photo" />{t.photoRequired}</label>
                <div className="wide row"><button className="primary" disabled={send.busy}>{p.makeRound}</button>{send.problem}</div>
              </form>
            </section>
          )}
        </>
      )}
    </>
  );
}

function Level({ fill }: { fill: number | null }) {
  const { t, number } = useI18n();
  return fill === null ? <span>{t.noReading}</span> : <span className="row tight level"><span className="vessel small-vessel" aria-hidden><i style={{ height: `${fill}%` }} /></span><b><bdi>{number(fill, 0)}%</bdi></b></span>;
}

const W = 480, H = 360, EDGE = 44;

/** Where the bins are to each other. It is drawn here, so no map service learns where they stand. */
function BinMap({ data, chosen, route, onChoose }: { data: Collection; chosen: string[]; route?: Route; onChoose?: (id: string) => void }) {
  const { t, pick, number } = useI18n();
  const p = t.planning;
  const placed = data.bins.filter((b): b is Bin & { latitude: number; longitude: number } => b.latitude !== null && b.longitude !== null);
  const begin = route?.start ?? (data.site.latitude !== null && data.site.longitude !== null ? [data.site.latitude, data.site.longitude] as [number, number] : null);
  const points: [number, number][] = [...placed.map((b): [number, number] => [b.latitude, b.longitude]), ...(begin ? [begin] : [])];
  if (!points.length) return <p className="soft">{t.reports.noPosition}</p>;
  const mid = (i: 0 | 1) => (Math.min(...points.map((x) => x[i])) + Math.max(...points.map((x) => x[i]))) / 2;
  const [lat, lon, narrow] = [mid(0), mid(1), Math.cos((mid(0) * Math.PI) / 180)];
  const span = (i: 0 | 1) => Math.max(...points.map((x) => x[i])) - Math.min(...points.map((x) => x[i]));
  const scale = Math.min((W - 2 * EDGE) / Math.max(span(1) * narrow, 0.002), (H - 2 * EDGE) / Math.max(span(0), 0.002));
  const at = ([a, o]: [number, number]) => ({ x: W / 2 + (o - lon) * narrow * scale, y: H / 2 - (a - lat) * scale });
  const line = route && [...(begin ? [begin] : []), ...route.asset_ids.flatMap((id) => { const b = placed.find((x) => x.asset_id === id); return b ? [[b.latitude, b.longitude] as [number, number]] : []; })].map(at);
  // A round length for the scale bar, about a quarter of the width.
  const metres = 111_320 / scale * (W / 4), power = 10 ** Math.floor(Math.log10(metres)), round = [5, 2, 1].find((x) => x * power <= metres)! * power;
  return (
    <svg className="map" viewBox={`0 0 ${W} ${H}`} role="group" aria-label={p.map} direction="ltr">
      {line && <polyline points={line.map((q) => `${q.x},${q.y}`).join(" ")} fill="none" stroke="var(--petrol)" strokeWidth="2.5" strokeLinejoin="round" />}
      {placed.map((b) => {
        const stop = route ? route.asset_ids.indexOf(b.asset_id) + 1 : 0, on = chosen.includes(b.asset_id), q = at([b.latitude, b.longitude]);
        const can = onChoose && !b.job;
        return (
          <g key={b.asset_id} transform={`translate(${q.x} ${q.y})`} onClick={can ? () => onChoose(b.asset_id) : undefined} style={{ cursor: can ? "pointer" : undefined }}>
            <title>{`${pick(b, "name")}: ${b.fill === null ? t.noReading : `${number(b.fill, 0)}%`}`}</title>
            <circle r="20" fill="transparent" />
            <circle r="14" fill={on ? "var(--petrol)" : "var(--panel)"} stroke="var(--petrol)" strokeWidth="2" />
            {stop > 0 ? <text y="5" textAnchor="middle" className="mark on">{stop}</text> : !on && b.fill !== null && <text y="4" textAnchor="middle" className="mark tiny">{number(b.fill, 0)}</text>}
            <text y="30" textAnchor="middle" className="mark">{pick(b, "name")}</text>
          </g>
        );
      })}
      {begin && <g transform={`translate(${at(begin).x} ${at(begin).y})`}><rect x="-7" y="-7" width="14" height="14" rx="2" fill="var(--ink)" stroke="var(--panel)" strokeWidth="2" /><text y="-13" textAnchor="middle" className="mark">{p.start}</text></g>}
      <g transform={`translate(12 ${H - 12})`}><path d={`M0 -5V0H${(round * scale) / 111_320}V-5`} fill="none" stroke="var(--ink-soft)" strokeWidth="1.5" /><text x="4" y="-6" className="mark">{round >= 1000 ? `${round / 1000} km` : `${round} m`}</text></g>
    </svg>
  );
}
