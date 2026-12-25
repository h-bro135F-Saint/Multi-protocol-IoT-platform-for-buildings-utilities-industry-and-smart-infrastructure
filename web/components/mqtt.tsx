"use client";

import Link from "next/link";
import { useState } from "react";
import { PointsEditor } from "@/components/bacnet";
import { useSubmit } from "@/components/form";
import { Pending, Status } from "@/components/ui";
import { call, useApi } from "@/lib/api";
import type { FoundPoint } from "@/lib/bacnet";
import { useI18n } from "@/lib/i18n";
import type { Device, Login, MetricSpec, MqttState, Shared } from "@/lib/types";

function save(name: string, content: string, type: string) {
  const link = document.createElement("a");
  link.href = URL.createObjectURL(new Blob([content], { type }));
  link.download = name;
  link.click();
  URL.revokeObjectURL(link.href);
}

/** The login of a device, gateway or converter that connects by itself, and what it passes on. */
export function MqttPanel({ device: d, canManage }: { device: Device; canManage: boolean }) {
  const { t, time } = useI18n();
  const state = useApi<MqttState>(`devices/${d.id}/mqtt`, ["telemetry"]);
  const [made, setMade] = useState<Login & { password: string }>();
  const make = useSubmit(async () => {});
  const certificate = useSubmit(async () => {});
  if (!state.data) return <section className="panel"><h2>{t.mqttConnection}</h2><Pending error={state.error} /></section>;
  const login = state.data.login;
  return (
    <section className="panel stack">
      <h2>{t.mqttConnection}</h2>
      <div className="row">
        <Status tone={!login ? "warning" : login.heard_at && d.online ? "good" : "warning"}>
          {!login ? t.mqttSteps.noLogin : !login.heard_at ? t.mqttSteps.never : d.online ? t.mqttSteps.heard : t.mqttSteps.silent}
        </Status>
        {login?.heard_at && <bdi className="num soft small">{time(login.heard_at, d.timezone)}</bdi>}
      </div>
      {login && !login.heard_at && <p>{t.mqttNeverHint}</p>}
      {login && <Settings login={made?.username === login.username ? made : login} receives={d.receives} />}
      {made && made.username === login?.username && <p className="notice">{t.passwordOnce}</p>}
      {canManage && (
        <>
          <details><summary>{login ? t.replaceLogin : t.makeLogin}</summary>
            <div className="stack">
              <p>{login && t.replaceLoginHint} {t.makeLoginHint}</p>
              <div className="row">
                <button disabled={make.busy} onClick={() => make.run(async () => {
                  setMade(await call(`devices/${d.id}/mqtt-login`, {}));
                  await state.reload();
                })}>{login ? t.replaceLogin : t.makeLogin}</button>
                {make.problem}
              </div>
            </div>
          </details>
          {login && (
            <div className="row">
              <button disabled={certificate.busy} onClick={() => certificate.run(async () =>
                save("ca.crt", (await call<{ certificate: string }>("broker-certificate")).certificate, "application/x-pem-file"))}>{t.getCertificate}</button>
              <span className="soft small">{t.certificateHint}</span>
              {certificate.problem}
            </div>
          )}
        </>
      )}
      {d.carries && <Behind device={d} rows={state.data.behind} canManage={canManage} />}
    </section>
  );
}

function Settings({ login: l, receives }: { login: Login & { password?: string }; receives: boolean }) {
  const { t } = useI18n();
  const rows: [string, string | number][] = [[t.host, l.host], [t.port, l.port], [t.userName, l.username],
    ...(l.password ? [[t.password, l.password] as [string, string]] : []), [t.sendTo, l.send_to],
    ...(receives ? [[t.listenTo, l.listen_to] as [string, string]] : [])];
  return <dl className="facts">{rows.map(([name, value]) => <div key={name}><dt>{name}</dt><dd><bdi className="code">{value}</bdi></dd></div>)}</dl>;
}

function Behind({ device: d, rows, canManage }: { device: Device; rows: MqttState["behind"]; canManage: boolean }) {
  const { t, pick, time } = useI18n();
  const devices = useApi<Device[]>("devices", ["telemetry"]);
  return (
    <>
      <h3>{t.behind}</h3>
      {!rows.length ? <p className="soft">{t.behindNone}</p> : (
        <div className="scroll"><table>
          <thead><tr><th>{t.topic}</th><th>{t.model}</th><th>{t.lastMessage}</th><th>{t.onPlatformDevice}</th></tr></thead>
          <tbody>{rows.map((b) => {
            const known = devices.data?.find((x) => x.id === b.device_id);
            const add = new URLSearchParams({ gateway: d.id, topic: b.topic, identifier: (b.address || b.topic).replace(/[^A-Za-z0-9._:-]+/g, "-").slice(0, 64) });
            return (
              <tr key={b.topic}>
                <td><bdi>{b.topic}</bdi>{b.address && <div className="soft small"><bdi>{b.address}</bdi></div>}</td>
                <td><bdi>{b.description}</bdi><div className="soft small"><bdi>{[b.vendor, b.model].filter(Boolean).join(" ")}</bdi></div></td>
                <td className="num"><bdi>{b.seen_at ? time(b.seen_at, d.timezone) : t.never}</bdi></td>
                <td>{known ? <><Link href={`/devices/${known.id}`}>{pick(known, "name")}</Link><div><Status tone={known.online ? "good" : "off"}>{known.online ? t.online : t.offline}</Status></div></>
                  : canManage ? <Link href={`/devices/new?${add}`} aria-label={`${t.addDevice} ${b.topic}`}>{t.addDevice}</Link> : <span className="soft">{t.notRegistered}</span>}</td>
              </tr>
            );
          })}</tbody>
        </table></div>
      )}
    </>
  );
}

/** For equipment behind a gateway or converter: which of the two is silent. */
export function BehindPanel({ device: d, gateway }: { device: Device; gateway?: Device }) {
  const { t, time } = useI18n();
  const blocked = gateway && !gateway.online;
  return (
    <section className="panel stack">
      <h2>{t.mqttConnection}</h2>
      <div className="row">
        {gateway && <Status tone={blocked ? "warning" : "good"}>{blocked ? t.carrierSteps.offline : t.carrierSteps.online}</Status>}
        <Status tone={d.online ? "good" : d.last_seen_at ? "warning" : "off"}>{d.online ? t.carrierSteps.heard : d.last_seen_at ? t.carrierSteps.silent : t.carrierSteps.never}</Status>
        {d.last_seen_at && <bdi className="num soft small">{time(d.last_seen_at, d.timezone)}</bdi>}
      </div>
      {blocked ? <p>{t.gatewayOffHint}</p> : !d.points.length && <p>{t.noMessagePoints}</p>}
      <dl className="facts">
        <div><dt>{t.through}</dt><dd>{gateway && <Link href={`/devices/${gateway.id}`}>{gateway.external_id}</Link>}</dd></div>
        <div><dt>{t.topic}</dt><dd><bdi className="code">{d.topic}</bdi></dd></div>
      </dl>
    </section>
  );
}

/** Chooses the meaning of the values a device sends by itself. */
export function MessagePoints({ device: d, metrics, onSaved }: { device: Device; metrics: Record<string, MetricSpec>; onSaved: () => Promise<void> }) {
  const { t, number } = useI18n();
  const found = useApi<{ points: FoundPoint[]; left_out: number }>(`devices/${d.id}/found-points`);
  return (
    <PointsEditor device={d} metrics={metrics} onSaved={onSaved} found={found.data?.points ?? []} direct>
      <div className="row"><button type="button" onClick={() => void found.reload()}>{t.readMessages}</button></div>
      {found.error && <Pending error={found.error} />}
      {found.data?.points.length === 0 && <p>{t.noValues}</p>}
      {!!found.data?.left_out && <p className="notice small">{t.leftOut(number(found.data.left_out))}</p>}
    </PointsEditor>
  );
}

/** Which readings a converter shows to a building system. */
export function SharesPanel({ device: d, metrics, canManage }: { device: Device; metrics: Record<string, MetricSpec>; canManage: boolean }) {
  const shares = useApi<Shared[]>(`devices/${d.id}/shared-readings`, ["telemetry"]);
  const { t } = useI18n();
  if (!shares.data) return <section className="panel"><h2>{t.shares}</h2><Pending error={shares.error} /></section>;
  return <ShareList device={d} metrics={metrics} canManage={canManage} shares={shares.data} onSaved={shares.reload} />;
}

type Row = Pick<Shared, "source_id" | "metric" | "channel" | "topic">;

function ShareList({ device: d, metrics, canManage, shares, onSaved }: { device: Device; metrics: Record<string, MetricSpec>; canManage: boolean; shares: Shared[]; onSaved: () => Promise<void> }) {
  const { t, lang, pick, time, reading } = useI18n();
  const devices = useApi<Device[]>("devices");
  const [edited, setEdited] = useState<Row[]>();
  const rows: Row[] = edited ?? shares;
  const send = useSubmit(async () => {
    await call(`devices/${d.id}/shared-readings`, { readings: rows.map(({ source_id, metric, channel, topic }) => ({ source_id, metric, channel, topic })) }, "PUT");
    await onSaved();
    setEdited(undefined);
  });
  // The server decides; these are left out because it would refuse them.
  const sources = devices.data?.filter((x) => x.id !== d.id && x.protocol !== "bacnet" && x.latest.length > 0) ?? [];
  const edit = (i: number, change: Partial<Row>) => setEdited(rows.map((r, j) => (j === i ? { ...r, ...change } : r)));
  const label = (metric: string, channel: string) => `${metrics[metric]?.[lang] ?? metric}${channel && `${t.comma}${t.channel(channel)}`}`;
  return (
    <section className="panel stack">
      <h2>{t.shares}</h2>
      <p className="soft">{t.sharesHint}</p>
      <form className="stack" onSubmit={send.onSubmit}>
        {!rows.length ? <p>{t.noShares}</p> : (
          <div className="scroll"><table className="points">
            <thead><tr><th>{t.shareName}</th><th>{t.device}</th><th>{t.reading}</th><th>{t.lastSent}</th>{canManage && <th />}</tr></thead>
            <tbody>{rows.map((r, i) => {
              const source = devices.data?.find((x) => x.id === r.source_id);
              const now = shares.find((s) => s.topic === r.topic && s.source_id === r.source_id && s.metric === r.metric && s.channel === r.channel);
              return (
                <tr key={i}>
                  <td>{canManage ? <input required maxLength={200} dir="ltr" aria-label={t.shareName} value={r.topic} onChange={(e) => edit(i, { topic: e.target.value })} /> : <bdi>{r.topic}</bdi>}</td>
                  <td>{canManage ? (
                    <select required aria-label={t.device} value={r.source_id} onChange={(e) => edit(i, { source_id: e.target.value, metric: "", channel: "" })}>
                      <option value="">{t.chooseDevice}</option>
                      {sources.map((x) => <option key={x.id} value={x.id}>{pick(x, "name")}</option>)}
                    </select>) : source && pick(source, "name")}</td>
                  <td>{canManage ? (
                    <select required aria-label={t.reading} value={r.metric && `${r.metric}/${r.channel}`} onChange={(e) => {
                      const [metric, ...channel] = e.target.value.split("/");
                      edit(i, { metric, channel: channel.join("/") });
                    }}>
                      <option value="">{t.chooseMeasurement}</option>
                      {r.metric && !source?.latest.some((l) => l.metric === r.metric && l.channel === r.channel) && <option value={`${r.metric}/${r.channel}`}>{label(r.metric, r.channel)}</option>}
                      {source?.latest.map((l) => <option key={l.metric + l.channel} value={`${l.metric}/${l.channel}`}>{label(l.metric, l.channel)}</option>)}
                    </select>) : label(r.metric, r.channel)}</td>
                  <td className="num">{now?.sent ? <><bdi>{now.sent.value !== null && reading(metrics[r.metric], { value: now.sent.value, unit: now.sent.unit })}</bdi>
                    {now.sent.state === "bad" && <div><Status tone="warning">{t.sentAsBad}</Status></div>}
                    <div className="soft small"><bdi>{time(now.sent_at!, d.timezone)}</bdi></div></> : <span className="soft">{t.never}</span>}</td>
                  {canManage && <td><button type="button" aria-label={`${t.removePoint} ${r.topic}`} onClick={() => setEdited(rows.filter((_, j) => j !== i))}>{t.removePoint}</button></td>}
                </tr>
              );
            })}</tbody>
          </table></div>
        )}
        {canManage && (
          <div className="row">
            <button type="button" onClick={() => setEdited([...rows, { source_id: "", metric: "", channel: "", topic: "" }])}>{t.addShare}</button>
            <button className="primary" disabled={send.busy || !edited}>{t.saveShares}</button>
            {edited ? <span className="soft">{t.notSaved}</span> : send.done && <span role="status">{t.saved}</span>}
            {send.problem}
          </div>
        )}
      </form>
    </section>
  );
}
