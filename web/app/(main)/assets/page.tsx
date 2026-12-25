"use client";

import Link from "next/link";
import { useState } from "react";
import { Field, Names, text, useSubmit } from "@/components/form";
import { Pending, Status } from "@/components/ui";
import { call, useApi } from "@/lib/api";
import { useI18n } from "@/lib/i18n";
import type { Asset, Device, Me, Site } from "@/lib/types";

export default function AssetsPage() {
  const { t, pick } = useI18n();
  const sites = useApi<Site[]>("sites");
  const assets = useApi<Asset[]>("assets");
  const devices = useApi<Device[]>("devices", ["telemetry"]);
  const me = useApi<Me>("auth/me").data;
  const remove = useSubmit(async () => {});
  if (!sites.data || !assets.data || !devices.data) return <Pending error={sites.error ?? assets.error ?? devices.error} />;
  const manage = !!me && ["admin", "manager"].includes(me.role);

  const deviceList = (list: Device[]) => list.map((d) => (
    <li key={d.id} className="row"><Link href={`/devices/${d.id}`}>{pick(d, "name")}</Link><Status tone={d.online ? "good" : "off"}>{d.online ? t.online : t.offline}</Status></li>
  ));
  const branch = (site: Site, parent: string | null): React.ReactNode => {
    const children = assets.data!.filter((a) => a.site_id === site.id && a.parent_id === parent);
    return children.map((a) => {
      const own = devices.data!.filter((d) => d.asset_id === a.id);
      const empty = !own.length && !assets.data!.some((c) => c.parent_id === a.id);
      return (
        <li key={a.id}>
          <div className="row"><Link href={`/assets/${a.id}`}><strong>{pick(a, "name")}</strong></Link><span className="soft small">{t.assetTypes[a.asset_type] ?? a.asset_type}</span>
            {manage && empty && <button className="plain small" disabled={remove.busy} aria-label={`${t.delete}: ${pick(a, "name")}`}
              onClick={() => remove.run(async () => { await call(`assets/${a.id}`, undefined, "DELETE"); await assets.reload(); })}>{t.delete}</button>}
          </div>
          <ul>{deviceList(own)}{branch(site, a.id)}</ul>
        </li>
      );
    });
  };

  return (
    <>
      <div className="row between"><h1>{t.nav.assets}</h1>{assets.data.length > 0 && <Link href="/assets/labels">{t.labels}</Link>}</div>
      {remove.problem}
      {sites.data.map((site) => {
        const loose = devices.data!.filter((d) => d.site_id === site.id && !d.asset_id);
        return (
          <section className="panel tree" key={site.id}>
            <h2>{pick(site, "name")}</h2>
            <ul>
              {branch(site, null)}
              {loose.length > 0 && <li><strong>{t.noAssetDevices}</strong><ul>{deviceList(loose)}</ul></li>}
            </ul>
          </section>
        );
      })}
      {manage && <section className="panel"><h2>{t.addAsset}</h2><AssetForm sites={sites.data} assets={assets.data} onSaved={assets.reload} /></section>}
    </>
  );
}

function AssetForm({ sites, assets, onSaved }: { sites: Site[]; assets: Asset[]; onSaved: () => Promise<void> }) {
  const { t, pick } = useI18n();
  const [siteId, setSite] = useState(sites[0]?.id ?? "");
  const [round, setRound] = useState(0);
  const { busy, onSubmit, problem } = useSubmit(async (form) => {
    await call("assets", {
      site_id: siteId, parent_id: text(form, "parent") || null, asset_type: text(form, "type"),
      name_en: text(form, "name_en"), name_ar: text(form, "name_ar"),
    });
    await onSaved();
    setRound(round + 1);
  });
  return (
    <form className="form" onSubmit={onSubmit} key={round}>
      <Names />
      <Field label={t.assetType}><select name="type">{Object.entries(t.assetTypes).map(([key, name]) => <option key={key} value={key}>{name}</option>)}</select></Field>
      {sites.length > 1 && <Field label={t.site}><select value={siteId} onChange={(e) => setSite(e.target.value)}>{sites.map((s) => <option key={s.id} value={s.id}>{pick(s, "name")}</option>)}</select></Field>}
      <Field label={t.insideOf}>
        <select name="parent" key={siteId}><option value="">{t.topLevel}</option>{assets.filter((a) => a.site_id === siteId).map((a) => <option key={a.id} value={a.id}>{pick(a, "name")}</option>)}</select>
      </Field>
      <div className="wide row"><button className="primary" disabled={busy}>{t.addAsset}</button>{problem}</div>
    </form>
  );
}
