// Game covers (archipelago/covers.py): one picture per game, which the server looks up on SteamGridDB or Wikipedia, or
// an administrator chooses, and serves itself. A page that shows covers loads which games have one (loadCovers());
// cover() is then the picture, or the game's initials on a colour of its own when it has none or it does not load.
// An administrator changes a game's cover in coverDialog().
import { h, clear, icon, toast, action, openModal, setText } from "./util.js";
import { get, post, put, upload } from "./api.js";
import { t } from "./i18n.js";

let known = null;  // game -> version of its cover, 0 for a game without one (/api/covers/index)
let loadedAt = 0;
const FRESH = 60 * 1000;

export async function loadCovers(again = false) {
  if (known && !again && Date.now() - loadedAt < FRESH) return;
  try {
    known = (await get("/api/covers/index")).covers;
    loadedAt = Date.now();
  } catch {
    known ??= {};  // without it, each cover is asked for as a game not known yet
  }
}

// "Hollow Knight" HK, "A Link to the Past" LP, "SMZ3" SM: the first letters of the first two words that say something
const SMALL_WORDS = new Set(["a", "an", "the", "of", "and", "to", "in", "on", "for"]);
export function initials(game) {
  const words = game.replace(/\([^)]*\)/g, " ").split(/[^\p{L}\p{N}]+/u).filter(Boolean);
  const telling = words.filter((w) => !SMALL_WORDS.has(w.toLowerCase()));
  const use = telling.length ? telling : words;
  if (use.length === 1) return use[0].slice(0, 2).toUpperCase();
  return (use[0][0] + use[1][0]).toUpperCase();
}

const hue = (game) => [...game].reduce((sum, ch) => (sum * 31 + ch.codePointAt(0)) % 360, 17);

export function coverPlaceholder(game, className = "") {
  const shade = hue(game);
  return h("span", { class: `cover cover-none ${className}`.trim(), "aria-hidden": "true",
    style: { background: `linear-gradient(160deg, hsl(${shade} 45% 42%), hsl(${(shade + 40) % 360} 50% 24%))` } },
  h("span", {}, initials(game)));
}

export function coverUrl(game) {
  const version = known?.[game];
  return `/api/covers?game=${encodeURIComponent(game)}${version ? `&v=${version}` : ""}`;
}

// The game's name is next to its cover wherever one is shown, so the picture says nothing more (alt="")
export function cover(game, className = "") {
  if (known?.[game] === 0) return coverPlaceholder(game, className);
  const img = h("img", { class: `cover ${className}`.trim(), src: coverUrl(game), alt: "", loading: "lazy", decoding: "async" });
  img.addEventListener("error", () => img.replaceWith(coverPlaceholder(game, className)), { once: true });
  return img;
}

// Where a cover comes from, in words
function origin(about) {
  const link = (label) => (about.page_url
    ? h("a", { href: about.page_url, target: "_blank", rel: "noopener noreferrer" }, label) : label);
  switch (about.source) {
    case "steamgriddb": return [t("From SteamGridDB:"), " ", link(about.title)];
    case "wikipedia": return [t("From Wikipedia:"), " ", link(about.title)];
    case "upload": return t("A picture an administrator uploaded.");
    case "none": return t("No picture: the game's initials are shown.");
    case "missing": return t("Nothing was found for this game.");
    case "failed": return t("The lookup got no answer. It is tried again within an hour.");
    default: return t("Not looked up yet.");
  }
}

// An administrator picks another cover for a game: from a search of both sources, a picture of their own, or none.
// onDone() redraws what shows the cover.
export async function coverDialog(game, { onDone = () => {} } = {}) {
  let about = await get(`/api/covers/about?game=${encodeURIComponent(game)}`);
  const current = h("div", { class: "cover-current" });
  const drawCurrent = () => {
    clear(current).append(cover(game, "cover-large"), h("div", { class: "stack tight" },
      h("div", {}, origin(about)),
      about.chosen ? h("div", { class: "muted small" }, t("An administrator chose it, so looking up covers again leaves it as it is.")) : null));
  };
  const changed = async (next, message) => {
    about = next;
    known = { ...(known || {}), [game]: next.version };
    toast(message, "success");
    modal.close();
    onDone();
  };

  const query = h("input", { class: "input", type: "search", value: game.replace(/\s*\([^)]*\)/g, "").trim() || game,
    "aria-label": t("Search for a cover") });
  const results = h("div", { class: "stack tight" });
  const searchButton = h("button", { class: "btn", type: "submit" }, t("Search"));
  const search = async () => {
    if (searchButton.disabled) return;
    searchButton.disabled = true;
    clear(results).append(h("p", { class: "muted small" }, h("span", { class: "spinner" }), " ", t("Searching…")));
    try {
      const found = await post("/api/covers/search", { query: query.value.trim() });
      clear(results).append(
        found.results.length ? h("div", { class: "cover-choices" }, found.results.map((r) => h("button", {
          class: "cover-choice", type: "button", title: r.title,
          onclick: action(async () => changed(await put("/api/covers", { game, choice: "found", picture: r.id }), t("Cover changed"))),
        }, h("img", { class: "cover", src: `/api/covers/preview/${r.id}`, alt: r.title, loading: "lazy" }),
        h("span", { class: "small" }, r.source === "steamgriddb" ? "SteamGridDB" : "Wikipedia"),
        h("span", { class: "muted small cover-choice-title" }, r.title))))
          : h("p", { class: "muted small" }, t("Nothing found. Try another name, or upload a picture.")),
        found.problems.map((p) => h("p", { class: "form-error small" }, p)),
        found.steamgriddb ? null : h("p", { class: "muted small" }, t("With a SteamGridDB API key under Administration → Settings, its covers are searched too.")));
    } catch (err) {
      clear(results).append(h("p", { class: "form-error small" }, err.message || String(err)));
    } finally {
      searchButton.disabled = false;
    }
  };
  const form = h("form", { class: "row", onsubmit: (e) => { e.preventDefault(); search(); } },
    h("div", { class: "grow", style: { minWidth: "180px" } }, query), searchButton);

  const picker = h("input", { type: "file", accept: "image/png,image/jpeg,image/webp,image/gif", hidden: true });
  const uploadStatus = h("span", { class: "muted small" });
  picker.onchange = action(async () => {
    const file = picker.files[0];
    picker.value = "";
    if (!file) return;
    setText(uploadStatus, t("Uploading…"));
    try {
      await changed(await upload(`/api/covers/upload?game=${encodeURIComponent(game)}`, file), t("Cover changed"));
    } finally {
      setText(uploadStatus, "");
    }
  });

  drawCurrent();
  const modal = openModal({
    title: t("Cover of {game}", { game }), wide: true,
    body: h("div", { class: "stack" }, current, form, results,
      h("div", { class: "row" }, h("button", { class: "btn sm", type: "button", onclick: () => picker.click() }, icon("upload", 14), t("Upload a picture…")),
        uploadStatus, picker)),
    actions: [
      h("button", { class: "btn", type: "button", onclick: action(async () => changed(await put("/api/covers", { game, choice: "none" }), t("The game shows its initials now"))) },
        t("No picture")),
      about.chosen ? h("button", { class: "btn", type: "button", onclick: action(async () => changed(await put("/api/covers", { game, choice: "automatic" }), t("Cover looked up again"))) },
        icon("restart", 14), t("Look it up again")) : null,
      h("button", { class: "btn primary", type: "button", onclick: () => modal.close() }, t("Close"))],
  });
  search();
}
