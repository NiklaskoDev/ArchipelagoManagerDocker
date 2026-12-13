// The game page's Spoiler tab, for the administrators alone: where an item lies, found by searching for its name. It
// is read from the multiworld itself (ap_helper.cmd_spoiler), so a game generated without a spoiler log has it too.
// Nothing is listed before a search, so opening the tab gives nothing away by itself; whether an item is found yet
// follows the server's save.
import { h, clear } from "./util.js";
import { get } from "./api.js";
import { badge, banner } from "./components.js";
import { t, plural } from "./i18n.js";
import { every } from "./live.js";
import { itemLabel } from "./spheres.js";

const TYPING_MS = 250;  // the search waits for a pause in the typing

// shown(): whether the tab is in view; it asks the server only then (and when it comes into view: load())
export function spoilerSection(gameId, { cleanup, shown }) {
  let asked = 0, timer = null, players = null;
  const search = h("input", { class: "input", type: "search", placeholder: t("Search for an item…"),
    "aria-label": t("Search for an item") });
  const player = h("select", { class: "input", "aria-label": t("Whose items"), style: { width: "auto", maxWidth: "100%" } },
    h("option", { value: "" }, t("Everyone's items")));
  const summary = h("span", { class: "muted small" });
  const results = h("div");
  search.addEventListener("input", () => {
    clearTimeout(timer);
    timer = setTimeout(load, TYPING_MS);
  });
  player.addEventListener("change", load);
  cleanup(() => clearTimeout(timer));
  const node = h("div", { class: "section" }, h("div", { class: "card stack" },
    h("div", { class: "card-head" }, h("h2", {}, t("Spoiler")), summary),
    h("p", { class: "muted small" }, t("Where each item lies, read from the multiworld itself, so also for a game generated without a spoiler log. Only administrators see this tab: careful if you play in this game yourself.")),
    h("div", { class: "row" }, h("div", { style: { flex: "0 1 360px", minWidth: "0" } }, search),
      h("div", { style: { flex: "0 1 auto", minWidth: "0" } }, player)),
    results));

  async function load() {
    if (!shown()) return;
    const ask = ++asked;
    const query = search.value.trim(), who = player.value;
    let data;
    try {
      data = await get(`/api/games/${gameId}/spoiler?q=${encodeURIComponent(query)}&player=${encodeURIComponent(who)}`);
    } catch (err) {
      if (ask === asked) clear(results).append(banner("error", err.message));
      return;
    }
    if (ask !== asked) return;  // a newer search is under way
    fillPlayers(data.players);
    draw(data, query || who);
  }
  every(30000, load, cleanup);  // what is found changes while the game is played

  function fillPlayers(names) {
    if (players === names.join("\n")) return;
    players = names.join("\n");
    const chosen = player.value;
    clear(player).append(h("option", { value: "" }, t("Everyone's items")),
      names.map((name) => h("option", { value: name, selected: name === chosen }, name)));
  }

  function draw(data, searched) {
    clear(summary).append(plural(data.count, "{n} item in this multiworld", "{n} items in this multiworld"));
    if (!searched) {
      clear(results).append(h("p", { class: "muted" }, t("Search for an item, or pick a player, to see where the items lie.")));
      return;
    }
    if (!data.total) {
      clear(results).append(h("p", { class: "muted" }, t("No item matches the search.")));
      return;
    }
    clear(results).append(
      h("p", { class: "muted small", style: { margin: 0 } }, data.items.length < data.total
        ? t("The first {shown} of {total} items. Search more precisely to see the others.", { shown: data.items.length, total: data.total })
        : plural(data.total, "{n} item", "{n} items")),
      h("div", { class: "card flush table-wrap" }, h("table", { class: "table" },
        h("thead", {}, h("tr", {}, [t("Item"), t("For"), t("Location"), t("In the world of"), t("Sphere"), t("Found")]
          .map((text) => h("th", {}, text)))),
        h("tbody", {}, data.items.map((c) => h("tr", {},
          h("td", {}, itemLabel(c.item, c.flags)),
          h("td", {}, c.receiver),
          h("td", {}, c.location ?? h("span", { class: "muted" }, t("Starting inventory"))),
          h("td", {}, c.finder ?? h("span", { class: "muted" }, "—")),
          h("td", {}, c.sphere ?? h("span", { class: "muted", title: t("Outside the logical spheres") }, "—")),
          h("td", {}, c.location == null ? h("span", { class: "muted" }, "—")
            : c.found ? badge(t("found"), "ok") : h("span", { class: "muted" }, t("not yet")))))))));
  }

  return { node, load };
}
