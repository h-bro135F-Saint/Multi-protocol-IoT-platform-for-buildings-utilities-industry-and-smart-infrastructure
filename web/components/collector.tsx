"use client";

import { useState } from "react";
import { FindControllers } from "@/components/bacnet";
import { Field, text, useSubmit } from "@/components/form";
import { Pending, Status } from "@/components/ui";
import { call, useApi } from "@/lib/api";
import { isNetwork } from "@/lib/bacnet";
import { useI18n } from "@/lib/i18n";
import type { Collector, Connection, Device, Transport } from "@/lib/types";

const BAUDS = [1200, 2400, 4800, 9600, 19200, 38400, 57600, 115200];

export function CollectorPanel({ device: d, canManage }: { device: Device; canManage: boolean }) {
  const { t, time, date, number } = useI18n();
  const collector = useApi<Collector>(`devices/${d.id}/collector`, ["telemetry"]);
  const [editing, setEditing] = useState<string>();
  const file = useSubmit(async () => {});
  const remove = useSubmit(async () => {});
  if (!collector.data) return <section className="panel"><h2>{t.collector}</h2><Pending error={collector.error} /></section>;
  const { access, connections } = collector.data;
  const online = d.online && !!access?.status_at;

  async function download() {
    const made = await call<object>(`devices/${d.id}/collector/access`, {});
    const link = document.createElement("a");
    link.href = URL.createObjectURL(new Blob([JSON.stringify(made)], { type: "application/json" }));
    link.download = "collector.json";
    link.click();
    URL.revokeObjectURL(link.href);
    await collector.reload();
  }
  const saved = async () => {
    setEditing(undefined);
    await collector.reload();
  };
  const place = (c: Connection) => (isNetwork(c) ? `${c.network}, UDP ${c.port}` : c.transport === "serial" ? `${c.serial_port}, ${c.baud} ${c.parity}${c.stop_bits}` : `${c.host}:${c.port}`);

  return (
    <>
      <section className="panel stack">
        <h2>{t.collector}</h2>
        <p className="soft">{t.collectorHint}</p>
        {!access ? <p>{t.collectorNone}</p> : (
          <>
            <div className="row">
              <Status tone={online ? "good" : "warning"}>{online ? t.collectorSteps.online : t.collectorSteps.offline}</Status>
              {access.status_at && <bdi className="num soft small">{time(access.status_at, d.timezone)}</bdi>}
              {access.status_at && <Status tone={access.settings_applied ? "good" : "off"}>{access.settings_applied ? t.collectorSteps.applied : t.collectorSteps.pending}</Status>}
            </div>
            <dl className="facts">
              <div><dt>{t.oldestWaiting}</dt><dd>{access.oldest_waiting_at ? <bdi>{time(access.oldest_waiting_at, d.timezone)}</bdi> : t.none}</dd></div>
              <div><dt>{t.validUntil}</dt><dd>{access.expires_at ? <bdi>{date(access.expires_at, d.timezone)}</bdi> : t.unknown}</dd></div>
              <div><dt>{t.version}</dt><dd>{access.version ?? t.unknown}</dd></div>
            </dl>
          </>
        )}
        {canManage && (
          <details><summary>{access ? t.replaceFile : t.makeFile}</summary>
            <div className="stack">
              <p>{access && t.replaceFileHint} {t.makeFileHint}</p>
              <div className="row">
                <button disabled={file.busy} onClick={() => file.run(download)}>{access ? t.replaceFile : t.makeFile}</button>
                {file.done && <span role="status">{t.fileMade}</span>}{file.problem}
              </div>
            </div>
          </details>
        )}
      </section>
      <section className="panel stack">
        <h2>{t.siteConnections}</h2>
        {!connections.length ? <p className="soft">{t.noConnectionsYet}</p> : (
          <div className="scroll"><table>
            <thead><tr><th>{t.connectionName}</th><th>{t.transport}</th><th>{t.host}</th><th>{t.deviceCount}</th>{canManage && <th />}</tr></thead>
            <tbody>{connections.map((c) => (
              <tr key={c.id}>
                <td>{c.name}</td><td>{t.transports[c.transport]}</td><td><bdi>{place(c)}</bdi></td><td className="num">{number(c.devices ?? 0)}</td>
                {canManage && <td><span className="row"><button onClick={() => setEditing(c.id)}>{t.editConnection}</button>
                  {!c.devices && <button disabled={remove.busy} onClick={() => remove.run(async () => { await call(`connections/${c.id}`, undefined, "DELETE"); await saved(); })}>{t.delete}</button>}</span></td>}
              </tr>
            ))}</tbody>
          </table></div>
        )}
        {remove.problem}
        {canManage && !editing && connections.filter(isNetwork).map((c) => <FindControllers key={c.id} connection={c} timezone={d.timezone} />)}
        {canManage && (editing
          ? <ConnectionForm key={editing} gateway={d.id} connection={connections.find((c) => c.id === editing)} onSaved={saved} onCancel={() => setEditing(undefined)} />
          : <div><button onClick={() => setEditing("new")}>{t.addConnection}</button></div>)}
      </section>
    </>
  );
}

function ConnectionForm({ gateway, connection: c, onSaved, onCancel }: { gateway: string; connection?: Connection; onSaved: () => Promise<void>; onCancel: () => void }) {
  const { t } = useI18n();
  const [transport, setTransport] = useState<Transport>(c?.transport ?? "tcp");
  const { busy, onSubmit, problem } = useSubmit(async (form) => {
    const body = {
      name: text(form, "name"), transport, timeout_ms: Number(form.get("timeout")),
      ...(transport === "serial"
        ? { serial_port: text(form, "serial_port"), baud: Number(form.get("baud")), parity: text(form, "parity"), stop_bits: Number(form.get("stop_bits")) }
        : transport === "bacnet_ip"
          ? { network: text(form, "network"), port: Number(form.get("port")), own_instance: Number(form.get("own_instance")), bbmd: text(form, "bbmd") || null }
          : { host: text(form, "host"), port: Number(form.get("port")) }),
    };
    await (c ? call(`connections/${c.id}`, body, "PUT") : call(`devices/${gateway}/connections`, body));
    await onSaved();
  });
  return (
    <form className="form" onSubmit={onSubmit}>
      <Field label={t.connectionName}><input name="name" required maxLength={100} defaultValue={c?.name} /></Field>
      <Field label={t.transport}>
        <select value={transport} onChange={(e) => setTransport(e.target.value as Transport)}>
          {(Object.keys(t.transports) as Transport[]).map((k) => <option key={k} value={k}>{t.transports[k]}</option>)}
        </select>
      </Field>
      {transport === "serial" ? (
        <>
          <Field label={t.serialPort}><input name="serial_port" required pattern="/dev/[A-Za-z0-9/_.\-]+|COM[0-9]+" placeholder="/dev/ttyUSB0" defaultValue={c?.serial_port ?? ""} dir="ltr" /></Field>
          <Field label={t.baud}><select name="baud" defaultValue={c?.baud ?? 9600}>{BAUDS.map((b) => <option key={b}>{b}</option>)}</select></Field>
          <Field label={t.parity}><select name="parity" defaultValue={c?.parity ?? "N"}>{(["N", "E", "O"] as const).map((p) => <option key={p} value={p}>{t.parities[p]}</option>)}</select></Field>
          <Field label={t.stopBits}><select name="stop_bits" defaultValue={c?.stop_bits ?? 1}><option>1</option><option>2</option></select></Field>
        </>
      ) : transport === "bacnet_ip" ? (
        <>
          <Field label={t.network} hint={t.networkHint}><input name="network" required maxLength={18} pattern="[0-9.]+/[0-9]+" placeholder="192.168.1.0/24" defaultValue={c?.network ?? ""} dir="ltr" /></Field>
          <Field label={t.port}><input name="port" type="number" required min={1} max={65535} defaultValue={c?.port ?? 47808} dir="ltr" /></Field>
          <Field label={t.ownNumber} hint={t.ownNumberHint}><input name="own_instance" type="number" required min={0} max={4194302} defaultValue={c?.own_instance ?? undefined} dir="ltr" /></Field>
          <Field label={t.bbmd} hint={t.bbmdHint}><input name="bbmd" maxLength={21} pattern="[0-9.]+(:[0-9]+)?" placeholder="192.168.2.10" defaultValue={c?.bbmd ?? ""} dir="ltr" /></Field>
        </>
      ) : (
        <>
          <Field label={t.host}><input name="host" required maxLength={253} placeholder="192.168.1.50" defaultValue={c?.host ?? ""} dir="ltr" /></Field>
          <Field label={t.port}><input name="port" type="number" required min={1} max={65535} defaultValue={c?.port ?? 502} dir="ltr" /></Field>
        </>
      )}
      <Field label={t.answerLimit}><input name="timeout" type="number" required min={100} max={10000} defaultValue={c?.timeout_ms ?? 1000} dir="ltr" /></Field>
      <div className="wide row"><button className="primary" disabled={busy}>{t.save}</button><button type="button" disabled={busy} onClick={onCancel}>{t.cancel}</button>{problem}</div>
    </form>
  );
}
