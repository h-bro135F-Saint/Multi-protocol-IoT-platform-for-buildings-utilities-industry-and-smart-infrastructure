"use client";

import Link from "next/link";
import { useParams } from "next/navigation";
import { Pending, Status } from "@/components/ui";
import { useApi } from "@/lib/api";
import { useI18n } from "@/lib/i18n";
import { MODEL_TONES, PROTOCOLS } from "@/lib/labels";
import type { Device, MetricSpec, ModelDetail } from "@/lib/types";

const TONES = { done: "good", simulated: "warning", blocked: "off", not_needed: "off" } as const;

export default function ModelPage() {
  const { key } = useParams<{ key: string }>();
  const { t, lang, pick, reading } = useI18n();
  const model = useApi<ModelDetail>(`device-models/${key}`);
  const metrics = useApi<Record<string, MetricSpec>>("metrics");
  const devices = useApi<Device[]>("devices").data?.filter((d) => d.model_key === key) ?? [];
  const m = model.data;
  if (!m || !metrics.data) return <Pending error={model.error ?? metrics.error} />;
  const show = (metric: string, value: number) => reading(metrics.data![metric], { value, unit: metrics.data![metric].unit });

  return (
    <>
      <div>
        <h1>{pick(m, "name")}</h1>
        <p className="row soft">
          <Status tone={MODEL_TONES[m.status]}>{t.modelStatus[m.status]}</Status>
          <bdi>{m.listed_protocols.join(", ")}</bdi>
          {m.page && <a href={m.page} target="_blank" rel="noreferrer">{t.publicPage}</a>}
        </p>
      </div>
      {m.status === "simulated" && <p className="notice">{t.modelSimulated(PROTOCOLS[m.protocol!])}</p>}

      <div className="two">
        {m.measures && (
          <section className="panel stack">
            <h2>{t.measuresList}</h2>
            {m.mapped ? <p>{t.measuresMapped}</p> : <ul className="plainlist">{m.measures.map((name) => (
              <li key={name}>{metrics.data![name][lang]}{metrics.data![name].unit && <span className="soft"> (<bdi>{metrics.data![name].unit}</bdi>)</span>}</li>
            ))}</ul>}
            {m.commands!.length > 0 && <><h2>{t.remoteCommands}</h2>
              <ul className="plainlist">{m.commands!.map((c) => (
                <li key={c.kind}>{metrics.data![c.metric][lang]}: <bdi>{c.options ? c.options.map((o) => show(c.metric, o)).join(t.comma) : t.fromTo(show(c.metric, c.min!), show(c.metric, c.max!))}</bdi></li>
              ))}</ul></>}
          </section>
        )}
        {m.missing && m.missing.length > 0 && (
          <section className="panel stack">
            <h2>{t.missingDocuments}</h2>
            <ul>{m.missing.map((d) => <li key={d.en}>{d[lang]}</li>)}</ul>
            {m.questions!.length > 0 && <><h2>{t.vendorQuestions}</h2><ul>{m.questions!.map((q) => <li key={q.en}>{q[lang]}</li>)}</ul></>}
          </section>
        )}
      </div>

      {m.checks && (
        <section className="panel">
          <h2>{t.supportChecks}</h2>
          <div className="scroll"><table className="wrap"><tbody>{Object.entries(m.checks).map(([check, state]) => (
            <tr key={check}><td>{t.checkNames[check]}</td><td><Status tone={TONES[state]}>{t.checkStates[state]}</Status></td></tr>
          ))}</tbody></table></div>
        </section>
      )}

      {m.guide && (
        <section className="panel stack">
          <h2>{t.guide}</h2>
          <p className="soft small">{t.guideNote}</p>
          {(["install", "check", "diagnose", "replace"] as const).map((part) => (
            <details key={part} open={part === "install"}><summary>{t.guideParts[part]}</summary>
              <ol>{m.guide![part].map((s) => <li key={s.en}>{s[lang]}</li>)}</ol>
            </details>
          ))}
        </section>
      )}

      {devices.length > 0 && (
        <section className="panel">
          <h2>{t.yourDevices}</h2>
          <ul className="plainlist">{devices.map((d) => <li key={d.id}><Link href={`/devices/${d.id}`}>{pick(d, "name")}</Link></li>)}</ul>
        </section>
      )}
    </>
  );
}
