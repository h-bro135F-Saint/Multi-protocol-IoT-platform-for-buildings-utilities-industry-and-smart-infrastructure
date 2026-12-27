"use client";

import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { call, useApi } from "@/lib/api";
import { setLanguage, useI18n } from "@/lib/i18n";
import { forgetMe, useMe } from "@/lib/me";
import { forget, unsent } from "@/lib/phone";
import { switchOff } from "@/lib/push";

const PLANNING = ["/maintenance", "/early", "/programmes", "/collection"];

export default function Shell({ children }: { children: React.ReactNode }) {
  const { t, lang, pick } = useI18n();
  const path = usePathname();
  const router = useRouter();
  const me = useMe();
  const unread = useApi<{ unread: number }>("notifications", ["notification"]).data?.unread ?? 0;
  const [left, setLeft] = useState(0);
  const technician = me?.role === "technician";
  const links = [
    ...(technician ? [["/jobs", t.nav.jobs]] : []),
    ["/", t.nav.overview], ["/devices", t.nav.devices], ["/assets", t.nav.assets], ["/alarms", t.nav.alarms],
    ...(technician ? [] : [["/rules", t.nav.rules]]), ["/work-orders", t.nav.workOrders],
    ...(technician ? [] : [["/maintenance", t.planning.title], ["/reports", t.reports.title], ["/catalogue", t.nav.catalogue]]),
    ...(me?.role === "admin" ? [["/people", t.account.people]] : []),
  ];
  const current = (href: string) => (href === "/" ? path === "/" : href === "/maintenance" ? PLANNING.some((p) => path.startsWith(p)) : path.startsWith(href));

  useEffect(() => {
    if (!("serviceWorker" in navigator) || process.env.NODE_ENV !== "production") return;
    void navigator.serviceWorker.register("/sw.js").then(() => navigator.serviceWorker.ready)
      .then((worker) => worker.active?.postMessage("refresh")).catch(() => {});
  }, []);

  // The server refuses everything else until it is set up.
  useEffect(() => { if (me?.two_step_needed && path !== "/account") router.replace("/account"); }, [me?.two_step_needed, path, router]);

  async function signOut(anyway = false) {
    const waiting = me && !anyway ? await unsent(me.id) : 0;
    setLeft(waiting);
    if (waiting) return;
    // Without signal the session cannot be ended on the server, so nothing is thrown away either.
    await switchOff().catch(() => {});
    await call("auth/logout", {});
    if (me) await forget(me.id).catch(() => {});
    forgetMe();
    window.location.assign("/login");
  }

  return (
    <>
      <header className="bar">
        <div>
          <strong>{me ? pick(me, "tenant") : t.product}</strong>
          <nav>{links.map(([href, label]) => <Link key={href} href={href} aria-current={current(href) ? "page" : undefined}>{label}</Link>)}</nav>
          <Link className="bell" href="/notifications" aria-current={current("/notifications") ? "page" : undefined}>{t.nav.notifications}{unread > 0 && <b className="num" aria-label={t.unread}>{unread > 99 ? "99+" : unread}</b>}</Link>
          <button className="plain" lang={lang === "ar" ? "en" : "ar"} onClick={() => setLanguage(lang === "ar" ? "en" : "ar")}>{t.switchLanguage}</button>
          {me && <Link href="/account" aria-current={current("/account") ? "page" : undefined}>{t.account.title}</Link>}
          <button className="plain" onClick={() => void signOut().catch(() => {})}>{t.signOut}</button>
        </div>
      </header>
      {left > 0 && <div className="notice row between unsent" role="alert"><span>{t.unsentWork(left)}</span>
        <span className="row"><button onClick={() => setLeft(0)}>{t.stay}</button><button onClick={() => void signOut(true).catch(() => {})}>{t.signOutAnyway}</button></span></div>}
      <main>{children}</main>
    </>
  );
}
