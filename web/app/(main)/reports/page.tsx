"use client";

import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense } from "react";
import { Field, useSubmit } from "@/components/form";
import { Tabs, useSite } from "@/components/place";
import { ReportChart } from "@/components/report-chart";
import { useReportTabs } from "@/components/tabs";
import { Pending } from "@/components/ui";
import { ApiError, useApi } from "@/lib/api";
import { useI18n } from "@/lib/i18n";
import type { Dictionary } from "@/locales/en";
import type { Figure, Period, Report, ReportKind } from "@/lib/types";

const KINDS: ReportKind[] = ["energy", "water", "air", "hvac", "lighting", "waste", "operations"];
const PERIODS: Period[] = ["day", "week", "month"];

export default function ReportsPage() {
  return <Suspense><Reports /></Suspense>;
}

/** The address holds what is shown, so a link in an email or to a colleague opens the same report. */
function Reports() {
  const { t, lang, calendar } = useI18n();
  const router = useRouter();
  const query = useSearchParams();
  const tabs = useReportTabs();
  const { site, error, picker } = useSite(query.get("site"));
  const kind = KINDS.find((k) => k === query.get("kind")) ?? "energy";
  const period = PERIODS.find((p) => p === query.get("period")) ?? "month";
  const day = /^\d{4}-\d\d-\d\d$/.test(query.get("day") ?? "") ? query.get("day") : null;
  const asked = site && `${kind}?site_id=${site.id}&period=${period}${day ? `&day=${day}` : ""}`;
  const report = useApi<Report>(asked ? `reports/view/${asked}` : null);
  const go = (change: Record<string, string | null>) => {
    const next = new URLSearchParams({ kind, period, ...(site ? { site: site.id } : {}), ...(day ? { day } : {}) });
    for (const [k, v] of Object.entries(change)) if (v) next.set(k, v); else next.delete(k);
    router.replace(`/reports?${next}`, { scroll: false });
  };
  const file = useSubmit(async () => {});
  const download = async () => {
    const response = await fetch(`/api/v1/reports/export/${asked}&lang=${lang}`, { method: "POST" });
    if (!response.ok) throw new ApiError(response.status);
    const link = document.createElement("a");
    link.href = URL.createObjectURL(await response.blob());
    link.download = /filename="([^"]+)"/.exec(response.headers.get("Content-Disposition") ?? "")?.[1] ?? "report.csv";
    link.click();
    URL.revokeObjectURL(link.href);
  };
  const r = report.data;
  return (
    <>
      <div className="stack noprint"><h1>{t.reports.title}</h1><Tabs links={tabs} current="/reports" /></div>
      <section className="panel noprint">
        <div className="form flush">
          <Field label={t.reports.kind}><select value={kind} onChange={(e) => go({ kind: e.target.value })}>{KINDS.map((k) => <option key={k} value={k}>{t.reports.kinds[k]}</option>)}</select></Field>
          <Field label={t.reports.period}><select value={period} onChange={(e) => go({ period: e.target.value })}>{PERIODS.map((p) => <option key={p} value={p}>{t.reports.periods[p]}</option>)}</select></Field>
          {picker((id) => go({ site: id }))}
        </div>
      </section>
      {error || !r ? <Pending error={error ?? report.error} /> : (
        <>
          <div className="row between">
            <div><h2 className="big-title">{lang === "ar" ? `${r.title_ar}، ${r.site_ar}` : `${r.title_en}, ${r.site_en}`}</h2>
              <p className="soft"><bdi className="num">{r.first === r.last ? calendar(r.first) : t.fromTo(calendar(r.first), calendar(r.last))}</bdi>{!r.over && <>. {t.reports.notOver}</>}</p></div>
            <div className="row noprint">
              <button onClick={() => go({ day: r.previous })}>{t.reports.earlier}</button>
              <button disabled={!r.next} onClick={() => go({ day: r.next })}>{t.reports.later}</button>
              {day && <button className="plain" onClick={() => go({ day: null })}>{t.reports.latest}</button>}
            </div>
          </div>
          {r.summary.length > 0 && <section className="panel"><dl className="facts tiles num">{r.summary.map((s) => <div key={s.key}><dt>{s[lang]}</dt><dd><Value value={s.value} figure={s} zone={r.timezone} /></dd></div>)}</dl></section>}
          {r.charts.length > 0 && <div className={r.charts.length > 1 ? "two" : "stack"}>{r.charts.map((c, i) => <ReportChart key={`${kind}${i}`} chart={c} report={r} />)}</div>}
          {r.tables.map((table) => (
            <section className="panel" key={table.key}><h2>{table[lang]}</h2>
              <div className="scroll"><table className="num figures">
                <thead><tr>{table.columns.map((c) => <th key={c.key}>{c[lang]}{unit(c, t) && <> <bdi>({unit(c, t)})</bdi></>}</th>)}</tr></thead>
                <tbody>{table.rows.map((row, i) => <tr key={i}>{table.columns.map((c, n) => {
                  const own = row[c.key] ?? row[`${c.key}_${lang}`] ?? null;
                  const href = n > 0 ? null : row.job_id ? `/work-orders/${row.job_id}` : row.device_id ? `/devices/${row.device_id}` : null;
                  const value = <Value value={own} figure={c} zone={r.timezone} plain />;
                  return <td key={c.key}>{href ? <Link href={href}>{value}</Link> : value}</td>;
                })}</tr>)}</tbody>
              </table></div>
            </section>
          ))}
          {r.notes.length > 0 && <section className="soft small stack tight">{r.notes.map((n) => <p key={n.en}>{n[lang]}</p>)}</section>}
          {(r.tables.length > 0 || r.charts.length > 0) && (
            <div className="row noprint"><button className="primary" disabled={file.busy} onClick={() => file.run(download)}>{t.reports.file}</button><button onClick={() => window.print()}>{t.reports.print}</button>
              <span className="soft small">{t.reports.fileNote}</span>{file.problem}</div>
          )}
        </>
      )}
    </>
  );
}

/** The unit as it is written in the chosen language, empty for text and dates. */
const unit = (f: Figure, t: Dictionary) => ({ share: "%", change: "%", text: "", date: "", time: "", yes: "", min: t.reports.minutes, h: t.reports.hours } as Record<string, string>)[f.unit] ?? f.unit;

/** `plain` leaves the unit out where the head of the column already says it. */
function Value({ value, figure, zone, plain }: { value: string | number | boolean | null; figure: Figure; zone: string; plain?: boolean }) {
  const { t, number, day, calendar } = useI18n();
  if (value === null || value === "") return <span className="soft" aria-label={t.reports.empty}>–</span>;
  if (figure.unit === "yes") return value ? t.reports.yes : t.reports.no;
  if (figure.unit === "date") return <bdi>{calendar(String(value))}</bdi>;
  if (figure.unit === "time") return <bdi>{day(String(value), zone)}</bdi>;
  if (typeof value === "string") return <bdi>{value}</bdi>;
  const written = `${figure.unit === "change" && Number(value) > 0 ? "+" : ""}${number(Number(value), figure.digits)}`;
  const sign = unit(figure, t);
  return <bdi>{written}{!plain && sign && (sign === "%" ? "%" : `\u00a0${sign}`)}</bdi>;
}
