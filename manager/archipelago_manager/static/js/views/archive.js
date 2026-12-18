import { h, clear, fmtDate, fmtSpan } from "../util.js";
import { get, del } from "../api.js";
import { pageHeader, empty, chips, badge, gamesTabs, gameSelection } from "../components.js";
import { t, plural } from "../i18n.js";
import { every } from "../live.js";

// Games that are over: every player reached their goal or released their items ("finished"), or they were moved here
// before that ("aborted")
const OUTCOMES = [["all", () => t("All")], ["finished", () => t("Finished")], ["aborted", () => t("Aborted")]];

export default async function render({ root, cleanup, isCurrent }) {
  let games = [], shown = "all", signature = "";
  const openWorlds = new Set();  // the games whose whole list of worlds is shown, kept as the list is drawn anew
  const host = h("div");
  const tabsHost = h("div");
  const search = h("input", { class: "input", type: "search", placeholder: t("Search by game, world or player…"),
    "aria-label": t("Search the archive") });
  const filters = h("div", { class: "tabs", role: "tablist", style: { marginBottom: 0 } });
  search.oninput = draw;
  // made once, so the search keeps the focus while the list below it is drawn anew
  const listHost = h("div");
  // old games away, several at once, for whoever runs them
  const selection = gameSelection({
    onDone: () => load(true),
    actions: [{ label: t("Delete"), icon: "trash", danger: true, run: (g) => del(`/api/games/${g.id}`),
      confirm: (n) => ({ title: plural(n, "Delete {n} game?", "Delete {n} games?"), confirmText: t("Delete"),
        text: t("Each game's multiworld, save and the files of every player are deleted. This cannot be undone.") }),
      done: (n) => plural(n, "{n} game deleted", "{n} games deleted") }],
  });
  const card = h("div", { class: "card flush" },
    h("div", { class: "row spread list-tools" }, filters, h("div", { class: "grow list-search" }, search)), selection.bar, listHost);

  async function load(force = false) {
    const all = await get("/api/games");
    if (!isCurrent()) return;
    const sig = JSON.stringify(all);
    if (!force && sig === signature) return;
    signature = sig;
    games = all.filter((g) => g.finished_at).sort((a, b) => b.finished_at - a.finished_at);
    clear(tabsHost).append(gamesTabs("archive", games.length));
    draw();
  }

  function draw() {
    const counts = { all: games.length, finished: 0, aborted: 0 };
    for (const g of games) counts[g.outcome] += 1;
    clear(filters).append(OUTCOMES.map(([key, label]) => h("button", { class: "tab", type: "button", role: "tab",
      "aria-selected": String(key === shown), "aria-current": key === shown ? "page" : undefined,
      onclick: () => { shown = key; draw(); } }, `${label()} (${counts[key]})`)));
    if (!games.length) {
      clear(host).append(empty(t("Nothing in the archive yet"),
        t("A game moves here by itself once every player has reached their goal or released their items. One that will not be played to the end can be moved here by hand: it is listed as aborted.")));
      return;
    }
    if (card.parentNode !== host) clear(host).append(card);
    const q = search.value.trim().toLowerCase();
    const list = games.filter((g) => (shown === "all" || g.outcome === shown)
      && (!q || `${g.name} ${g.games.join(" ")} ${g.my_slots.map((s) => s.name).join(" ")}`.toLowerCase().includes(q)));
    selection.list(list);
    clear(listHost).append(
      list.length ? h("div", { class: "table-wrap" }, h("table", { class: "table" },
        h("thead", {}, h("tr", {}, selection.head(), [t("Game"), t("Outcome"), t("Ended"), t("Time played"), t("Goals reached"), t("Worlds"), ""].map((text) => h("th", {}, text)))),
        h("tbody", {}, list.map((g) => h("tr", {},
          selection.cell(g),
          h("td", { class: "game-cell" }, h("a", { href: `#/games/${g.id}`, class: "slot-name" }, g.name),
            g.my_slots.length ? h("div", { class: "muted small" }, t("You: {names}", { names: g.my_slots.map((s) => s.name).join(", ") })) : null),
          h("td", {}, g.outcome === "finished" ? badge(t("Finished"), "ok") : badge(t("Aborted"), "muted")),
          h("td", {}, fmtDate(g.finished_at)),
          h("td", {}, g.play_started_at ? fmtSpan(g.finished_at - g.play_started_at) : h("span", { class: "muted" }, "—")),
          // players who released their items instead are done too
          h("td", {}, `${g.goal_count} / ${g.player_count}`,
            g.released_count ? h("div", { class: "muted small" }, t("Released: {n}", { n: g.released_count })) : null),
          h("td", { class: "worlds-cell" }, chips(g.games, g.missing_games, { limit: 6, open: openWorlds.has(g.id),
            onToggle: (open) => (open ? openWorlds.add(g.id) : openWorlds.delete(g.id)) })),
          h("td", { class: "actions" }, h("a", { class: "btn sm", href: `#/games/${g.id}` }, t("Results"))))))))
        : h("p", { class: "muted list-none" }, t("Nothing matches.")));
  }

  root.append(pageHeader(t("Archive"), t("Games that are over: finished by every player, or aborted before that.")), tabsHost, host);
  await load(true);
  every(15000, load, cleanup);
}
