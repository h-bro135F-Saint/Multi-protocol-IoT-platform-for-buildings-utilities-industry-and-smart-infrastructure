"use client";

import Link from "next/link";
import { useState } from "react";
import { Field, text, useSubmit } from "@/components/form";
import { Tabs } from "@/components/place";
import { usePeopleTabs } from "@/components/tabs";
import { Pending, Status } from "@/components/ui";
import { call, useApi } from "@/lib/api";
import { useI18n } from "@/lib/i18n";
import { useMe } from "@/lib/me";
import type { Me } from "@/lib/types";

type Role = Me["role"];
type Person = { id: string; name: string; email: string; active: boolean; role: Role; two_step: boolean; invited: boolean; last_sign_in: string | null; mail: "pending" | "sent" | "failed" | null };
const ROLES: Role[] = ["admin", "manager", "operator", "technician", "viewer"];

export default function PeoplePage() {
  const { t } = useI18n();
  const me = useMe();
  const list = useApi<{ people: Person[]; two_step_required: boolean; email_works: boolean }>("people");
  const require = useSubmit(async () => {});
  const tabs = usePeopleTabs();
  const [added, setAdded] = useState("");
  const add = useSubmit(async (form) => {
    await call("people", { name: text(form, "name"), email: text(form, "email"), role: form.get("role") });
    setAdded(text(form, "email"));
    await list.reload();
  });
  if (!list.data) return <Pending error={list.error} />;
  const { people, two_step_required: required, email_works: works } = list.data;
  return (
    <>
      <h1>{t.account.people}</h1>
      <Tabs links={tabs} current="/people" />
      <section className="panel">
        <h2>{t.account.add}</h2>
        {!works ? <p className="notice">{t.account.noMail}</p> : (
          <form className="form" key={people.length} onSubmit={add.onSubmit}>
            <Field label={t.account.name}><input name="name" required maxLength={200} autoComplete="off" /></Field>
            <Field label={t.email}><input name="email" type="email" required maxLength={300} dir="ltr" autoComplete="off" /></Field>
            <RoleField />
            <div className="wide row"><button className="primary" disabled={add.busy}>{t.account.invite}</button>{add.done && <span role="status">{t.account.invitedNow(added)}</span>}{add.problem}</div>
          </form>
        )}
        <details><summary>{t.account.whatRoles}</summary><dl className="stack roles">{ROLES.map((r) => <div key={r}><dt>{t.account.roles[r]}</dt><dd className="soft">{t.account.roleHints[r]}</dd></div>)}</dl></details>
      </section>
      <section className="panel stack">
        {people.map((p) => <Row key={p.id} person={p} self={p.id === me?.id} works={works} reload={list.reload} />)}
      </section>
      <section className="panel stack">
        <h2>{t.account.safety}</h2>
        <label className="row"><input type="checkbox" checked={required} disabled={require.busy} onChange={(e) => {
          const on = e.target.checked;
          void require.run(async () => { await call("people/two-step", { two_step_required: on }, "PUT"); await list.reload(); });
        }} />{t.account.requireAll}</label>
        <p className="soft small">{t.account.requireHint}</p>
        {require.problem}
      </section>
    </>
  );
}

function RoleField({ value = "viewer" }: { value?: Role }) {
  const { t } = useI18n();
  return <Field label={t.account.role}><select name="role" defaultValue={value}>{ROLES.map((r) => <option key={r} value={r}>{t.account.roles[r]}</option>)}</select></Field>;
}

function Row({ person: p, self, works, reload }: { person: Person; self: boolean; works: boolean; reload: () => Promise<void> }) {
  const { t, day } = useI18n();
  const [note, setNote] = useState("");
  const act = useSubmit(async (form) => {
    const changed = await call<Person & { jobs_unassigned: number }>(`people/${p.id}`, { name: text(form, "name"), ...(self ? {} : { role: form.get("role") }) }, "PATCH");
    setNote(changed.jobs_unassigned ? t.account.unassigned(changed.jobs_unassigned) : t.saved);
    await reload();
  });
  const press = (work: () => Promise<string>) => act.run(async () => { setNote(await work()); await reload(); });
  const state = !p.active ? t.account.off : p.invited ? (p.mail === "failed" ? t.account.mailFailed : t.account.waiting) : t.account.active;
  return (
    <details className="person">
      <summary className="row between"><span><b>{p.name}</b>{self && <span className="soft small"> ({t.account.you})</span>} <bdi className="soft small">{p.email}</bdi></span>
        <span className="row"><span>{t.account.roles[p.role]}</span><Status tone={!p.active ? "off" : p.invited ? "warning" : "good"}>{state}</Status><span className="edit">{t.edit}</span></span></summary>
      <div className="stack inside">
        <p className="soft small row"><span>{t.account.lastSignIn}: <bdi>{p.last_sign_in ? day(p.last_sign_in, Intl.DateTimeFormat().resolvedOptions().timeZone) : t.never}</bdi></span>
          <span>{t.account.twoStep}: {p.two_step ? t.account.isOn : t.account.isOff}</span><Link href={`/people/log?person=${p.id}`}>{t.account.whatTheyDid}</Link></p>
        <form className="form flush" onSubmit={act.onSubmit}>
          <Field label={t.account.name}><input name="name" defaultValue={p.name} required maxLength={200} /></Field>
          {!self && <RoleField value={p.role} />}
          <div className="wide row">
            <button className="primary" disabled={act.busy}>{t.save}</button>
            {!self && <>
              {p.active && works && <button type="button" disabled={act.busy} onClick={() => press(async () => { await call(`people/${p.id}/link`, {}); return t.account.linkSent; })}>{p.invited ? t.account.inviteAgain : t.account.sendNewPassword}</button>}
              {p.two_step && <button type="button" disabled={act.busy} onClick={() => press(async () => { await call(`people/${p.id}/two-step/off`, {}); return t.saved; })}>{t.account.lostPhone}</button>}
              <button type="button" disabled={act.busy} onClick={() => press(async () => {
                const changed = await call<{ jobs_unassigned: number }>(`people/${p.id}`, { active: !p.active }, "PATCH");
                return changed.jobs_unassigned ? t.account.unassigned(changed.jobs_unassigned) : t.saved;
              })}>{p.active ? t.account.switchOffPerson : t.account.switchOnPerson}</button>
            </>}
            {note && !act.busy && !act.problem && <span role="status">{note}</span>}{act.problem}
          </div>
        </form>
      </div>
    </details>
  );
}
