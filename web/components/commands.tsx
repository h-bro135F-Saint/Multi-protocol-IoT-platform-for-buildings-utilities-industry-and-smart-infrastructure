"use client";

import { useState } from "react";
import { Duration, Field, readDuration, text, useSubmit } from "@/components/form";
import { Pending, Status } from "@/components/ui";
import { call, useApi } from "@/lib/api";
import { useI18n } from "@/lib/i18n";
import type { Command, Device, Me, MetricSpec } from "@/lib/types";

const TONES = { pending: "off", sent: "off", acknowledged: "good", failed: "critical", expired: "warning" } as const;
type Draft = { kind: string; channel: string; value: number; reason: string; expires_in_s: number };

export function CommandPanel({ device: d, metrics, role, onChange }: {
  device: Device; metrics: Record<string, MetricSpec>; role: Me["role"]; onChange: () => Promise<void>;
}) {
  const { t, lang, time, reading } = useI18n();
  const history = useApi<Command[]>(`devices/${d.id}/commands`, ["telemetry"]);
  const [kind, setKind] = useState(d.commands[0].kind);
  const [draft, setDraft] = useState<Draft>();
  const control = useSubmit(async () => {});
  const send = useSubmit(async () => {});

  const spec = d.commands.find((c) => c.kind === kind)!;
  const show = (metric: string, value: number) => reading(metrics[metric], { value, unit: metrics[metric].unit });
  const title = (metric: string, channel: string) => `${metrics[metric][lang]}${channel && `${t.comma}${t.channel(channel)}`}`;
  const now = draft && d.latest.find((l) => l.metric === spec.metric && l.channel === draft.channel && l.value !== null);
  const canSend = ["admin", "manager", "operator"].includes(role);
  const switchControl = (enabled: boolean) => control.run(async () => {
    await call(`devices/${d.id}/control`, { enabled }, "PUT");
    setDraft(undefined);
    await onChange();
  });

  return (
    <section className="panel stack">
      <div className="row between">
        <h2>{t.control}</h2>
        {role === "admin" && <button disabled={control.busy} onClick={() => switchControl(!d.control_enabled)}>{d.control_enabled ? t.controlStop : t.controlOn}</button>}
      </div>
      {control.problem}
      {!d.control_enabled ? <p>{t.controlOff} {role === "admin" && t.controlOffHint}</p> : canSend && (draft ? (
        <div className="notice stack">
          <p><strong>{t.confirmCommand(title(spec.metric, draft.channel), show(spec.metric, draft.value))}</strong> {now && t.valueNow(show(spec.metric, now.value!))}</p>
          <p className="row">
            <button className="primary" disabled={send.busy} onClick={() => send.run(async () => {
              await call(`devices/${d.id}/commands`, draft);
              setDraft(undefined);
              await history.reload();
            })}>{t.sendCommand}</button>
            <button disabled={send.busy} onClick={() => setDraft(undefined)}>{t.cancel}</button>
          </p>
          {send.problem}
        </div>
      ) : (
        <form className="form" onSubmit={(event) => {
          event.preventDefault();
          const form = new FormData(event.currentTarget);
          setDraft({ kind, channel: text(form, "channel"), value: Number(form.get("value")), reason: text(form, "reason"), expires_in_s: readDuration(form, "expires") });
        }}>
          <Field label={t.command}>
            <select value={kind} onChange={(e) => setKind(e.target.value)}>{d.commands.map((c) => <option key={c.kind} value={c.kind}>{metrics[c.metric][lang]}</option>)}</select>
          </Field>
          {spec.channels && <Field label={t.output}><select name="channel">{spec.channels.map((c) => <option key={c} value={c}>{t.channel(c)}</option>)}</select></Field>}
          <Field key={kind} label={`${t.newValue}${metrics[spec.metric].unit && ` (${metrics[spec.metric].unit})`}`}
            hint={spec.options ? undefined : t.valueRange(show(spec.metric, spec.min!), show(spec.metric, spec.max!))}>
            {spec.options ? <select name="value">{spec.options.map((v) => <option key={v} value={v}>{show(spec.metric, v)}</option>)}</select>
              : <input name="value" type="number" required min={spec.min!} max={spec.max!} step={spec.step!} dir="ltr" />}
          </Field>
          <Field label={t.reason}><input name="reason" required minLength={3} maxLength={500} /></Field>
          <Duration name="expires" label={t.giveUpAfter} seconds={3600} min={1} hint={t.classHint} />
          <div className="wide"><button className="primary">{t.review}</button></div>
        </form>
      ))}
      <h3>{t.commandHistory}</h3>
      {!history.data ? <Pending error={history.error} /> : !history.data.length ? <p className="soft">{t.noCommands}</p> : (
        <div className="scroll"><table>
          <thead><tr>{[t.command, t.status, t.deviceReports, t.requested, t.reason].map((h) => <th key={h}>{h}</th>)}</tr></thead>
          <tbody>{history.data.map((c) => (
            <tr key={c.id}>
              <td>{title(c.metric, c.channel)}: <bdi className="num">{show(c.metric, c.value)}</bdi></td>
              <td><Status tone={TONES[c.status]}>{t.commandStatus[c.status]}</Status>{c.error && <div className="soft small">{t.commandErrors[c.error]}</div>}</td>
              <td className="num">{c.reported_value !== null && <bdi>{show(c.metric, c.reported_value)}</bdi>}</td>
              <td className="num"><bdi>{time(c.created_at, d.timezone)}</bdi><div className="soft small">{c.requested_by}</div></td>
              <td>{c.reason}</td>
            </tr>
          ))}</tbody>
        </table></div>
      )}
    </section>
  );
}
