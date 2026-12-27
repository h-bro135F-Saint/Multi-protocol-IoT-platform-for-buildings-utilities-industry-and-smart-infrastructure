"use client";

import { Field } from "@/components/form";
import { useI18n } from "@/lib/i18n";

export function NewPassword() {
  const { t } = useI18n();
  return (
    <>
      <Field label={t.account.newPassword} hint={t.account.passwordHint}><input name="password" type="password" autoComplete="new-password" required minLength={12} maxLength={200} dir="ltr" /></Field>
      <Field label={t.account.again}><input name="again" type="password" autoComplete="new-password" required dir="ltr" /></Field>
    </>
  );
}

/** What a browser says about itself, in a few words. */
export function browser(agent: string): string {
  const name = [["Edg", "Edge"], ["OPR", "Opera"], ["SamsungBrowser", "Samsung Internet"], ["Firefox", "Firefox"], ["Chrome", "Chrome"], ["CriOS", "Chrome"], ["Safari", "Safari"]].find(([key]) => agent.includes(key))?.[1];
  const system = [["Android", "Android"], ["iPhone", "iPhone"], ["iPad", "iPad"], ["Windows", "Windows"], ["Mac OS", "macOS"], ["Linux", "Linux"]].find(([key]) => agent.includes(key))?.[1];
  return [name, system].filter(Boolean).join(", ") || agent.slice(0, 40) || "?";
}
