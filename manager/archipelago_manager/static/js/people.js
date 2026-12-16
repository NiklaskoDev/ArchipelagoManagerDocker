// People: their picture, the card that opens from their name (with a friend request and a link to their profile), and
// how the viewer stands with them. The data is their profile (accounts/profiles.py); the page is views/profile.js.
import { h, clear, icon, toast, action, fmtDay } from "./util.js";
import { get, post } from "./api.js";
import { badge, dropdown } from "./components.js";
import { t, plural } from "./i18n.js";

export const profileHref = (name) => `#/users/${encodeURIComponent(name)}`;

// a colour of its own for each name, the same every time
function hue(name) {
  let n = 0;
  for (const ch of name) n = (n * 31 + ch.codePointAt(0)) % 360;
  return n;
}

// The picture of their linked Discord account, else the first letter of their name on their colour. Discord's image
// server is not told which page asked; a picture that does not load gives way to the letter.
export function avatar(name, url, size = 40) {
  const box = { width: `${size}px`, height: `${size}px` };
  const letter = () => h("span", { class: "avatar letter", "aria-hidden": "true",
    style: { ...box, fontSize: `${Math.round(size * 0.45)}px`, background: `hsl(${hue(name)} 42% 42%)` } },
  ([...name][0] || "?").toUpperCase());
  if (!url) return letter();
  const picture = h("img", { class: "avatar", referrerpolicy: "no-referrer", alt: "", width: size, height: size, style: box,
    src: size > 64 ? url.replace(/size=\d+/, "size=128") : url });
  picture.addEventListener("error", () => picture.replaceWith(letter()), { once: true });
  return picture;
}

export const roleBadge = (role) => (role === "admin" ? badge(t("admin"), "accent")
  : role === "organizer" ? badge(t("organizer"), "muted") : null);

// What the viewer can do about a person (p: their profile): ask them to be friends, answer their request, or see
// that they asked or are friends already. Nothing for oneself. changed() runs after a request or an answer.
export function friendControl(p, changed) {
  if (p.friend === "none") {
    return h("button", { class: "btn sm primary", type: "button", onclick: action(async () => {
      const result = await post("/api/friends", { username: p.username });
      toast(result.status === "accepted" ? t("You and {name} are friends now", { name: p.username })
        : t("Friend request sent to {name}", { name: p.username }), "success");
      await changed();
    }) }, icon("userPlus", 14), t("Add friend"));
  }
  if (p.friend === "asked_you") {
    return h("button", { class: "btn sm primary", type: "button", title: t("{name} sent you a friend request", { name: p.username }),
      onclick: action(async () => {
        await post(`/api/friends/${p.id}/accept`);
        toast(t("You and {name} are friends now", { name: p.username }), "success");
        await changed();
      }) }, icon("check", 14), t("Accept friend request"));
  }
  if (p.friend === "asked") return h("span", { class: "muted small" }, t("Friend request sent"));
  if (p.friend === "friends") return badge(t("friend"), "ok");
  return null;
}

// A person's name that opens their card: their picture, name and role, how much they played, how the viewer stands
// with them, and the way to their profile. iconOnly: a small button with a person on it, beside a select of names.
export function personButton(name, { iconOnly = false } = {}) {
  const button = iconOnly
    ? h("button", { class: "btn sm ghost icon-only", type: "button", title: t("About {name}", { name }), "aria-label": t("About {name}", { name }) },
      icon("user", 14))
    : h("button", { class: "person-link", type: "button", title: t("About {name}", { name }) }, name);
  const card = h("div", { class: "menu player-card", role: "dialog", "aria-label": name });
  let wrap = null;
  const fill = async () => {
    if (!card.childElementCount) card.append(h("p", { class: "muted small" }, t("Loading…")));
    try {
      draw(await get(`/api/profiles/${encodeURIComponent(name)}`));
    } catch (err) {
      clear(card).append(h("p", { class: "muted small" }, err.message));
    }
    wrap.place();
  };
  function draw(p) {
    const s = p.stats;
    // redrawn after a friend request, whose button was busy and let go of the focus: it comes back into the card
    const focused = card.contains(document.activeElement) || document.activeElement === document.body;
    const facts = [plural(s.games, "{n} game", "{n} games"), plural(s.goals, "{n} goal", "{n} goals"),
      p.games_together ? plural(p.games_together, "{n} game together", "{n} games together") : null].filter(Boolean);
    clear(card).append(
      h("div", { class: "player-card-head" }, avatar(p.username, p.avatar, 48),
        h("div", { class: "player-card-name" },
          h("div", {}, h("strong", {}, p.username), p.role !== "user" ? [" ", roleBadge(p.role)] : null),
          h("div", { class: "muted small" }, t("Member since {date}", { date: fmtDay(p.member_since) })))),
      h("div", { class: "muted small" }, facts.flatMap((f, i) => (i ? [" · ", f] : [f]))),
      h("div", { class: "row spread player-card-actions" }, friendControl(p, fill) ?? h("span"),
        h("a", { class: "btn sm", href: profileHref(p.username) }, t("Profile"))));
    if (focused) card.querySelector(".player-card-actions :is(button, a)").focus();
  }
  wrap = dropdown(button, card, { onOpen: () => { fill(); } });
  button.setAttribute("aria-haspopup", "dialog");
  return wrap;
}
