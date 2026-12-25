"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { useSubmit } from "@/components/form";
import { Status } from "@/components/ui";
import { call, useApi } from "@/lib/api";
import { conversion, onNetwork, type FoundDevice, type FoundPoint, type Point, type Scan } from "@/lib/bacnet";
import { useI18n } from "@/lib/i18n";
import type { Asset, Connection, Device, MetricSpec } from "@/lib/types";

/** The newest search of one kind. The collector does the work, so the answer comes after a while. */
function useScan<R>(connection: string, instance?: number) {
  const path = `connections/${connection}/scans`;
  const { data, reload } = useApi<Scan<R>[]>(instance === undefined ? path : `${path}?instance=${instance}`, ["telemetry"]);
  const start = useSubmit(async () => {});
  const scan = data?.[0];
  const running = scan?.status === "pending";
  useEffect(() => {
    if (!running) return;
    const timer = setInterval(() => void reload(), 2000);
    return () => clearInterval(timer);
  }, [running, reload]);
  return { scan, running, busy: start.busy || running, problem: start.problem, start: () => start.run(async () => {
    await call(path, instance === undefined ? {} : { instance });
    await reload();
  }) };
}

function ScanProblem({ scan }: { scan?: Scan<unknown> }) {
  const { t } = useI18n();
  if (scan?.status !== "failed") return null;
  return <p role="alert"><Status tone="warning">{t.testFailed}</Status> {t.bacnetProblems[scan.error!] ?? t.readProblems[scan.error!] ?? scan.error} {scan.detail && <bdi className="soft small">{scan.detail}</bdi>}</p>;
}

export function FindControllers({ connection: c, timezone }: { connection: Connection; timezone: string }) {
  const { t, pick, number, time } = useI18n();
  const devices = useApi<Device[]>("devices");
  const { scan, running, busy, problem, start } = useScan<{ devices: FoundDevice[] }>(c.id);
  const found = scan?.status === "done" ? scan.result!.devices : undefined;
  return (
    <div className="stack">
      <h3>{t.controllersOn(c.name)}</h3>
      <div className="row">
        <button disabled={busy} onClick={start}>{t.findControllers}</button>
        {running && <span role="status">{t.searching}</span>}
        {found && <span className="soft small">{t.searchedAt} <bdi className="num">{time(scan!.finished_at!, timezone)}</bdi></span>}
        {problem}
      </div>
      <ScanProblem scan={scan} />
      {found && (found.length === 0 ? <p>{t.noControllers}</p> : (
        <div className="scroll"><table>
          <thead><tr><th>{t.deviceNumber}</th><th>{t.controllerName}</th><th>{t.model}</th><th>{t.host}</th><th>{t.onPlatformDevice}</th></tr></thead>
          <tbody>{found.map((f) => {
            const known = devices.data && onNetwork(devices.data, c.id, f.instance);
            const twice = found.filter((o) => o.instance === f.instance).length > 1;
            return (
              <tr key={`${f.instance}/${f.address}`}>
                <td className="num">{f.instance}</td>
                <td>{f.name ? <bdi>{f.name}</bdi> : <span className="soft">{f.error ? t.readProblems[f.error] ?? f.error : t.unknown}</span>}</td>
                <td><bdi>{[f.vendor, f.model, f.firmware].filter(Boolean).join(", ")}</bdi></td>
                <td><bdi className="num">{f.address}</bdi></td>
                <td>{twice ? <Status tone="warning">{t.sameNumber}</Status> : known ? <Link href={`/devices/${known.id}`}>{pick(known, "name")}</Link>
                  : <Link href={`/devices/new?connection=${c.id}&instance=${f.instance}`} aria-label={`${t.addDevice} ${number(f.instance)}`}>{t.addDevice}</Link>}</td>
              </tr>
            );
          })}</tbody>
        </table></div>
      ))}
    </div>
  );
}

const round = (value: number) => Number(value.toPrecision(7));

/** Chooses which of a BACnet controller's points are read. */
export function PointsPanel({ device: d, metrics, onSaved }: { device: Device; metrics: Record<string, MetricSpec>; onSaved: () => Promise<void> }) {
  const { t, number } = useI18n();
  const { scan, running, busy, problem, start } = useScan<{ points: FoundPoint[]; left_out: number }>(d.wire!.connection_id, d.wire!.address);
  return (
    <PointsEditor device={d} metrics={metrics} onSaved={onSaved} found={scan?.status === "done" ? scan.result!.points : []}>
      <div className="row">
        <button disabled={busy} onClick={start}>{t.findPoints}</button>
        {running && <span role="status">{t.searching}</span>}
        {problem}
      </div>
      <ScanProblem scan={scan} />
      {scan?.status === "done" && scan.result!.left_out > 0 && <p className="notice small">{t.leftOut(number(scan.result!.left_out))}</p>}
    </PointsEditor>
  );
}

/** What each value of a device measures. `direct` is for values that the device sends by itself. */
export function PointsEditor({ device: d, metrics, onSaved, found, direct = false, children }: {
  device: Device; metrics: Record<string, MetricSpec>; onSaved: () => Promise<void>; found: FoundPoint[]; direct?: boolean; children: React.ReactNode;
}) {
  const { t, lang, pick, number, reading } = useI18n();
  const assets = useApi<Asset[]>("assets");
  const [rows, setRows] = useState<Point[]>(d.points);
  const [changed, setChanged] = useState(false);
  const save = useSubmit(async () => {
    await call(`devices/${d.id}/points`, { points: rows }, "PUT");
    setChanged(false);
    await onSaved();
  });
  const source = (ref: string) => found.find((f) => f.ref === ref);
  const edit = (i: number, change: Partial<Point>) => {
    setRows(rows.map((r, j) => (j === i ? { ...r, ...change } : r)));
    setChanged(true);
  };
  const choose = (i: number, metric: string) => {
    const from = source(rows[i].ref);
    const how = from && conversion(from.unit, metrics[metric]);
    edit(i, { metric, ...(how ? { scale: round(how.scale), offset: round(how.offset) } : {}) });
  };
  const names = Object.entries(metrics).sort(([, a], [, b]) => a[lang].localeCompare(b[lang], lang));
  const free = found.filter((f) => !rows.some((r) => r.ref === f.ref));

  return (
    <section className="panel stack">
      <h2>{t.points}</h2>
      <p className="soft">{direct ? t.valuesHint : t.pointsHint}</p>
      <form className="stack" onSubmit={save.onSubmit}>
        {!rows.length ? <p>{direct ? t.noMessagePoints : t.noPoints}</p> : (
          <div className="scroll"><table className="points">
            <thead><tr><th>{t.point}</th><th>{t.measures}</th><th>{t.partName}</th><th>{t.factor}</th><th>{t.offset}</th><th>{t.asset}</th><th>{t.result}</th><th /></tr></thead>
            <tbody>{rows.map((r, i) => {
              const from = source(r.ref), spec = metrics[r.metric];
              const odd = from && spec && (from.unit || !direct) && !conversion(from.unit, spec);
              const value = from?.value === null || from?.value === undefined ? null : from.value * r.scale + r.offset;
              return (
                <tr key={r.ref}>
                  <td><bdi>{r.label || r.ref}</bdi><Ref of={r.ref} name={r.label} /></td>
                  <td><select required aria-label={t.measures} value={r.metric} onChange={(e) => choose(i, e.target.value)}>
                    <option value="">{t.chooseMeasurement}</option>
                    {names.map(([key, m]) => <option key={key} value={key}>{m[lang]}{m.unit && ` (${m.unit})`}</option>)}
                  </select></td>
                  <td><input aria-label={t.partName} maxLength={40} value={r.channel} onChange={(e) => edit(i, { channel: e.target.value })} /></td>
                  <td><Factor label={t.factor} value={r.scale} onChange={(scale) => edit(i, { scale })} /></td>
                  <td><Factor label={t.offset} value={r.offset} onChange={(offset) => edit(i, { offset })} /></td>
                  <td><select aria-label={t.asset} value={r.asset_id ?? ""} onChange={(e) => edit(i, { asset_id: e.target.value || null })}>
                    <option value="">{t.sameAsDevice}</option>
                    {assets.data?.filter((a) => a.site_id === d.site_id).map((a) => <option key={a.id} value={a.id}>{pick(a, "name")}</option>)}
                  </select></td>
                  <td className="num">{value !== null && spec && <bdi>{reading(spec, { value, unit: spec.unit })}</bdi>}
                    {odd && <div><Status tone="warning">{t.checkFactor(from.unit || t.noUnit)}</Status></div>}
                    {found.length > 0 && !from && <div><Status tone="warning">{direct ? t.valueGone : t.pointGone}</Status></div>}</td>
                  <td><button type="button" aria-label={`${t.removePoint} ${r.label || r.ref}`} onClick={() => { setRows(rows.filter((_, j) => j !== i)); setChanged(true); }}>{t.removePoint}</button></td>
                </tr>
              );
            })}</tbody>
          </table></div>
        )}
        <div className="row">
          <button className="primary" disabled={save.busy || !changed}>{t.savePoints}</button>
          {changed ? <span className="soft">{t.notSaved}</span> : save.done && <span role="status">{t.saved}</span>}
          {save.problem}
        </div>
      </form>
      {children}
      {free.length > 0 && (
        <div className="scroll"><table>
          <thead><tr><th>{t.point}</th><th>{t.description}</th><th>{direct ? t.valueInMessage : t.valueInController}</th><th /></tr></thead>
          <tbody>{free.map((f) => (
            <tr key={f.ref}>
              <td><bdi>{f.name || f.ref}</bdi><Ref of={f.ref} name={f.name} /></td>
              <td><bdi>{f.description}</bdi></td>
              <td className="num">{f.fault ? <Status tone="warning">{t.quality.sensor_fault}</Status> : f.value !== null && <bdi>{number(f.value)} {f.unit !== "no-units" && f.unit}</bdi>}</td>
              <td><button aria-label={`${t.usePoint} ${f.name || f.ref}`} onClick={() => {
                setRows([...rows, { ref: f.ref, label: f.name, metric: f.suggest ?? "", channel: "", scale: 1, offset: 0, asset_id: null }]);
                setChanged(true);
              }}>{t.usePoint}</button></td>
            </tr>
          ))}</tbody>
        </table></div>
      )}
    </section>
  );
}

/** Where a value is found, unless its name already says so. */
function Ref({ of, name }: { of: string; name: string }) {
  const place = of.replace(/^\|/, "").replace("|", " ");
  return place === name ? null : <div className="soft small"><bdi>{place}</bdi></div>;
}

/** Keeps what is being typed, such as "-" or "0.", until it is a number. */
function Factor({ label, value, onChange }: { label: string; value: number; onChange: (value: number) => void }) {
  const [typed, setTyped] = useState(String(value));
  useEffect(() => setTyped((now) => (Number(now) === value && now.trim() ? now : String(value))), [value]);
  return <input type="number" step="any" required dir="ltr" aria-label={label} value={typed} onChange={(e) => {
    setTyped(e.target.value);
    if (e.target.value.trim() && Number.isFinite(Number(e.target.value))) onChange(Number(e.target.value));
  }} />;
}
