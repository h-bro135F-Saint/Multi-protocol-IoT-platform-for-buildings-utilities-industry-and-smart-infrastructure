"use client";

import { Pending, Status } from "@/components/ui";
import { useApi } from "@/lib/api";
import { useI18n } from "@/lib/i18n";
import type { Family, Model } from "@/lib/types";

const TONES = { awaiting_datasheet: "off", simulated: "warning", certified: "good", generic: "off" } as const;

export default function CataloguePage() {
  const { t, pick } = useI18n();
  const families = useApi<Family[]>("device-families");
  const models = useApi<Model[]>("device-models");
  if (!families.data || !models.data) return <Pending error={families.error ?? models.error} />;
  return (
    <>
      <div><h1>{t.nav.catalogue}</h1><p className="soft">{t.catalogueIntro}</p></div>
      {families.data.map((f) => (
        <section className="panel" key={f.key}>
          <h2>{pick(f, "name")}</h2>
          <div className="scroll"><table>
            <thead><tr><th style={{ width: "50%" }}>{t.model}</th><th style={{ width: "25%" }}>{t.listedInterfaces}</th><th>{t.status}</th></tr></thead>
            <tbody>{models.data!.filter((m) => m.family_key === f.key).map((m) => (
              <tr key={m.key}>
                <td>{pick(m, "name")}{m.note && <div className="soft small">{m.note.startsWith("Public") ? t.doubt : t.vendorApi}</div>}</td>
                <td>{m.listed_protocols.length ? <bdi>{m.listed_protocols.join(", ")}</bdi> : <span className="soft">{t.notListed}</span>}</td>
                <td><Status tone={TONES[m.status]}>{t.modelStatus[m.status]}</Status></td>
              </tr>
            ))}</tbody>
          </table></div>
        </section>
      ))}
    </>
  );
}
