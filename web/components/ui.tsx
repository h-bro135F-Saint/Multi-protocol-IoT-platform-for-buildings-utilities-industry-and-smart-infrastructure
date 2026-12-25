"use client";

import { ApiError } from "@/lib/api";
import { useI18n } from "@/lib/i18n";
import type { Alarm, Latest, MetricSpec } from "@/lib/types";

type Tone = "good" | "warning" | "critical" | "off";
const SHAPES: Record<Tone, React.ReactNode> = {
  good: <circle cx="6" cy="6" r="5" fill="var(--good)" />,
  warning: <path d="M6 0.5 11.5 11H.5Z" fill="var(--warning)" />,
  critical: <path d="M6 0 12 6 6 12 0 6Z" fill="var(--critical)" />,
  off: <circle cx="6" cy="6" r="4.2" fill="none" stroke="var(--ink-soft)" strokeWidth="1.8" />,
};

export function Status({ tone, children }: { tone: Tone; children: React.ReactNode }) {
  return <span className="status small"><svg viewBox="0 0 12 12" aria-hidden>{SHAPES[tone]}</svg>{children}</span>;
}

export function Severity({ alarm }: { alarm: Pick<Alarm, "severity"> }) {
  const { t } = useI18n();
  return <Status tone={alarm.severity === "info" ? "off" : alarm.severity}>{t.severity[alarm.severity]}</Status>;
}

export function useErrorText() {
  const { t } = useI18n();
  return (error: unknown) => {
    const detail = error instanceof ApiError && typeof error.detail === "string" ? error.detail : "";
    if (detail in t.server) return t.server[detail as keyof typeof t.server];
    const status = error instanceof ApiError ? error.status : 0;
    return { 403: t.errors.forbidden, 404: t.errors.notFound, 409: t.errors.conflict, 422: t.errors.invalid, 429: t.errors.tooMany }[status] ?? t.errors.network;
  };
}

export function Pending({ error }: { error?: unknown }) {
  const { t } = useI18n();
  const text = useErrorText();
  return error ? <p className="notice" role="alert">{text(error)}</p> : <p className="soft" role="status">{t.loading}</p>;
}

/** One headline value. Percent-full readings are drawn as the vessel they describe. */
export function Gauge({ item, spec, live }: { item: Latest; spec?: MetricSpec; live: boolean }) {
  const { t, lang, reading } = useI18n();
  const good = item.quality === "good";
  const text = good ? reading(spec, item) : t.quality[item.quality as "out_of_range" | "sensor_fault"];
  const vessel = good && item.value !== null && ["level_pct", "fill_pct"].includes(item.metric);
  return (
    <div className={`gauge${live ? "" : " stale"}${good ? "" : " wordy"}`}>
      {vessel && <span className="vessel" aria-hidden><i style={{ height: `${item.value}%` }} /></span>}
      <div>
        <b className="num"><bdi>{text}</bdi></b>
        <span className="soft small">{spec?.[lang] ?? item.metric}{item.channel && `${t.comma}${t.channel(item.channel)}`}</span>
      </div>
    </div>
  );
}
