"use client";

import { useState } from "react";
import { useErrorText } from "@/components/ui";
import { useI18n } from "@/lib/i18n";

export function Field({ label, hint, children }: { label: string; hint?: string; children: React.ReactNode }) {
  return <label className="field"><span>{label}</span>{children}{hint && <small className="soft">{hint}</small>}</label>;
}

/** Both names are always asked for, because every name is shown in both languages. */
export function Names({ en, ar }: { en?: string; ar?: string }) {
  const { t } = useI18n();
  return (
    <>
      <Field label={t.nameEn}><input name="name_en" defaultValue={en} required maxLength={200} dir="ltr" lang="en" /></Field>
      <Field label={t.nameAr}><input name="name_ar" defaultValue={ar} required maxLength={200} dir="rtl" lang="ar" /></Field>
    </>
  );
}

const SIZE = { s: 1, min: 60, h: 3600 };

export function Duration({ name, label, hint, seconds, min }: { name: string; label: string; hint?: string; seconds: number; min: number }) {
  const { t } = useI18n();
  const unit = seconds && seconds % 3600 === 0 ? "h" : seconds && seconds % 60 === 0 ? "min" : "s";
  return (
    <Field label={label} hint={hint}>
      <span className="pair">
        <input name={name} type="number" min={min} step="any" required defaultValue={seconds / SIZE[unit]} dir="ltr" />
        <select name={`${name}_unit`} defaultValue={unit} aria-label={label}>
          {(Object.keys(SIZE) as (keyof typeof SIZE)[]).map((u) => <option key={u} value={u}>{t.units[u]}</option>)}
        </select>
      </span>
    </Field>
  );
}

export const text = (form: FormData, name: string) => String(form.get(name) ?? "").trim();
export const readDuration = (form: FormData, name: string) =>
  Math.round(Number(form.get(name)) * SIZE[form.get(`${name}_unit`) as keyof typeof SIZE]);

/** Runs a form's save, keeps the button from being pressed twice, and shows what went wrong. */
export function useSubmit(save: (form: FormData) => Promise<void>) {
  const errorText = useErrorText();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>();
  const [done, setDone] = useState(false);
  async function run(action: () => Promise<void>) {
    setBusy(true);
    setDone(false);
    setError(undefined);
    try {
      await action();
      setDone(true);
    } catch (e) {
      setError(e);
    }
    setBusy(false);
  }
  const onSubmit = (event: React.SubmitEvent<HTMLFormElement>) => {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    void run(() => save(form));
  };
  return { busy, done, run, onSubmit, problem: error === undefined ? null : <p className="error" role="alert">{errorText(error)}</p> };
}
