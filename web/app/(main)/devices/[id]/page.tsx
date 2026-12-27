"use client";

import Link from "next/link";
import { useParams } from "next/navigation";
import { PointsPanel } from "@/components/bacnet";
import { HistoryPanel } from "@/components/history";
import { DeviceForm } from "@/components/device-form";
import { CollectorPanel } from "@/components/collector";
import { CommandPanel } from "@/components/commands";
import { LinkPanel } from "@/components/link";
import { BehindPanel, MessagePoints, MqttPanel, SharesPanel } from "@/components/mqtt";
import { CheckPanel, WirePanel } from "@/components/wired";
import { ReplacePanel, RetirePanel } from "@/components/replace";
import { Pending, Status } from "@/components/ui";
import { useApi } from "@/lib/api";
import { useI18n } from "@/lib/i18n";
import { PROTOCOLS } from "@/lib/labels";
import type { Device, EarlyWarnings, Me, MetricSpec, RawEvent, Rule } from "@/lib/types";

export default function DevicePage() {
  const { id } = useParams<{ id: string }>();
  const { t, lang, pick, number, time, date, reading } = useI18n();
  const device = useApi<Device>(`devices/${id}`, ["telemetry"]);
  const all = useApi<Device[]>("devices");
  const metrics = useApi<Record<string, MetricSpec>>("metrics");
  const rules = useApi<Rule[]>("rules");
  const me = useApi<Me>("auth/me").data;
  // Raw messages are for those who install and repair.
  const raw = useApi<RawEvent[]>(me && me.role !== "viewer" ? `devices/${id}/raw-events?limit=10` : null, ["telemetry"]);
  const early = useApi<EarlyWarnings>(`early-warnings?device_id=${id}`, ["notification"]);
  const d = device.data;
  if (!d || !metrics.data) return <Pending error={device.error ?? metrics.error} />;
  const canManage = me && !d.retired_at && ["admin", "manager"].includes(me.role);
  const gateway = all.data?.find((g) => g.id === d.gateway_device_id);

  return (
    <>
      <div>
        <h1>{pick(d, "name")}</h1>
        <p className="row soft">
          <Status tone={d.online && !d.retired_at ? "good" : "off"}>{d.retired_at ? t.account.retiredOn(date(d.retired_at, d.timezone)) : d.online ? t.online : t.offline}</Status>
          <span>{t.lastSeen} <bdi className="num">{d.last_seen_at ? time(d.last_seen_at, d.timezone) : t.never}</bdi></span>
          <span>{pick(d, "site")}{d.asset_en && `${t.comma}${pick(d, "asset")}`}</span>
        </p>
      </div>
      {d.retired_at && <p className="notice">{t.reason}: {d.retire_reason}</p>}
      {!d.retired_at && d.model_status === "simulated" && <p className="notice small">{t.simulatedNote} <Link href={`/catalogue/${d.model_key}`}>{t.whatIsMissing}</Link></p>}
      {!!early.data?.items.length && !d.retired_at && <p className="notice small">{early.data.items.map((w) => t.early.says[w.kind][w.rising ? "up" : "down"](metrics.data![w.metric]![lang])).join(t.comma)}. <Link href="/early">{t.early.title}</Link></p>}
      {device.error && <Pending error={device.error} />}

      {!d.retired_at && !d.last_seen_at && !d.joins && !d.wire && !d.collects && !d.connects && !d.topic && <p className="notice">{t.waiting}</p>}

      {!d.retired_at && <>{d.joins && <LinkPanel device={d} gateway={gateway} canManage={!!canManage} />}
      {d.wire && <WirePanel device={d} link={d.wire} gateway={gateway} />}
      {d.wire && d.mappable && canManage && <PointsPanel key={`${d.wire.connection_id}/${d.wire.address}`} device={d} metrics={metrics.data} onSaved={device.reload} />}
      {d.connects && <MqttPanel device={d} canManage={!!canManage} />}
      {d.topic && <BehindPanel device={d} gateway={gateway} />}
      {!d.wire && d.mappable && canManage && <MessagePoints key={d.topic} device={d} metrics={metrics.data} onSaved={device.reload} />}
      {d.receives && <SharesPanel device={d} metrics={metrics.data} canManage={!!canManage} />}
      {d.collects && <CollectorPanel device={d} canManage={!!canManage} />}</>}

      <HistoryPanel device={d} metrics={metrics.data} rules={rules.data ?? []} />

      <div className="two">
        <section className="panel">
          <h2>{t.currentReadings}</h2>
          <div className="scroll"><table>
            <thead><tr><th>{t.reading}</th><th>{t.value}</th><th>{t.time}</th></tr></thead>
            <tbody>{d.latest.map((l) => (
              <tr key={l.metric + l.channel}>
                <td>{metrics.data![l.metric]?.[lang] ?? l.metric}{l.channel && `${t.comma}${t.channel(l.channel)}`}</td>
                <td className="num">{l.value !== null && <bdi>{reading(metrics.data![l.metric], l)}</bdi>}{l.quality !== "good" && <div><Status tone="warning">{t.quality[l.quality]}</Status></div>}</td>
                <td className="num soft"><bdi>{time(l.observed_at, d.timezone)}</bdi></td>
              </tr>
            ))}</tbody>
          </table></div>
        </section>
        <section className="panel">
          <h2>{t.connection}</h2>
          <dl className="facts">
            <div><dt>{t.model}</dt><dd><Link href={`/catalogue/${d.model_key}`}>{pick(d, "model")}</Link></dd></div>
            <div><dt>{t.protocol}</dt><dd>{PROTOCOLS[d.protocol]}</dd></div>
            <div><dt>{t.identifier}</dt><dd><bdi>{d.external_id}</bdi></dd></div>
            <div><dt>{t.through}</dt><dd>{gateway ? <Link href={`/devices/${gateway.id}`}>{pick(gateway, "name")}</Link> : t.direct}</dd></div>
            <div><dt>{t.profile}</dt><dd>{t.profileVersion(d.profile_version)}</dd></div>
            {d.earlier_units.length > 0 && <div><dt>{t.earlierUnits}</dt><dd>{d.earlier_units.map((u) => <div key={u.until}><bdi>{u.external_id}</bdi> <span className="soft small">{t.untilDay(date(u.until, d.timezone))}{t.comma}{u.reason}</span></div>)}</dd></div>}
            <div><dt>{t.interval}</dt><dd>{t.duration(d.expected_interval_s)}</dd></div>
          </dl>
        </section>
      </div>

      {!d.retired_at && d.commands.length > 0 && me && <CommandPanel device={d} metrics={metrics.data} role={me.role} onChange={device.reload} />}

      {me && !d.retired_at && (d.wire ? !d.mappable || d.points.length > 0 : d.mappable && d.points.length > 0) && <CheckPanel device={d} metrics={metrics.data} canTest={me.role !== "viewer"} />}

      {canManage && <details className="panel"><summary>{t.editDevice}</summary><DeviceForm key={d.id} device={d} onSaved={device.reload} /></details>}

      {canManage && !d.collects && <ReplacePanel device={d} onSaved={device.reload} />}

      {canManage && <RetirePanel device={d} onSaved={device.reload} />}

      {raw.data && <section className="panel">
        <h2>{t.recentMessages}</h2>
        <div className="scroll"><table>
          <thead><tr><th>{t.received}</th><th>{t.result}</th><th>{t.repeats}</th><th>{t.message}</th></tr></thead>
          <tbody>{raw.data.map((r) => (
            <tr key={r.id}>
              <td className="num"><bdi>{time(r.received_at, d.timezone)}</bdi></td>
              <td>{r.status === "accepted" ? <Status tone="good">{t.accepted}</Status> : <Status tone="warning">{t.rejected}</Status>}</td>
              <td className="num">{number(r.duplicate_count)}</td>
              <td><details><summary>{t.show}</summary><pre>{r.error && `${r.error}\n`}{r.topic}{"\n"}{r.payload}</pre></details></td>
            </tr>
          ))}</tbody>
        </table></div>
      </section>}
    </>
  );
}
