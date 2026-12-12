// The web UI's service worker: it shows the browser notifications the server sends (notify/push.py), also while no page
// of the web UI is open, and a click on one opens the page it is about. It keeps nothing for offline use: without the
// server there is nothing to show anyway.
const HEADER = { "Content-Type": "application/json", "X-Requested-With": "archipelago-manager" };

self.addEventListener("install", () => self.skipWaiting());
self.addEventListener("activate", (event) => event.waitUntil(self.clients.claim()));

self.addEventListener("push", (event) => {
  let data = {};
  try {
    data = event.data ? event.data.json() : {};
  } catch {
    data = { body: event.data ? event.data.text() : "" };
  }
  event.waitUntil(self.registration.showNotification(data.title || "Archipelago Manager", {
    body: data.body || "",
    icon: "/icons/icon-192.png",
    badge: "/icons/badge-96.png",
    // a newer message about the same thing (the items of one slot, say) replaces the older one, and still rings
    tag: data.tag || undefined,
    renotify: Boolean(data.tag),
    data: { url: data.url || "/" },
  }));
});

self.addEventListener("notificationclick", (event) => {
  event.notification.close();
  const url = new URL(event.notification.data?.url || "/", self.location.origin).href;
  event.waitUntil((async () => {
    const pages = await self.clients.matchAll({ type: "window", includeUncontrolled: true });
    const page = pages.find((p) => new URL(p.url).origin === self.location.origin);
    if (page) {
      await page.focus();
      // the web UI changes pages by the part after "#", which a page that is already open follows
      page.postMessage({ open: url });
      return;
    }
    await self.clients.openWindow(url);
  })());
});

// The browser renewed its subscription by itself (Firefox does now and then): hand the server the new one, which
// takes the old one's place
self.addEventListener("pushsubscriptionchange", (event) => {
  event.waitUntil((async () => {
    const old = event.oldSubscription;
    const key = old?.options?.applicationServerKey;
    const fresh = event.newSubscription
      || (key ? await self.registration.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: key }) : null);
    if (!fresh) return;
    const { endpoint, keys } = fresh.toJSON();
    await fetch("/api/auth/push/devices", {
      method: "PUT", credentials: "same-origin", headers: HEADER,
      body: JSON.stringify({ endpoint, keys, language: "", replaces: old?.endpoint || "" }),
    });
  })());
});
