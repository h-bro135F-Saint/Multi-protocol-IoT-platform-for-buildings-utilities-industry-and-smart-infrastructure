"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { Tabs } from "@/components/place";
import { usePeopleTabs } from "@/components/tabs";
import { Pending } from "@/components/ui";
import { call, useApi } from "@/lib/api";
import { useI18n } from "@/lib/i18n";

type Entry = { id: number; at: string; action: string; subject: string; detail: Record<string, unknown>; person: string | null; subject_en: string | null; subject_ar: string | null };

export default function LogPage() {
  const { t, pick, day } = useI18n();
  const tabs = usePeopleTabs();
  const people = useApi<{ people: { id: string; name: string }[] }>("people").data?.people ?? [];
  const [who, setWho] = useState("");
  const [about, setAbout] = useState("");
  const [rows, setRows] = useState<Entry[]>();
  const [more, setMore] = useState(true);
  const [error, setError] = useState<unknown>();
  useEffect(() => setWho(new URLSearchParams(window.location.search).get("person") ?? ""), []);
  const load = async (before?: Entry) => {
    const query = new URLSearchParams({ about, ...(who && { person: who }), ...(before && { before: String(before.id) }) });
    return call<Entry[]>(`audit?${query}`);
  };
  useEffect(() => {
    let old = false;
    setRows(undefined);
    load().then((found) => { if (!old) { setRows(found); setMore(found.length === 100); setError(undefined); } }, (e) => !old && setError(e));
    return () => { old = true; };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [who, about]);
  const zone = Intl.DateTimeFormat().resolvedOptions().timeZone;
  return (
    <>
      <h1>{t.account.people}</h1>
      <Tabs links={tabs} current="/people/log" />
      <div className="row">
        <select aria-label={t.account.who} value={who} onChange={(e) => setWho(e.target.value)}><option value="">{t.account.who}: {t.all}</option>{people.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}</select>
        <select aria-label={t.account.area} value={about} onChange={(e) => setAbout(e.target.value)}><option value="">{t.account.area}: {t.all}</option>{Object.entries(t.account.areas).map(([key, name]) => <option key={key} value={key}>{name}</option>)}</select>
      </div>
      {!rows ? <Pending error={error} /> : !rows.length ? <p className="panel">{t.noMatches}</p> : (
        <section className="panel stack"><div className="scroll"><table>
          <thead><tr>{[t.time, t.account.who, t.account.area, t.account.what, t.account.details].map((h) => <th key={h}>{h}</th>)}</tr></thead>
          <tbody>{rows.map((e) => {
            const [area, what = ""] = e.action.split(".");
            const facts = Object.entries(e.detail).filter(([, v]) => v !== null && v !== "").map(([k, v]) => `${k}: ${typeof v === "object" ? JSON.stringify(v) : v}`).join(", ");
            return (
              <tr key={e.id}><td className="num"><bdi>{day(e.at, zone)}</bdi></td><td>{e.person ?? t.account.platform}</td><td>{t.account.areas[area] ?? area}</td><td>{t.account.verbs[what] ?? what}</td>
                <td>{e.subject_en && (area === "person" ? pick(e, "subject") : <Link href={`/devices/${e.subject}`}>{pick(e, "subject")}</Link>)}{facts && <div className="soft small code" dir="ltr">{facts}</div>}</td></tr>
            );
          })}</tbody>
        </table></div>
          {more && <div><button onClick={() => void load(rows.at(-1)).then((next) => { setRows([...rows, ...next]); setMore(next.length === 100); }, setError)}>{t.account.older}</button></div>}
        </section>
      )}
    </>
  );
}
