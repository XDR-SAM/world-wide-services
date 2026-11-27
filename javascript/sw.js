const CACHE_NAME = "wws-portal-v2";
const OFFLINE_URL = "/offline.html";

self.addEventListener("install", (event) => {
  event.waitUntil(
    caches.open(CACHE_NAME).then((cache) => cache.add(OFFLINE_URL))
  );
  self.skipWaiting();
});

self.addEventListener("activate", (event) => {
  event.waitUntil(
    (async () => {
      // Drop old caches from previous SW versions so the offline page
      // stays in sync with the branded one currently shipped.
      const names = await caches.keys();
      await Promise.all(
        names.filter((n) => n !== CACHE_NAME).map((n) => caches.delete(n))
      );
      await self.clients.claim();
    })()
  );
});

self.addEventListener("fetch", (event) => {
  // Only intercept navigations under /portal/* — marketing pages get zero
  // interference, so a brief Vercel deploy blip never shows "offline" to
  // public visitors.
  if (event.request.mode !== "navigate") return;
  const url = new URL(event.request.url);
  if (!url.pathname.startsWith("/portal/")) return;

  event.respondWith(
    (async () => {
      try {
        // 10-second timeout: a real Vercel deploy restart takes 2-3s, so
        // any transient edge error resolves well within the window and
        // the user still sees the real portal page.
        const controller = new AbortController();
        const timer = setTimeout(() => controller.abort(), 10_000);
        const response = await fetch(event.request, { signal: controller.signal });
        clearTimeout(timer);
        return response;
      } catch (err) {
        // Only fall back to the branded offline page when the browser
        // itself reports we're genuinely offline. On a transient fetch
        // error while still online, let the browser surface its own
        // error — the user retries and the network comes back.
        if (self.navigator && self.navigator.onLine === false) {
          const cache = await caches.open(CACHE_NAME);
          const cached = await cache.match(OFFLINE_URL);
          if (cached) return cached;
        }
        throw err;
      }
    })()
  );
});

self.addEventListener("push", (event) => {
  const data = event.data ? event.data.json() : {};
  const title = data.title || "WWS Portal";
  const options = {
    body: data.message || "You have a new notification",
    icon: "/icon-192x192.png",
    badge: "/icon-192x192.png",
    data: { url: data.url || "/portal/client" },
  };
  event.waitUntil(self.registration.showNotification(title, options));
});

self.addEventListener("notificationclick", (event) => {
  event.notification.close();
  const url = event.notification.data?.url || "/portal/client";
  event.waitUntil(clients.openWindow(url));
});
