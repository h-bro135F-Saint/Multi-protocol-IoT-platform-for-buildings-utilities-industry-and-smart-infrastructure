"use client";

import Link from "next/link";
import { Gauge, Pending, Severity, Status } from "@/components/ui";
import { useApi } from "@/lib/api";
import { useI18n } from "@/lib/i18n";
import type { Alarm, Device, Family, MetricSpec, Overview } from "@/lib/types";

export default function OverviewPage() {
  const { t, pick, number, time } = useI18n();
  const overview = useApi<Overview>("overview", ["telemetry", "alarm", "work_order"]);
  const devices = useApi<Device[]>("devices", ["telemetry"]);
  const alarms = useApi<Alarm[]>("alarms?status=open", ["alarm"]);
  const families = useApi<Family[]>("device-families");
  const metrics = useApi<Record<string, MetricSpec>>("metrics");
  const o = overview.data;
  const failed = overview.error ?? devices.error ?? families.error ?? metrics.error;
  if (!o || !devices.data || !families.data || !metrics.data) return <Pending error={failed} />;

  return (
    <>
      {failed ? <Pending error={failed} /> : !o.ingestion_running && <p className="notice" role="alert">{t.ingestionDown}</p>}
      <h1>{o.alarms.open ? t.openAlarms(o.alarms.open) : t.allClear} {t.reporting(o.devices.online, o.devices.total)}</h1>

      {!!alarms.data?.length && (
        <section className="panel">
          <h2>{t.needsAttention}</h2>
          <div className="scroll"><table><tbody>
            {alarms.data.map((a) => (
              <tr key={a.id}>
                <td><Severity alarm={a} /></td>
                <td><Link href={`/devices/${a.device_id}`}>{pick(a, "rule")}: {pick(a, "asset") || pick(a, "device")}</Link></td>
                <td className="soft num"><bdi>{time(a.opened_at, a.timezone)}</bdi></td>
                <td className="soft">{t.alarmStatus[a.status]}</td>
              </tr>
            ))}
          </tbody></table></div>
        </section>
      )}

      <div className="schedule">
        {families.data.map((family) => {
          const group = devices.data!.filter((d) => d.family_key === family.key);
          return group.length > 0 && (
            <section className="family" key={family.key}>
              <h2>{pick(family, "name")}</h2>
              <div>
                {group.map((d) => (
                  <Link className="equipment" href={`/devices/${d.id}`} key={d.id}>
                    <div>
                      <span className="title">{pick(d, "name")}</span>
                      <div className="row small soft">
                        <Status tone={d.online ? "good" : "off"}>{d.online ? t.online : t.offline}</Status>
                        <span>{t.lastSeen} <bdi className="num">{d.last_seen_at ? time(d.last_seen_at, d.timezone) : t.never}</bdi></span>
                      </div>
                    </div>
                    <div className="gauges">
                      {d.headline.map((name) => d.latest.find((l) => l.metric === name)).filter((l) => l !== undefined)
                        .map((l) => <Gauge key={l.metric} item={l} spec={metrics.data![l.metric]} live={d.online} />)}
                    </div>
                  </Link>
                ))}
              </div>
            </section>
          );
        })}
      </div>

      <section className="panel">
        <h2>{t.messages24h}</h2>
        <dl className="facts num">
          <div><dt>{t.accepted}</dt><dd>{number(o.messages_24h.accepted)}</dd></div>
          <div><dt>{t.duplicates}</dt><dd>{number(o.messages_24h.duplicates)}</dd></div>
          <div><dt>{t.rejected}</dt><dd>{number(o.messages_24h.rejected)}</dd></div>
          <div><dt>{t.openJobs}</dt><dd><Link href="/work-orders">{number(o.work_orders.open)}</Link></dd></div>
          <div><dt>{t.unassigned}</dt><dd>{number(o.work_orders.unassigned)}</dd></div>
        </dl>
      </section>
    </>
  );
}
