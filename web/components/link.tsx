"use client";

import { Field, text, useSubmit } from "@/components/form";
import { Status } from "@/components/ui";
import { call } from "@/lib/api";
import { useI18n } from "@/lib/i18n";
import type { Device } from "@/lib/types";

export function JoinFields() {
  const { t } = useI18n();
  return (
    <>
      <Field label={t.joinEui} hint={t.joinEuiHint}><input name="join_eui" pattern="[0-9A-Fa-f]{16}" maxLength={16} dir="ltr" autoComplete="off" /></Field>
      <Field label={t.appKey} hint={t.appKeyHint}><input name="app_key" required pattern="[0-9A-Fa-f]{32}" maxLength={32} dir="ltr" autoComplete="off" /></Field>
    </>
  );
}

/** Where the chain from device to platform is broken, if it is: join, gateway, readings. */
export function LinkPanel({ device: d, gateway, canManage }: { device: Device; gateway?: Device; canManage: boolean }) {
  const { t, number, time } = useI18n();
  const k = d.link;
  const at = (iso: string | null | undefined) => iso && <bdi className="num soft small">{time(iso, d.timezone)}</bdi>;
  // A problem from before the last successful join has been solved by it.
  const problem = k?.problem_at && (!k.joined_at || k.problem_at > k.joined_at) ? k : null;
  const blocked = gateway && !gateway.online;
  const { busy, done, onSubmit, problem: failure } = useSubmit(async (form) => {
    await call(`devices/${d.id}/join-key`, { join_eui: text(form, "join_eui") || undefined, app_key: text(form, "app_key") }, "PUT");
  });
  return (
    <section className="panel stack">
      <h2>{t.link}</h2>
      <div className="row">
        {gateway && <Status tone={blocked ? "warning" : "good"}>{blocked ? t.linkSteps.gatewayOff : t.linkSteps.gateway}</Status>}
        <Status tone={k?.joined_at ? "good" : "warning"}>{k?.joined_at ? t.linkSteps.joined : t.linkSteps.notJoined}</Status>{at(k?.joined_at)}
        <Status tone={d.online ? "good" : "warning"}>{d.online ? t.linkSteps.heard : t.linkSteps.silent}</Status>{at(d.last_seen_at)}
      </div>
      {blocked ? <p>{t.gatewayOffHint}</p> : !k?.joined_at && !problem && <p>{t.notJoinedHint}</p>}
      {problem && <p><strong>{t.lastProblem}:</strong> {t.problems[problem.problem_code!] ?? <bdi>{problem.problem}</bdi>} {at(problem.problem_at)}</p>}
      {k?.joined_at && (
        <dl className="facts">
          <div><dt>{t.devAddr}</dt><dd><bdi>{k.dev_addr}</bdi></dd></div>
          <div><dt>{t.margin}</dt><dd>{k.margin_db === null ? t.unknown : <bdi>{number(k.margin_db)} dB</bdi>}</dd></div>
          <div><dt>{t.batteryReport}</dt><dd>{k.external_power ? t.mains : k.battery_pct === null ? t.unknown : <bdi>{number(k.battery_pct, 0)}%</bdi>}</dd></div>
        </dl>
      )}
      {canManage && (
        <details><summary>{t.fixKey}</summary>
          <form className="form" onSubmit={onSubmit}>
            <JoinFields />
            <div className="wide row"><button disabled={busy}>{t.replaceKey}</button>{done && <span role="status">{t.keySaved}</span>}{failure}</div>
          </form>
        </details>
      )}
    </section>
  );
}
