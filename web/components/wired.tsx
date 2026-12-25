"use client";

import { Field, text, useSubmit } from "@/components/form";
import { Pending, Status } from "@/components/ui";
import { call, useApi } from "@/lib/api";
import { useI18n } from "@/lib/i18n";
import type { Check, Device, MetricSpec, Wire } from "@/lib/types";

/** Where the chain from meter to platform is broken, if it is: collector, then the meter itself. */
export function WirePanel({ device: d, link: m, gateway }: { device: Device; link: Wire; gateway?: Device }) {
  const { t, number, time } = useI18n();
  const bacnet = m.transport === "bacnet_ip";
  // Some points are missing, but the controller itself answers.
  const partly = m.problem_code === "missing_points";
  const unmapped = d.mappable && !d.points.length;
  const recent = m.problem_at && (!m.ok_at || m.problem_at >= m.ok_at);
  const failing = recent && !partly;
  const blocked = gateway && !gateway.online;
  const at = (iso: string | null) => iso && <bdi className="num soft small">{time(iso, d.timezone)}</bdi>;
  return (
    <section className="panel stack">
      <h2>{t.siteLink}</h2>
      <div className="row">
        {gateway && <Status tone={blocked ? "warning" : "good"}>{blocked ? t.collectorSteps.offline : t.collectorSteps.online}</Status>}
        {!blocked && <Status tone={failing ? "warning" : m.ok_at ? "good" : "off"}>{failing ? t.readSteps.silent : m.ok_at ? t.readSteps.answers : t.readSteps.never}</Status>}
        {!blocked && at(m.ok_at)}
      </div>
      {blocked ? <p>{t.gatewayOffHint}</p> : unmapped ? <p>{t.noPoints}</p> : recent && (
        <p>{(bacnet && t.bacnetProblems[m.problem_code!]) || (t.readProblems[m.problem_code!] ?? m.problem_code)} {m.problem && <bdi className="soft small">{m.problem}</bdi>} {at(m.problem_at)}</p>
      )}
      <dl className="facts">
        <div><dt>{t.siteConnection}</dt><dd>{m.connection}</dd></div>
        <div><dt>{bacnet ? t.deviceNumber : t.unit}</dt><dd>{m.address}</dd></div>
        <div><dt>{t.responseTime}</dt><dd>{m.response_ms === null ? t.unknown : <bdi>{number(m.response_ms)} ms</bdi>}</dd></div>
        <div><dt>{t.readsFailed}</dt><dd>{t.readsOf(number(m.read_failed), number(m.read_ok + m.read_failed))}</dd></div>
      </dl>
    </section>
  );
}

export function CheckPanel({ device: d, metrics, canTest }: { device: Device; metrics: Record<string, MetricSpec>; canTest: boolean }) {
  const { t, lang, time } = useI18n();
  const checks = useApi<Check[]>(`devices/${d.id}/checks`, ["telemetry"]);
  const start = useSubmit(async () => {});
  if (!checks.data) return <section className="panel"><h2>{t.test}</h2><Pending error={checks.error} /></section>;
  const [last, ...earlier] = checks.data;
  return (
    <section className="panel stack">
      <h2>{t.test}</h2>
      {canTest && (
        <>
          <p className="soft">{d.wire ? t.testHint : t.newestHint}</p>
          <div className="row">
            <button className="primary" disabled={start.busy || last?.status === "pending"} onClick={() => start.run(async () => {
              await call(`devices/${d.id}/checks`, {});
              await checks.reload();
            })}>{d.wire ? t.runTest : t.takeNewest}</button>
            {last?.status === "pending" && <span role="status">{t.testRunning}</span>}
            {start.problem}
          </div>
        </>
      )}
      {!last && !canTest && <p className="soft">{t.notCompared}</p>}
      {last?.status === "failed" && <p role="alert"><Status tone="warning">{t.testFailed}</Status> {(d.wire?.transport === "bacnet_ip" && t.bacnetProblems[last.error!]) || (t.readProblems[last.error!] ?? last.error)} {last.detail && <bdi className="soft small">{last.detail}</bdi>}</p>}
      {last?.status === "done" && <Result key={last.id} check={last} device={d} metrics={metrics} canCompare={canTest && !last.compared_at} onSaved={checks.reload} />}
      {earlier.length > 0 && (
        <details><summary>{t.earlierTests}</summary>
          <div className="scroll"><table>
            <thead><tr><th>{t.time}</th><th>{t.result}</th><th>{t.testedBy}</th><th>{t.note}</th></tr></thead>
            <tbody>{earlier.map((c) => (
              <tr key={c.id}>
                <td className="num"><bdi>{time(c.created_at, d.timezone)}</bdi></td>
                <td>{c.status === "failed" ? <Status tone="warning">{t.testFailed}</Status> : <Status tone={c.compared_at ? "good" : "off"}>{c.compared_at ? t.compared : t.notCompared}</Status>}
                  {c.readings?.filter((r) => r.displayed !== undefined && r.value !== null).map((r) => (
                    <div key={r.name + r.channel} className="soft small">{metrics[r.name][lang]}: <bdi>{r.value} / {r.displayed} {r.unit}</bdi></div>
                  ))}</td>
                <td>{c.compared_by ?? c.requested_by}</td>
                <td>{c.note}</td>
              </tr>
            ))}</tbody>
          </table></div>
        </details>
      )}
    </section>
  );
}

function Result({ check, device: d, metrics, canCompare, onSaved }: {
  check: Check; device: Device; metrics: Record<string, MetricSpec>; canCompare: boolean; onSaved: () => Promise<void>;
}) {
  const { t, lang, number, time, reading } = useI18n();
  const { busy, onSubmit, problem } = useSubmit(async (form) => {
    const displayed = Object.fromEntries(check.readings!.flatMap((_, i) => (text(form, `shown${i}`) ? [[i, Number(form.get(`shown${i}`))]] : [])));
    await call(`device-checks/${check.id}/comparison`, { displayed, note: text(form, "note") }, "PUT");
    await onSaved();
  });
  return (
    <form className="stack" onSubmit={onSubmit}>
      <p className="row"><Status tone={check.compared_at ? "good" : "off"}>{check.compared_at ? `${t.compared}${t.comma}${check.compared_by}` : t.notCompared}</Status>
        <span className="soft">{t.readAt} <bdi className="num">{time(check.finished_at!, d.timezone)}</bdi></span></p>
      <div className="scroll"><table>
        <thead><tr><th>{t.reading}</th><th>{t.onPlatform}</th><th>{t.onDisplay}</th>{check.compared_at && <th>{t.difference}</th>}</tr></thead>
        <tbody>{check.readings!.map((r, i) => (
          <tr key={r.name + r.channel}>
            <td>{metrics[r.name][lang]}{r.channel && `${t.comma}${t.channel(r.channel)}`}</td>
            <td className="num">{r.value === null ? t.quality.sensor_fault : <bdi>{reading(metrics[r.name], { value: r.value, unit: r.unit })}</bdi>}</td>
            <td className="num">{canCompare && r.value !== null
              ? <span className="row"><input name={`shown${i}`} type="number" step="any" dir="ltr" aria-label={`${t.onDisplay}${t.comma}${metrics[r.name][lang]}`} style={{ width: "8rem" }} /> <bdi>{r.unit}</bdi></span>
              : r.displayed !== undefined && <bdi>{number(r.displayed)} {r.unit}</bdi>}</td>
            {check.compared_at && <td className="num">{r.displayed !== undefined && r.value !== null && <bdi>{number(r.value - r.displayed)}</bdi>}</td>}
          </tr>
        ))}</tbody>
      </table></div>
      {check.note && <p>{t.note}: {check.note}</p>}
      {check.blocks && <details><summary>{d.wire?.transport === "bacnet_ip" ? t.rawPoints : t.rawRegisters}</summary>
        {check.blocks.map((b) => "ref" in b
          ? <pre key={b.ref} dir="ltr">{b.ref} = {b.value}{b.fault && ` (${t.quality.sensor_fault})`}</pre>
          : <pre key={`${b.function}-${b.start}`} dir="ltr">{t.registerBlock(b.function, b.start)}{"\n"}{b.registers.join(" ")}</pre>)}
      </details>}
      {canCompare && (
        <>
          <Field label={t.note}><input name="note" maxLength={500} /></Field>
          <div className="row"><button disabled={busy}>{t.saveComparison}</button>{problem}</div>
        </>
      )}
    </form>
  );
}
