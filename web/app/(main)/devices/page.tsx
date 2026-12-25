"use client";

import Link from "next/link";
import { useState } from "react";
import { Pending, Status } from "@/components/ui";
import { useApi } from "@/lib/api";
import { useI18n } from "@/lib/i18n";
import { PROTOCOLS } from "@/lib/labels";
import type { Device, Family, Me } from "@/lib/types";

export default function DevicesPage() {
  const { t, pick, time } = useI18n();
  const devices = useApi<Device[]>("devices", ["telemetry"]);
  const families = useApi<Family[]>("device-families");
  const me = useApi<Me>("auth/me").data;
  const [search, setSearch] = useState("");
  const [family, setFamily] = useState("");
  const [protocol, setProtocol] = useState("");
  const [status, setStatus] = useState("");
  if (!devices.data || !families.data) return <Pending error={devices.error ?? families.error} />;

  const words = search.trim().toLowerCase();
  const shown = devices.data.filter((d) =>
    (!family || d.family_key === family) && (!protocol || d.protocol === protocol) && (!status || d.online === (status === "online"))
    && [d.name_en, d.name_ar, d.external_id, d.asset_en ?? "", d.asset_ar ?? ""].some((v) => v.toLowerCase().includes(words)));

  return (
    <>
      <div className="row between">
        <h1>{t.nav.devices}</h1>
        {me && ["admin", "manager"].includes(me.role) && <Link className="button" href="/devices/new">{t.addDevice}</Link>}
      </div>
      {devices.error && <Pending error={devices.error} />}
      <div className="row">
        <input type="search" className="grow" placeholder={t.search} aria-label={t.search} value={search} onChange={(e) => setSearch(e.target.value)} />
        <select aria-label={t.family} value={family} onChange={(e) => setFamily(e.target.value)}>
          <option value="">{t.family}: {t.all}</option>
          {families.data.map((f) => <option key={f.key} value={f.key}>{pick(f, "name")}</option>)}
        </select>
        <select aria-label={t.protocol} value={protocol} onChange={(e) => setProtocol(e.target.value)}>
          <option value="">{t.protocol}: {t.all}</option>
          {Object.entries(PROTOCOLS).map(([key, name]) => <option key={key} value={key}>{name}</option>)}
        </select>
        <select aria-label={t.status} value={status} onChange={(e) => setStatus(e.target.value)}>
          <option value="">{t.status}: {t.all}</option>
          <option value="online">{t.online}</option>
          <option value="offline">{t.offline}</option>
        </select>
      </div>
      <section className="panel">
        {!shown.length ? <p>{t.noMatches}</p> : (
          <div className="scroll"><table>
            <thead><tr>{[t.device, t.status, t.lastSeen, t.asset, t.model, t.protocol].map((h) => <th key={h}>{h}</th>)}</tr></thead>
            <tbody>{shown.map((d) => (
              <tr key={d.id}>
                <td><Link href={`/devices/${d.id}`}>{pick(d, "name")}</Link><div className="soft small"><bdi>{d.external_id}</bdi></div></td>
                <td><Status tone={d.online ? "good" : "off"}>{d.online ? t.online : t.offline}</Status></td>
                <td className="num"><bdi>{d.last_seen_at ? time(d.last_seen_at, d.timezone) : t.never}</bdi></td>
                <td>{pick(d, "asset")}</td>
                <td>{pick(d, "model")}</td>
                <td>{PROTOCOLS[d.protocol]}</td>
              </tr>
            ))}</tbody>
          </table></div>
        )}
      </section>
    </>
  );
}
