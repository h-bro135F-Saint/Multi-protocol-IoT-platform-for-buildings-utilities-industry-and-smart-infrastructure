"use client";

import Link from "next/link";
import { Pending, Status } from "@/components/ui";
import { useApi } from "@/lib/api";
import { useI18n } from "@/lib/i18n";
import { MODEL_TONES } from "@/lib/labels";
import type { Family, Model } from "@/lib/types";

export default function CataloguePage() {
  const { t, pick, number } = useI18n();
  const families = useApi<Family[]>("device-families");
  const models = useApi<Model[]>("device-models");
  if (!families.data || !models.data) return <Pending error={families.error ?? models.error} />;
  const listed = models.data.filter((m) => m.status !== "generic" && m.status !== "prototype");
  const certified = listed.filter((m) => m.status === "certified").length;
  return (
    <>
      <div><h1>{t.nav.catalogue}</h1><p className="soft">{t.catalogueIntro(number(listed.length), number(certified))}</p></div>
      {families.data.map((f) => (
        <section className="panel" key={f.key}>
          <h2>{pick(f, "name")}</h2>
          <div className="scroll"><table>
            <thead><tr><th style={{ width: "45%" }}>{t.model}</th><th style={{ width: "30%" }}>{t.listedInterfaces}</th><th>{t.status}</th></tr></thead>
            <tbody>{models.data!.filter((m) => m.family_key === f.key).map((m) => (
              <tr key={m.key}>
                <td><Link href={`/catalogue/${m.key}`}>{pick(m, "name")}</Link></td>
                <td><bdi>{m.listed_protocols.join(", ")}</bdi></td>
                <td><Status tone={MODEL_TONES[m.status]}>{t.modelStatus[m.status]}</Status></td>
              </tr>
            ))}</tbody>
          </table></div>
        </section>
      ))}
    </>
  );
}
