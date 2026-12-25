"use client";

import { useSearchParams } from "next/navigation";
import { Suspense, useEffect, useState } from "react";
import { Qr } from "@/components/qr";
import { Pending } from "@/components/ui";
import { useApi } from "@/lib/api";
import { useI18n } from "@/lib/i18n";
import type { Asset, Site } from "@/lib/types";

export default function LabelsPage() {
  return <Suspense><Labels /></Suspense>;
}

function Labels() {
  const { t, pick } = useI18n();
  const assets = useApi<Asset[]>("assets");
  const sites = useApi<Site[]>("sites").data ?? [];
  const only = useSearchParams().get("asset");
  const [origin, setOrigin] = useState("");
  useEffect(() => setOrigin(window.location.origin), []);
  if (!assets.data) return <Pending error={assets.error} />;
  const local = /^https?:\/\/(localhost|127\.)/.test(origin);
  return (
    <>
      <div className="row between noprint"><h1>{t.labels}</h1><button className="primary" onClick={() => window.print()}>{t.print}</button></div>
      <p className="soft noprint">{t.labelsHint}</p>
      {local && <p className="notice noprint">{t.labelsLocal(origin)}</p>}
      <div className="labels">{origin && assets.data.filter((a) => !only || a.id === only).map((a) => {
        const site = sites.find((s) => s.id === a.site_id);
        return (
          <div className="label" key={a.id}>
            <Qr text={`${origin}/assets/${a.id}`} label={pick(a, "name")} />
            <div><strong lang="en" dir="ltr">{a.name_en}</strong><strong lang="ar" dir="rtl">{a.name_ar}</strong><span className="small">{site && pick(site, "name")}</span></div>
          </div>
        );
      })}</div>
    </>
  );
}
