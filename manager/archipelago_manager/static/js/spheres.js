// The game page's Spheres tab: every location found so far by its logical sphere, as Archipelago's own sphere tracker
// lists them (ap_helper.cmd_spheres). Sphere 1 can be reached from the start, each next one with the items of the ones
// before, so the spheres show how far the multiworld has come and where it waits. Per sphere: how much of it is found,
// whose locations are still open, and the finds themselves, a table that is only built when its sphere is opened.
// Expand all and Collapse all open or close every sphere shown, so that in a big game one can pick out a few.
import { h, clear } from "./util.js";
import { get } from "./api.js";
import { badge, banner, progressBar, progressLabelChars } from "./components.js";
import { t, plural } from "./i18n.js";
import { every } from "./live.js";

const LEFT_SHOWN = 6;  // players named in a sphere's "left" line; the rest are counted

// an item's name, in bold when it is progression, with a badge when it is a trap or useful (also spoiler.js)
export const itemLabel = (name, flags) => h("span", { class: flags & 1 ? "slot-name" : "" }, name,
  flags & 4 ? [" ", badge(t("trap"), "bad")] : flags & 1 ? null : flags & 2 ? [" ", badge(t("useful"), "muted")] : null);

// shown(): whether the tab is in view; the spheres are read only then (and when it comes into view: load())
export function sphereSection(gameId, { cleanup, shown }) {
  let data = null, version = "", error = null, filter = "";
  let opened = null;  // the spheres open: at first the ones partly found, then as the viewer leaves them
  // While a filter is set, every sphere with a match is open (null), until the viewer opens or closes one, or all; the
  // spheres open without a filter stay as they were for when it is cleared.
  let openedFiltered = null;
  let onPage = [];  // the numbers of the spheres on the page
  const summary = h("p", { class: "muted" });
  const listHost = h("div");
  const search = h("input", { class: "input", type: "search", placeholder: t("Filter by player, item or location…"),
    "aria-label": t("Filter the spheres") });
  search.addEventListener("input", () => { filter = search.value.trim().toLowerCase(); openedFiltered = null; draw(); });
  const expandAll = h("button", { class: "btn sm", type: "button", onclick: () => openAll(true) }, t("Expand all"));
  const collapseAll = h("button", { class: "btn sm", type: "button", onclick: () => openAll(false) }, t("Collapse all"));
  const allButtons = h("div", { class: "row", hidden: true }, expandAll, collapseAll);
  const node = h("div", { class: "section" }, h("div", { class: "card stack" },
    h("div", { class: "card-head" }, h("h2", {}, t("Spheres")), summary),
    h("p", { class: "muted small" }, t("Every location found so far, by its logical sphere: sphere 1 can be reached from the start, sphere 2 with the items found in sphere 1, and so on. Locations whose item cannot be sent are left out, so the numbers can differ from the playthrough in the spoiler log.")),
    h("div", { class: "row" }, h("div", { style: { flex: "0 1 360px", minWidth: "0" } }, search), allButtons),
    listHost));

  function openAll(open) {
    if (filter) openedFiltered = open ? null : new Set();
    else opened = new Set(open ? data.spheres.map((_, i) => i + 1) : []);
    draw();
  }
  // a sphere the viewer opened or closed
  function remember(number, open) {
    if (filter) {
      if (!openedFiltered) {
        if (open) return;  // every sphere shown is open already
        openedFiltered = new Set(onPage);
      }
      if (open) openedFiltered.add(number);
      else openedFiltered.delete(number);
    } else if (open) {
      opened.add(number);
    } else {
      opened.delete(number);
    }
  }
  // each button only when it changes something
  function drawButtons() {
    const groups = [...listHost.querySelectorAll(".sphere-group")];
    allButtons.hidden = !groups.length;
    expandAll.disabled = groups.every((g) => g.open);
    collapseAll.disabled = !groups.some((g) => g.open);
  }

  async function load() {
    if (!shown()) return;
    try {
      const fresh = await get(`/api/games/${gameId}/spheres?known=${encodeURIComponent(version)}`);
      error = null;
      if (fresh.unchanged && data) return;
      data = fresh;
      version = fresh.version;
    } catch (err) {
      error = err.message;
    }
    draw();
  }
  every(15000, load, cleanup);

  const matches = (c) => !filter || [c.finder, c.receiver, c.item, c.location, c.game].some((v) => v.toLowerCase().includes(filter));

  function draw() {
    clear(summary);
    onPage = [];
    allButtons.hidden = true;
    if (error && !data) {
      clear(listHost).append(banner("error", error));
      return;
    }
    if (!data) {
      clear(listHost).append(h("p", { class: "muted" }, t("Loading…")));
      return;
    }
    if (!data.recorded) {
      clear(listHost).append(h("p", { class: "muted" }, t("This multiworld has no sphere data: the Archipelago version that generated it did not record spheres yet.")));
      return;
    }
    const spheres = data.spheres.map((s, i) => ({
      number: i + 1, found: s.found, players: s.players,
      total: s.players.reduce((sum, p) => sum + p.total, 0), done: s.players.reduce((sum, p) => sum + p.found, 0),
    }));
    if (opened == null) opened = new Set(spheres.filter((s) => s.done > 0 && s.done < s.total).map((s) => s.number));
    // how far the game has come: the furthest sphere with a find, and the spheres found completely from the first on
    const furthest = Math.max(0, ...spheres.filter((s) => s.done).map((s) => s.number));
    const complete = spheres.findIndex((s) => s.done < s.total);
    const completeCount = complete === -1 ? spheres.length : complete;
    summary.append(furthest
      ? [t("Furthest find in sphere {n} of {total}", { n: furthest, total: spheres.length }),
         completeCount ? [" · ", plural(completeCount, "sphere 1 complete", "spheres 1 to {n} complete")] : null]
      : t("Nothing found yet"));

    const labelChars = progressLabelChars(spheres.map((s) => [s.done, s.total]));
    const groups = spheres.map((s) => {
      const finds = s.found.filter(matches);
      if (filter && !finds.length) return null;
      const left = s.players.filter((p) => p.found < p.total).sort((a, b) => (b.total - b.found) - (a.total - a.found));
      const leftText = left.slice(0, LEFT_SHOWN).map((p) => `${p.name} ${p.total - p.found}`).join(" · ")
        + (left.length > LEFT_SHOWN ? ` · ${t("+{n} more", { n: left.length - LEFT_SHOWN })}` : "");
      const body = h("div");
      const fill = () => {
        if (body.childElementCount) return;
        body.append(finds.length ? h("div", { class: "table-wrap" }, h("table", { class: "table" },
          h("thead", {}, h("tr", {}, [t("Found by"), t("For"), t("Item"), t("Location")].map((text) => h("th", {}, text)))),
          h("tbody", {}, finds.map((c) => h("tr", {},
            h("td", {}, h("span", { class: "slot-name" }, c.finder), h("span", { class: "muted small" }, ` · ${c.game}`)),
            h("td", {}, c.receiver),
            h("td", {}, itemLabel(c.item, c.flags)),
            h("td", {}, c.location))))))
          : h("p", { class: "muted small sphere-empty" }, t("Nothing found in this sphere yet.")));
      };
      const open = filter ? !openedFiltered || openedFiltered.has(s.number) : opened.has(s.number);
      const group = h("details", { class: "sphere-group", open },
        h("summary", {},
          h("span", { class: "sphere-name" }, t("Sphere {n}", { n: s.number })),
          progressBar(s.done, s.total, { compact: true, labelChars }),
          h("span", { class: "muted small sphere-left" }, left.length ? t("Left: {players}", { players: leftText }) : t("All found"))),
        body);
      if (open) fill();
      group.addEventListener("toggle", () => {
        if (group.open) fill();
        remember(s.number, group.open);
        drawButtons();
      });
      onPage.push(s.number);
      return group;
    }).filter(Boolean);
    clear(listHost).append(groups.length ? h("div", { class: "card flush sphere-groups" }, groups)
      : h("p", { class: "muted" }, t("No find matches the filter.")));
    drawButtons();
  }
  draw();

  return { node, load };
}
