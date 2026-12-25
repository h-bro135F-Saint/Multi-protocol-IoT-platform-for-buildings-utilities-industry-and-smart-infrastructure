"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { call, useApi } from "@/lib/api";
import { setLanguage, useI18n } from "@/lib/i18n";
import type { Me } from "@/lib/types";

export default function Shell({ children }: { children: React.ReactNode }) {
  const { t, lang, pick } = useI18n();
  const path = usePathname();
  const me = useApi<Me>("auth/me").data;
  const links = [["/", t.nav.overview], ["/devices", t.nav.devices], ["/assets", t.nav.assets], ["/alarms", t.nav.alarms], ["/rules", t.nav.rules], ["/work-orders", t.nav.workOrders], ["/catalogue", t.nav.catalogue]];
  const current = (href: string) => (href === "/" ? path === "/" : path.startsWith(href));
  return (
    <>
      <header className="bar">
        <div>
          <strong>{me ? pick(me, "tenant") : t.product}</strong>
          <nav>{links.map(([href, label]) => <Link key={href} href={href} aria-current={current(href) ? "page" : undefined}>{label}</Link>)}</nav>
          <button className="plain" lang={lang === "ar" ? "en" : "ar"} onClick={() => setLanguage(lang === "ar" ? "en" : "ar")}>{t.switchLanguage}</button>
          <button className="plain" onClick={async () => { await call("auth/logout", {}); window.location.assign("/login"); }}>{t.signOut}</button>
        </div>
      </header>
      <main>{children}</main>
    </>
  );
}
