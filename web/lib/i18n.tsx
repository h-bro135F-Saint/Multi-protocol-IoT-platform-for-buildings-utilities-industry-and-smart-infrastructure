"use client";

import { createContext, use, useMemo } from "react";
import { ar } from "@/locales/ar";
import { en } from "@/locales/en";
import type { Latest, MetricSpec } from "./types";

export type Lang = "en" | "ar";
const LanguageContext = createContext<Lang>("en");

export function LanguageProvider({ lang, children }: { lang: Lang; children: React.ReactNode }) {
  return <LanguageContext value={lang}>{children}</LanguageContext>;
}

export function setLanguage(lang: Lang) {
  document.cookie = `lang=${lang}; path=/; max-age=31536000; samesite=lax`;
  window.location.reload();
}

export function useI18n() {
  const lang = use(LanguageContext);
  return useMemo(() => {
    const t = lang === "ar" ? ar : en;
    // ar-SA defaults to the Hijri calendar and Arabic-Indic digits; operations data uses Gregorian and 0-9 in both.
    const locale = lang === "ar" ? "ar-SA-u-ca-gregory-nu-latn" : "en-GB";
    const pick = <K extends string>(row: { [P in `${K}_en` | `${K}_ar`]?: string | null }, key: K) =>
      (row as Record<string, string | null | undefined>)[`${key}_${lang}`] ?? "";
    const number = (value: number, digits?: number) => {
      const size = Math.abs(value);
      return new Intl.NumberFormat(locale, { maximumFractionDigits: digits ?? (size >= 1000 ? 0 : size >= 100 ? 1 : 2) }).format(value);
    };
    const time = (iso: string, zone: string, style: "short" | "full" = "full") =>
      new Intl.DateTimeFormat(locale, {
        timeZone: zone, hour: "2-digit", minute: "2-digit", hourCycle: "h23",
        ...(style === "full" ? { day: "numeric", month: "short", second: "2-digit" } : {}),
      }).format(new Date(iso));
    const day = (iso: string, zone: string) =>
      new Intl.DateTimeFormat(locale, { timeZone: zone, day: "numeric", month: "short", hour: "2-digit", minute: "2-digit", hourCycle: "h23" }).format(new Date(iso));
    const date = (iso: string, zone: string) => new Intl.DateTimeFormat(locale, { timeZone: zone, dateStyle: "medium" }).format(new Date(iso));
    /** A calendar day such as 2026-12-01, which belongs to no time zone. */
    const calendar = (iso: string, style: "medium" | "short" = "medium") =>
      new Intl.DateTimeFormat(locale, { timeZone: "UTC", ...(style === "medium" ? { dateStyle: "medium" } : { day: "numeric", month: "short" }) }).format(new Date(`${iso.slice(0, 10)}T00:00:00Z`));
    /** The day alone, for the axis of a chart. */
    const dayOnly = (iso: string, zone: string) => new Intl.DateTimeFormat(locale, { timeZone: zone, day: "numeric", month: "short" }).format(new Date(iso));
    const reading = (spec: MetricSpec | undefined, item: Pick<Latest, "value" | "unit">) => {
      if (item.value === null) return t.noReading;
      const state = spec?.states?.[String(item.value)];
      return state ? state[lang] : `${number(item.value, item.unit === "%" ? 1 : item.unit === "°" ? 5 : undefined)}${item.unit === "%" ? "%" : item.unit ? `\u00a0${item.unit}` : ""}`;
    };
    return { lang, t, pick, number, time, day, date, calendar, dayOnly, reading };
  }, [lang]);
}
