// Keeps the technician's page usable without signal, and shows notifications while the page is closed.
// It stores only the empty page. Jobs and unsent work are kept by lib/phone.ts, and API answers never pass through here.
const CACHE = "jobs-page";
const PAGE = "/jobs";

async function refresh() {
  const page = await fetch(PAGE, { cache: "no-store" });
  if (!page.ok || page.redirected) return;
  const cache = await caches.open(CACHE);
  const html = await page.clone().text();
  const files = new Set([...html.matchAll(/\/_next\/static\/[^"'\\\s?<>)]+\.(?:js|css)/g)].map((m) => m[0]));
  const load = async (path) => {
    const kept = await cache.match(path);
    if (kept) return kept;
    const response = await fetch(path);
    if (!response.ok) throw new Error(path);
    await cache.put(path, response.clone());
    return response;
  };
  for (const path of [...files]) {
    const file = await load(path);
    if (path.endsWith(".css")) {
      const base = new URL(path, self.location.origin);
      for (const [, name] of (await file.text()).matchAll(/url\(["']?([^"')]+\.woff2)["']?\)/g)) {
        const font = new URL(name, base).pathname;
        files.add(font);
        await load(font);
      }
    }
  }
  // The page last, so that it never points at files that are not here yet.
  await cache.put(PAGE, page);
  for (const request of await cache.keys()) {
    const { pathname } = new URL(request.url);
    if (pathname !== PAGE && !files.has(pathname)) await cache.delete(request);
  }
}

self.addEventListener("install", (event) => event.waitUntil(refresh().then(() => self.skipWaiting())));
self.addEventListener("activate", (event) => event.waitUntil(self.clients.claim()));
self.addEventListener("message", (event) => event.data === "refresh" && event.waitUntil(refresh().catch(() => {})));

self.addEventListener("fetch", (event) => {
  const url = new URL(event.request.url);
  if (event.request.method !== "GET" || url.origin !== self.location.origin) return;
  if (event.request.mode === "navigate") {
    event.respondWith(fetch(event.request).catch(async () =>
      (url.pathname === PAGE && (await caches.match(PAGE))) || (await caches.match(PAGE) ? Response.redirect(PAGE) : Response.error())));
  } else if (url.pathname.startsWith("/_next/static/")) {
    event.respondWith(caches.match(url.pathname).then((kept) => kept || fetch(event.request)));
  }
});

self.addEventListener("push", (event) => {
  const message = event.data?.json() ?? {};
  event.waitUntil(self.registration.showNotification(message.title ?? "", {
    body: message.body, lang: message.lang, dir: message.lang === "ar" ? "rtl" : "ltr", icon: "/icon-192.png", data: message.url,
  }));
});

self.addEventListener("notificationclick", (event) => {
  event.notification.close();
  const url = new URL(event.notification.data ?? PAGE, self.location.origin);
  if (url.origin !== self.location.origin) return;
  event.waitUntil(self.clients.matchAll({ type: "window" }).then(async (open) => {
    const [page] = open;
    if (!page) return self.clients.openWindow(url.href);
    await page.focus();
    return page.navigate(url.href);
  }));
});
