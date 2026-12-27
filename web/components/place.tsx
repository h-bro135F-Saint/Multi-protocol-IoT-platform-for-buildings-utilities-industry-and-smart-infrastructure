"use client";

import Link from "next/link";
import { useState } from "react";
import { Field, text, useSubmit } from "@/components/form";
import { call, useApi } from "@/lib/api";
import { useI18n } from "@/lib/i18n";
import type { Site } from "@/lib/types";

/** Opens the maps app of a phone, or a page on a computer. Nothing is sent there before someone presses it. */
export const directions = (latitude: number, longitude: number) => `https://www.google.com/maps/dir/?api=1&destination=${latitude},${longitude}`;

export function Tabs({ links, current }: { links: [string, string][]; current: string }) {
  return <nav className="row tabs noprint">{links.map(([href, label]) => <Link key={href} href={href} aria-current={href === current ? "page" : undefined}>{label}</Link>)}</nav>;
}

/** The chosen site, and a list to choose another when there is more than one. */
export function useSite(asked?: string | null) {
  const { t, pick } = useI18n();
  const sites = useApi<Site[]>("sites");
  const [chosen, choose] = useState<string>();
  const site = sites.data?.find((s) => s.id === (chosen ?? asked)) ?? sites.data?.[0];
  const picker = (change: (id: string) => void = choose) => (sites.data?.length ?? 0) > 1 && (
    <Field label={t.site}><select value={site?.id} onChange={(e) => change(e.target.value)}>{sites.data!.map((s) => <option key={s.id} value={s.id}>{pick(s, "name")}</option>)}</select></Field>
  );
  return { site, sites: sites.data, error: sites.error, picker };
}

export function PlaceForm({ path, latitude, longitude, hint, onSaved }: { path: string; latitude: number | null; longitude: number | null; hint?: string; onSaved: () => Promise<void> }) {
  const { t } = useI18n();
  const [at, setAt] = useState({ latitude: latitude?.toString() ?? "", longitude: longitude?.toString() ?? "" });
  const [lost, setLost] = useState(false);
  const { busy, done, onSubmit, problem } = useSubmit(async (form) => {
    const value = (name: string) => (text(form, name) ? Number(text(form, name)) : null);
    await call(path, { latitude: value("latitude"), longitude: value("longitude") }, "PUT");
    await onSaved();
  });
  const here = () => navigator.geolocation?.getCurrentPosition(
    ({ coords }) => { setLost(false); setAt({ latitude: coords.latitude.toFixed(5), longitude: coords.longitude.toFixed(5) }); },
    () => setLost(true), { enableHighAccuracy: true, timeout: 15000 });
  return (
    <form className="form" onSubmit={onSubmit}>
      <Field label={t.reports.latitude} hint={t.reports.positionExample}><input name="latitude" type="number" step="any" min={-90} max={90} dir="ltr" required={!!at.longitude} value={at.latitude} onChange={(e) => setAt({ ...at, latitude: e.target.value })} /></Field>
      <Field label={t.reports.longitude} hint={hint}><input name="longitude" type="number" step="any" min={-180} max={180} dir="ltr" required={!!at.latitude} value={at.longitude} onChange={(e) => setAt({ ...at, longitude: e.target.value })} /></Field>
      <div className="wide row"><button className="primary" disabled={busy}>{t.save}</button><button type="button" onClick={here}>{t.reports.useHere}</button>
        {done && <span role="status">{t.saved}</span>}{lost && <span className="error" role="alert">{t.reports.noPlace}</span>}{problem}</div>
    </form>
  );
}
