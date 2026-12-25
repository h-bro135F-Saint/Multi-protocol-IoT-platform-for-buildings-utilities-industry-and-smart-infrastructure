"use client";

import Link from "next/link";
import { Field, text, useSubmit } from "@/components/form";
import { JoinFields } from "@/components/link";
import { call } from "@/lib/api";
import { useI18n } from "@/lib/i18n";
import type { Device } from "@/lib/types";

/** A new unit in the place of a broken one: another identifier, the same history. */
export function ReplacePanel({ device: d, onSaved }: { device: Device; onSaved: () => Promise<void> }) {
  const { t } = useI18n();
  const { busy, done, onSubmit, problem } = useSubmit(async (form) => {
    await call(`devices/${d.id}/replace`, {
      external_id: text(form, "external_id"), reason: text(form, "reason"),
      ...(d.joins ? { join_eui: text(form, "join_eui") || undefined, app_key: text(form, "app_key") } : {}),
    });
    await onSaved();
  });
  return (
    <details className="panel"><summary>{t.replaceDevice}</summary>
      <p>{t.replaceIntro} <Link href={`/catalogue/${d.model_key}`}>{t.guide}</Link></p>
      <form className="form" key={d.external_id} onSubmit={onSubmit}>
        <Field label={t.newIdentifier} hint={t.identifierHint}><input name="external_id" required maxLength={64} pattern="[A-Za-z0-9._:\-]+" dir="ltr" autoComplete="off" /></Field>
        {d.joins && <JoinFields />}
        <Field label={t.reason}><input name="reason" required minLength={3} maxLength={500} /></Field>
        <div className="wide row"><button className="primary" disabled={busy}>{t.replaceDevice}</button>{done && <span role="status">{t.replaced}</span>}{problem}</div>
      </form>
    </details>
  );
}
