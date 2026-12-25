"use client";

import { useRouter, useSearchParams } from "next/navigation";
import { useEffect, useState } from "react";
import { Duration, Field, Names, readDuration, text, useSubmit } from "@/components/form";
import { JoinFields } from "@/components/link";
import { Pending } from "@/components/ui";
import { call, useApi } from "@/lib/api";
import { isNetwork } from "@/lib/bacnet";
import { useI18n } from "@/lib/i18n";
import type { Asset, Connection, Device, Family, Model, Site } from "@/lib/types";

export function DeviceForm({ device, onSaved }: { device?: Device; onSaved?: () => void }) {
  const { t, pick } = useI18n();
  const router = useRouter();
  const sites = useApi<Site[]>("sites");
  const assets = useApi<Asset[]>("assets");
  const devices = useApi<Device[]>("devices");
  const models = useApi<Model[]>("device-models");
  const connections = useApi<Connection[]>("connections");
  const families = useApi<Family[]>("device-families");
  const [modelKey, setModelKey] = useState(device?.model_key ?? "");
  const [chosenSite, setSite] = useState(device?.site_id ?? "");
  const siteId = chosenSite || (sites.data?.[0]?.id ?? "");
  const model = models.data?.find((m) => m.key === modelKey);
  const fields = model ? [...model.install_fields.required, ...model.install_fields.optional] : [];

  // "Add" beside a controller that a search found brings its place along.
  const from = useSearchParams();
  const instance = device ? null : from.get("instance");
  const [through, setThrough] = useState(device?.gateway_device_id ?? from.get("gateway") ?? "");
  // Sends its own format, directly or through a gateway or converter that passes MQTT messages on.
  const free = !!model?.free_format;
  const alone = model?.protocol === "mqtt" && !free;
  const bacnet = model?.protocol === "bacnet";
  const wired = bacnet || model?.protocol === "modbus";
  const searched = models.data?.filter((m) => m.protocol === "bacnet" && m.profile_version);
  useEffect(() => {
    if (instance && searched?.length === 1) setModelKey((now) => now || searched[0].key);
  }, [instance, searched]);
  const topic = device ? null : from.get("topic");
  const freeModel = models.data?.find((m) => m.free_format);
  useEffect(() => {
    if (topic && freeModel) setModelKey((now) => now || freeModel.key);
  }, [topic, freeModel]);

  const { busy, done, run, onSubmit, problem } = useSubmit(async (form) => {
    const install = Object.fromEntries(fields.filter((f) => text(form, f)).map((f) => [f, Number(form.get(f))]));
    const shared = {
      name_en: text(form, "name_en"), name_ar: text(form, "name_ar"), asset_id: text(form, "asset_id") || null,
      expected_interval_s: readDuration(form, "interval"), install,
      ...(wired ? { wire: { connection_id: text(form, "connection"), address: Number(form.get("unit")) } } : { gateway_device_id: text(form, "gateway") || null, ...(free ? { topic: text(form, "topic") || null } : {}) }),
    };
    if (device) {
      await call(`devices/${device.id}`, shared, "PATCH");
      onSaved?.();
    } else {
      const made = await call<Device>("devices", { ...shared, site_id: siteId, model_key: modelKey, external_id: text(form, "external_id"),
        ...(model?.needs_join_key ? { join_eui: text(form, "join_eui") || undefined, app_key: text(form, "app_key") } : {}) });
      router.push(`/devices/${made.id}`);
    }
  });

  if (!sites.data || !assets.data || !devices.data || !models.data || !families.data || !connections.data)
    return <Pending error={sites.error ?? assets.error ?? devices.error ?? models.error ?? families.error ?? connections.error} />;
  const gateways = devices.data.filter((g) => g.family_key === "gateway" && g.id !== device?.id);

  return (
    <form className="form" onSubmit={onSubmit}>
      {!device && (
        <>
          <Field label={t.model} hint={t.onlyProfiled}>
            <select required value={modelKey} onChange={(e) => setModelKey(e.target.value)}>
              <option value="">{t.chooseModel}</option>
              {families.data.map((f) => (
                <optgroup key={f.key} label={pick(f, "name")}>
                  {models.data!.filter((m) => m.family_key === f.key && m.profile_version).map((m) => <option key={m.key} value={m.key}>{pick(m, "name")}</option>)}
                </optgroup>
              ))}
            </select>
          </Field>
          <Field label={t.identifier} hint={t.identifierHint}><input name="external_id" required maxLength={64} pattern="[A-Za-z0-9._:\-]+" dir="ltr" defaultValue={instance ? `bacnet-${instance}` : from.get("identifier") ?? undefined} /></Field>
        </>
      )}
      <Names en={device?.name_en} ar={device?.name_ar} />
      {!device && model?.needs_join_key && <JoinFields />}
      {!device && sites.data.length > 1 && (
        <Field label={t.site}><select value={siteId} onChange={(e) => setSite(e.target.value)}>{sites.data.map((s) => <option key={s.id} value={s.id}>{pick(s, "name")}</option>)}</select></Field>
      )}
      <Field label={t.asset}>
        <select name="asset_id" key={siteId} defaultValue={device?.asset_id ?? ""}>
          <option value="">{t.none}</option>
          {assets.data.filter((a) => a.site_id === siteId).map((a) => <option key={a.id} value={a.id}>{pick(a, "name")}</option>)}
        </select>
      </Field>
      {wired ? (
        <>
          <Field label={t.siteConnection} hint={connections.data.length ? undefined : t.noConnections}>
            <select name="connection" key={modelKey} required defaultValue={device?.wire?.connection_id ?? from.get("connection") ?? ""}>
              <option value="">{t.chooseConnection}</option>
              {gateways.map((g) => (
                <optgroup key={g.id} label={pick(g, "name")}>
                  {connections.data!.filter((c) => c.gateway_device_id === g.id && isNetwork(c) === bacnet).map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}
                </optgroup>
              ))}
            </select>
          </Field>
          <Field label={bacnet ? t.deviceNumber : t.unit} hint={bacnet ? t.deviceNumberHint : t.unitHint}>
            <input name="unit" type="number" required min={bacnet ? 0 : 1} max={bacnet ? 4194302 : 255} defaultValue={device?.wire?.address ?? instance ?? undefined} dir="ltr" />
          </Field>
        </>
      ) : !alone && <Field label={t.through} hint={free ? t.throughHint : undefined}>
        <select name="gateway" value={through} onChange={(e) => setThrough(e.target.value)}>
          <option value="">{free ? t.ownLogin : t.direct}</option>
          {(free ? devices.data.filter((g) => g.carries && g.id !== device?.id) : gateways.filter((g) => !g.carries)).map((g) => <option key={g.id} value={g.id}>{pick(g, "name")}</option>)}
        </select>
      </Field>}
      {free && through && <Field label={t.topic} hint={t.topicHint}><input name="topic" required maxLength={200} dir="ltr" pattern="[^+#\|\/]([^+#\|]*[^+#\|\/])?" defaultValue={device?.topic ?? topic ?? undefined} /></Field>}
      <Duration name="interval" label={t.interval} seconds={device?.expected_interval_s ?? 600} min={0.01} />
      {fields.length > 0 && (
        <fieldset key={modelKey}>
          <legend>{t.install}</legend>
          <p className="soft small">{t.installHint}</p>
          <div className="form">
            {fields.map((f) => <Field key={f} label={t.installFields[f] ?? f}><input name={f} type="number" min="0" step="any" defaultValue={device?.install[f]} dir="ltr" /></Field>)}
          </div>
        </fieldset>
      )}
      <div className="wide row">
        <button className="primary" disabled={busy}>{device ? t.save : t.addDevice}</button>
        {device && done && <span role="status">{t.saved}</span>}
        {problem}
      </div>
      {device && !device.last_seen_at && (
        <div className="wide row">
          <button type="button" disabled={busy} onClick={() => run(async () => { await call(`devices/${device.id}`, undefined, "DELETE"); router.push("/devices"); })}>{t.delete}</button>
          <span className="soft small">{t.neverReported}</span>
        </div>
      )}
    </form>
  );
}
