"use client";

import { useState } from "react";
import { useErrorText } from "@/components/ui";
import { useI18n } from "@/lib/i18n";
import type { Bilingual } from "@/lib/types";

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

export const WEEK = [7, 1, 2, 3, 4, 5, 6]; // Sunday first, as in Saudi Arabia

export function Week({ label, days, change }: { label: string; days: number[]; change: (days: number[]) => void }) {
  const { t } = useI18n();
  return <div className="wide row" role="group" aria-label={label}>{WEEK.map((d) => (
    <label key={d} className="row tight"><input type="checkbox" checked={days.includes(d)} onChange={(e) => change(e.target.checked ? [...days, d] : days.filter((x) => x !== d))} />{t.days[d - 1]}</label>))}</div>;
}

/** The checklist that a work order will carry, each step in both languages. */
export function Steps({ steps, change }: { steps: Bilingual[]; change: (steps: Bilingual[]) => void }) {
  const { t } = useI18n();
  const set = (at: number, part: Partial<Bilingual>) => change(steps.map((s, i) => (i === at ? { ...s, ...part } : s)));
  return (
    <div className="wide stack"><span>{t.checklist}</span>
      {steps.map((step, i) => <div className="row step" key={i}>
        <input aria-label={`${t.stepEn} ${i + 1}`} placeholder={t.stepEn} required dir="ltr" lang="en" maxLength={300} value={step.en} onChange={(e) => set(i, { en: e.target.value })} />
        <input aria-label={`${t.stepAr} ${i + 1}`} placeholder={t.stepAr} required dir="rtl" lang="ar" maxLength={300} value={step.ar} onChange={(e) => set(i, { ar: e.target.value })} />
        <button type="button" className="plain" onClick={() => change(steps.filter((_, x) => x !== i))}>{t.removePoint}</button></div>)}
      <div><button type="button" onClick={() => change([...steps, { en: "", ar: "" }])}>{t.addStep}</button></div>
    </div>
  );
}
