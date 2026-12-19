// Browser notifications (notify/push.py, sw.js): news about a player's games on their devices, also with the page
// closed. They are turned on per browser; what to hear about holds for all of them.
import { h, clear, icon, toast, openModal, action, fmtDate } from "./util.js";
import { api, get, post, put } from "./api.js";
import { banner, checkbox } from "./components.js";
import { t, lang } from "./i18n.js";

// What a player can be told about (push.KINDS), in the same order
const KINDS = [
  ["item_received", () => t("Someone found an item for you while you were not playing")],
  ["hint_found", () => t("Someone found an item that was hinted for you")],
  ["player_stuck", () => t("Someone in a game you play in is stuck")],
  ["player_inactive", () => t("You have not played a game for a while and the others play on, or still hold their items after your goal")],
  ["slot_handover", () => t("A slot is offered to you, or looks for a new player")],
  ["game_ready", () => t("A new game you play in is ready")],
  ["game_online", () => t("A game you play in is online")],
  ["signup_open", () => t("Sign-ups open")],
  ["signup_closing", () => t("Sign-ups close soon and you have not entered yet")],
];

const appleTouch = () => /iPhone|iPad|iPod/.test(navigator.userAgent) || (/Macintosh/.test(navigator.userAgent) && navigator.maxTouchPoints > 1);

// Whether this browser can get them here: "ok", or why not
function support() {
  if (!window.isSecureContext) return "insecure";
  if (!("serviceWorker" in navigator) || !("PushManager" in window) || !("Notification" in window)) {
    return appleTouch() && !navigator.standalone ? "home-screen" : "unsupported";
  }
  return Notification.permission === "denied" ? "blocked" : "ok";
}

function keyBytes(key) {
  const text = atob(key.replace(/-/g, "+").replace(/_/g, "/") + "=".repeat((4 - (key.length % 4)) % 4));
  return Uint8Array.from(text, (c) => c.charCodeAt(0));
}

function sameKey(subscription, key) {
  const had = subscription.options?.applicationServerKey;
  if (!had) return true;  // the browser does not say: assume it is
  const a = new Uint8Array(had), b = keyBytes(key);
  return a.length === b.length && a.every((value, i) => value === b[i]);
}

// The web UI's service worker, registered at the start (app.js) where the browser can have one
export function registerServiceWorker() {
  if (!window.isSecureContext || !("serviceWorker" in navigator)) return;
  navigator.serviceWorker.register("/sw.js").catch(() => {});
  // a click on a notification while the web UI is open: go to the page it is about (sw.js)
  navigator.serviceWorker.addEventListener("message", (e) => {
    const target = typeof e.data?.open === "string" ? new URL(e.data.open, location.href) : null;
    if (target && target.origin === location.origin) location.hash = target.hash || "#/";
  });
}

async function currentSubscription() {
  if (support() !== "ok") return null;
  const registration = await navigator.serviceWorker.getRegistration("/");
  return registration ? registration.pushManager.getSubscription() : null;
}

async function subscribe(key) {
  // asked first, while the click still counts as the player's: some browsers ask only then
  const permission = await Notification.requestPermission();
  if (permission !== "granted") throw new Error(t("The browser did not allow notifications for this site."));
  await navigator.serviceWorker.register("/sw.js");
  const registration = await navigator.serviceWorker.ready;
  let subscription = await registration.pushManager.getSubscription();
  if (subscription && !sameKey(subscription, key)) {  // made for another server key (a restored backup)
    await subscription.unsubscribe();
    subscription = null;
  }
  subscription ||= await registration.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: keyBytes(key) });
  const { endpoint, keys } = subscription.toJSON();
  return put("/api/auth/push/devices", { endpoint, keys, language: lang });
}

// Signing out: this browser no longer gets the user's notifications. Never holds up the sign-out for long.
export async function forgetThisBrowser() {
  try {
    const subscription = await Promise.race([currentSubscription(), new Promise((resolve) => setTimeout(resolve, 2000))]);
    if (!subscription) return;
    await Promise.race([post("/api/auth/push/forget", { endpoint: subscription.endpoint }),
      new Promise((resolve) => setTimeout(resolve, 3000))]);
    await subscription.unsubscribe();
  } catch { /* signing out goes ahead */ }
}

// Another language in the web UI: the notifications to this browser follow it
document.addEventListener("apm-language", async () => {
  try {
    const subscription = await currentSubscription();
    if (!subscription) return;
    const { endpoint, keys } = subscription.toJSON();
    await put("/api/auth/push/devices", { endpoint, keys, language: lang });
  } catch { /* the next time they are turned on */ }
});

export async function notificationsDialog() {
  let data = await get("/api/auth/push");
  let mine = (await currentSubscription().catch(() => null))?.endpoint || null;
  const here = h("div", { class: "stack tight" });
  const devices = h("div", { class: "stack tight" });
  const boxes = KINDS.map(([kind, label]) => {
    const box = checkbox(label(), data.on.includes(kind));
    box.input.onchange = action(async () => {
      try {
        data = await put("/api/auth/push/kinds", { on: boxes.filter((b) => b.input.checked).map((b) => b.kind) });
      } catch (err) {
        box.input.checked = !box.input.checked;
        throw err;
      }
    });
    box.kind = kind;
    return box;
  });
  const update = (next) => { data = next; draw(); };
  const thisBrowserOn = () => mine && data.devices.some((d) => d.endpoint === mine);

  function draw() {
    const why = support();
    const on = thisBrowserOn();
    clear(here).append(
      why === "insecure" ? banner("warn", icon("alert", 16), h("div", { class: "grow" },
        t("Browser notifications need this site to be opened over HTTPS. Ask the administrator for its HTTPS address."))) : null,
      why === "home-screen" ? banner("info", icon("home", 16), h("div", { class: "grow" },
        t("On an iPhone or iPad, add this site to the home screen first (Share, then “Add to Home Screen”) and open it from there."))) : null,
      why === "unsupported" ? banner("warn", icon("alert", 16), h("div", { class: "grow" }, t("This browser cannot show notifications from websites."))) : null,
      why === "blocked" ? banner("warn", icon("alert", 16), h("div", { class: "grow" },
        t("Notifications are blocked for this site. Allow them in the browser's site settings, then open this again."))) : null,
      why === "ok" ? h("div", { class: "row spread notify-here" },
        h("span", {}, on ? h("span", { class: "status-line" }, h("span", { class: "dot ok" }), t("On in this browser"))
          : h("span", { class: "status-line muted" }, h("span", { class: "dot muted" }), t("Off in this browser"))),
        h("div", { class: "row" }, on
          ? [h("button", { class: "btn sm", type: "button", onclick: action(async () => {
              const result = await post("/api/auth/push/test");
              update(result);
              const failed = result.results.filter((r) => r.error);
              if (failed.length) toast(t("Not every device could be reached: {error}", { error: failed[0].error }), "error", 9000);
              else toast(t("Test notification sent"), "success");
            }) }, icon("bell", 14), t("Send a test")),
            h("button", { class: "btn sm ghost", type: "button", onclick: action(async () => {
              const subscription = await currentSubscription();
              update(await post("/api/auth/push/forget", { endpoint: mine }));
              await subscription?.unsubscribe();
              mine = null;
              draw();
              toast(t("Notifications turned off in this browser"), "success");
            }) }, t("Turn off"))]
          : h("button", { class: "btn sm primary", type: "button", onclick: action(async () => {
              const result = await subscribe(data.key);
              mine = (await currentSubscription())?.endpoint || null;
              update(result);
              toast(t("Notifications turned on in this browser"), "success");
            }) }, icon("bell", 14), t("Turn on in this browser")))) : null);
    const others = data.devices.filter((d) => d.endpoint !== mine);
    clear(devices).append(others.length ? [
      h("h3", {}, t("Also on")),
      others.map((d) => h("div", { class: "row spread notify-device" },
        h("div", { class: "stack tight" },
          h("span", {}, d.device || t("A browser"), h("span", { class: "muted small" }, ` · ${t("since {date}", { date: fmtDate(d.created_at) })}`)),
          d.last_error ? h("span", { class: "small notify-error" }, d.last_error) : null),
        h("button", { class: "btn sm ghost", type: "button", onclick: action(async () => update(await api("DELETE", `/api/auth/push/devices/${d.id}`))) },
          t("Remove"))))] : []);
  }
  draw();
  openModal({
    title: t("Browser notifications"),
    body: h("div", { class: "stack" },
      h("p", { class: "muted" }, t("News about your games on this device, also while this page is closed: for example when someone finds an item for you, or waits for one from your world.")),
      here,
      h("div", { class: "stack tight", role: "group", "aria-label": t("Tell me when") },
        h("h3", {}, t("Tell me when")), boxes),
      devices),
  });
}
