"use client";

import { useState } from "react";
import { browser, NewPassword } from "@/components/account";
import { Field, useSubmit } from "@/components/form";
import { Qr } from "@/components/qr";
import { Pending, Status } from "@/components/ui";
import { ApiError, call, useApi } from "@/lib/api";
import { useI18n } from "@/lib/i18n";
import type { Me } from "@/lib/types";

type Session = { id: string; created_at: string; ip: string; agent: string; this: boolean };

export default function AccountPage() {
  const { t } = useI18n();
  const me = useApi<Me>("auth/me");
  if (!me.data) return <Pending error={me.error} />;
  return (
    <>
      <div><h1>{t.account.title}</h1><p className="soft row"><span>{me.data.name}</span><bdi>{me.data.email}</bdi><span>{t.account.roles[me.data.role]}</span></p></div>
      {me.data.two_step_needed && <p className="notice" role="alert">{t.account.needed}</p>}
      <TwoStep me={me.data} reload={me.reload} />
      <Password />
      <Sessions />
    </>
  );
}

function CurrentPassword() {
  const { t } = useI18n();
  return <Field label={t.account.currentPassword}><input name="current" type="password" autoComplete="current-password" required dir="ltr" /></Field>;
}

function Password() {
  const { t } = useI18n();
  const save = useSubmit(async (form) => {
    if (form.get("password") !== form.get("again")) throw new ApiError(422, "different");
    await call("auth/password", { current: form.get("current"), password: form.get("password") }, "PUT");
  });
  return (
    <section className="panel">
      <h2>{t.account.changePassword}</h2>
      <p className="soft">{t.account.changeHint}</p>
      <form className="form" key={String(save.done)} onSubmit={save.onSubmit}>
        <CurrentPassword /><NewPassword />
        <div className="wide row"><button className="primary" disabled={save.busy}>{t.account.changePassword}</button>{save.done && <span role="status">{t.account.passwordSaved}</span>}{save.problem}</div>
      </form>
    </section>
  );
}

function TwoStep({ me, reload }: { me: Me; reload: () => Promise<void> }) {
  const { t } = useI18n();
  const [begun, setBegun] = useState<{ secret: string; address: string }>();
  const [codes, setCodes] = useState<string[]>();
  const begin = useSubmit(async (form) => setBegun(await call("auth/two-step", { password: form.get("current") })));
  const confirm = useSubmit(async (form) => {
    setCodes((await call<{ recovery_codes: string[] }>("auth/two-step/confirm", { code: form.get("code") })).recovery_codes);
    setBegun(undefined);
    await reload();
  });
  const renew = useSubmit(async (form) => setCodes((await call<{ recovery_codes: string[] }>("auth/two-step/recovery-codes", { password: form.get("current") })).recovery_codes));
  const off = useSubmit(async (form) => {
    await call("auth/two-step/off", { password: form.get("current") });
    setCodes(undefined);
    await reload();
  });
  return (
    <section className="panel stack">
      <h2>{t.account.twoStep}</h2>
      <p className="row"><Status tone={me.two_step ? "good" : "off"}>{me.two_step ? t.account.isOn : t.account.isOff}</Status></p>
      {codes && <div className="notice stack" role="status"><p>{t.account.codesOnce}</p><ul className="plainlist codes">{codes.map((c) => <li key={c} className="code"><bdi>{c}</bdi></li>)}</ul></div>}
      {me.two_step ? <>
        <details><summary>{t.account.newCodes}</summary><form className="form" onSubmit={renew.onSubmit}><CurrentPassword /><div className="wide row"><button disabled={renew.busy}>{t.account.newCodes}</button>{renew.problem}</div></form></details>
        <details><summary>{t.account.switchOff}</summary><form className="form" onSubmit={off.onSubmit}><CurrentPassword /><div className="wide row"><button disabled={off.busy}>{t.account.switchOff}</button>{off.problem}</div></form></details>
      </> : !begun ? <>
        <p className="soft">{t.account.twoStepHint}</p>
        <form className="form flush" onSubmit={begin.onSubmit}><CurrentPassword /><div className="wide row"><button className="primary" disabled={begin.busy}>{t.account.setUp}</button>{begin.problem}</div></form>
      </> : <div className="two">
        <div className="stack"><p>{t.account.scan}</p><div className="scan-code"><Qr text={begun.address} label={t.account.scan} /></div>
          <p className="soft small">{t.account.orType} <bdi className="code">{begun.secret.match(/.{1,4}/g)!.join(" ")}</bdi></p></div>
        <form className="stack" onSubmit={confirm.onSubmit}><Field label={t.account.firstCode}><input name="code" inputMode="numeric" autoComplete="one-time-code" pattern="[0-9 ]{6,7}" required dir="ltr" autoFocus /></Field>
          <div className="row"><button className="primary" disabled={confirm.busy}>{t.account.turnOn}</button>{confirm.problem}</div></form>
      </div>}
    </section>
  );
}

function Sessions() {
  const { t, day } = useI18n();
  const list = useApi<Session[]>("auth/sessions");
  const end = useSubmit(async () => {});
  const zone = Intl.DateTimeFormat().resolvedOptions().timeZone;
  if (!list.data) return <Pending error={list.error} />;
  return (
    <section className="panel">
      <h2>{t.account.sessions}</h2>
      <div className="scroll"><table>
        <thead><tr><th>{t.account.browser}</th><th>{t.account.since}</th><th>{t.account.address}</th></tr></thead>
        <tbody>{list.data.map((s) => (
          <tr key={s.id}><td><bdi>{browser(s.agent)}</bdi>{s.this && <span className="soft small"> ({t.account.thisOne})</span>}</td><td className="num"><bdi>{day(s.created_at, zone)}</bdi></td><td className="num"><bdi>{s.ip}</bdi></td></tr>
        ))}</tbody>
      </table></div>
      {list.data.length > 1 && <div className="row"><button disabled={end.busy} onClick={() => void end.run(async () => { await call("auth/sessions/end-others", {}); await list.reload(); })}>{t.account.endOthers}</button>{end.problem}</div>}
    </section>
  );
}
