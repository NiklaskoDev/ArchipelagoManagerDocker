import { h, clear, icon, toast, action, confirmDialog, fmtBytes, fmtAgo } from "../util.js";
import { get, post, del, isAdmin, state } from "../api.js";
import { pageHeader, badge, banner, missingGamesPanel, uploadApworldModal, githubSourceModal, canSubmitApworld, empty } from "../components.js";
import { t, plural, tServer } from "../i18n.js";
import { loadCovers, cover, coverDialog } from "../covers.js";

export default async function render({ root, isCurrent }) {
  const admin = isAdmin();
  const missingHost = h("div");
  const customHost = h("div");
  const sourcesHost = h("div");
  const allHost = h("div");
  let worlds = null;
  // repositories whose install or update still runs: the table is drawn again when another one ends, and must not
  // offer these a second time (the server would only wait for the first)
  const installing = new Set();

  async function load() {
    const [apworlds, missing, w, sources] = await Promise.all([get("/api/apworlds"), get("/api/missing-games"), get("/api/worlds"),
      get("/api/apworld-sources"), loadCovers(true)]);
    if (!isCurrent()) return;
    worlds = w;
    clear(missingHost).append(missingGamesPanel(missing, load) || "");
    drawCustom(apworlds);
    drawSources(sources);
    drawAll();
  }

  function sourceStatus(s) {
    if (s.status === "pending") return badge(t("Waiting for approval"), "warn");
    if (s.update_available) return badge(t("{version} available", { version: s.latest_tag }), "warn");
    return s.installed ? badge(t("Up to date"), "ok") : badge(t("Not installed"), "muted");
  }

  function drawSources(list) {
    clear(sourcesHost);
    if (!list.length) return;
    const run = (verb, s, done) => action(async () => {
      const installs = verb !== "check";
      if (installs) installing.add(s.id);
      let r;
      try {
        r = await post(`/api/apworld-sources/${s.id}/${verb}`);
      } finally {
        if (installs) installing.delete(s.id);
        await load().catch(() => {});  // also when it failed: a table drawn meanwhile shows it still installing
      }
      toast(done(r), "success");
    });
    const busy = () => h("button", { class: "btn sm", type: "button", disabled: true }, h("span", { class: "spinner" }), t("Installing…"));
    sourcesHost.append(h("div", { class: "section-head" }, h("h2", {}, admin ? t("From GitHub") : t("Your repositories on GitHub"))),
      h("div", { class: "card flush table-wrap" }, h("table", { class: "table" },
        h("thead", {}, h("tr", {}, [t("Repository"), t("Game"), t("Installed"), t("Status"), t("Added by"), ""].map((text) => h("th", {}, text)))),
        h("tbody", {}, list.map((s) => h("tr", {},
          h("td", {}, h("a", { href: s.repo_url, target: "_blank", rel: "noopener", class: "slot-name" }, s.repo),
            s.asset ? h("div", { class: "muted small mono" }, s.asset) : null,
            s.note ? h("div", { class: "small" }, `“${s.note}”`) : null,
            s.error ? h("div", { class: "form-error small" }, tServer(s.error)) : null),
          h("td", {}, s.game || h("span", { class: "muted" }, "—")),
          h("td", {}, s.installed_tag || "—", s.latest_tag && s.latest_tag !== s.installed_tag
            ? h("div", { class: "muted small" }, t("newest:"), " ", s.latest_url ? h("a", { href: s.latest_url, target: "_blank", rel: "noopener" }, s.latest_tag) : s.latest_tag) : null),
          h("td", {}, sourceStatus(s), s.checked_at ? h("div", { class: "muted small" }, t("checked {ago}", { ago: fmtAgo(s.checked_at) })) : null),
          h("td", {}, s.adder || "—", h("div", { class: "muted small" }, fmtAgo(s.added_at))),
          h("td", { class: "actions" }, h("div", { class: "row", style: { justifyContent: "flex-end" } },
            admin && installing.has(s.id) ? busy() : null,
            admin && s.status === "pending" && !installing.has(s.id) ? h("button", { class: "btn sm primary", type: "button",
              onclick: run("approve", s, (r) => t("{game} installed from {repo}", { game: r.game, repo: r.repo })) }, icon("check", 14), t("Approve")) : null,
            admin && s.update_available && !installing.has(s.id) ? h("button", { class: "btn sm primary", type: "button",
              onclick: run("update", s, (r) => t("{game} updated to {version}", { game: r.game, version: r.installed_tag })) }, icon("download", 14), t("Update")) : null,
            admin && s.status === "approved" ? h("button", { class: "btn sm ghost icon-only", type: "button", title: t("Check for a new release"),
              "aria-label": t("Check for a new release"), onclick: run("check", s, (r) => r.update_available ? t("{version} is available", { version: r.latest_tag }) : t("No new release")) }, icon("restart", 14)) : null,
            (admin || (s.status === "pending" && s.added_by === state.user.id)) ? h("button", { class: "btn sm ghost icon-only", type: "button",
              title: t("Remove"), "aria-label": t("Remove"), onclick: action(async () => {
                const text = s.status === "pending" ? t("Reject this repository? Nothing was downloaded from it.")
                  : t("Forget this repository? A game installed from it stays installed; remove it above if you want it gone.");
                if (!(await confirmDialog(text, { danger: true, confirmText: s.status === "pending" ? t("Reject") : t("Forget") }))) return;
                await del(`/api/apworld-sources/${s.id}`);
                await load();
              }) }, icon("trash", 14)) : null))))))));
  }

  function stateBadge(a) {
    if (a.status === "pending") return badge(t("Waiting for approval"), "warn");
    if (a.load_error) return h("span", { title: tServer(a.load_error) }, badge(t("Not loaded"), "bad"));
    return badge(t("Installed"), "ok");
  }

  // administrators: every custom game in the library; players: the ones they submitted (the overview above has the rest)
  function drawCustom(data) {
    clear(customHost);
    const head = h("div", { class: "section-head" }, h("h2", {}, admin ? t("Custom AP Worlds in the library") : t("Your submissions")));
    if (!data.items.length) {
      customHost.append(head, empty(admin ? t("No custom AP Worlds yet") : t("You have not submitted a game yet"),
        t("Games that are not part of Archipelago itself come as .apworld files. Add one to generate for it or to share it with players."),
        canSubmitApworld() ? h("button", { class: "btn primary", type: "button", onclick: () => uploadApworldModal({ onDone: load }) },
          icon("upload", 14), admin ? t("Add APWorld") : t("Submit APWorld")) : null));
      return;
    }
    customHost.append(head, h("div", { class: "card flush table-wrap" }, h("table", { class: "table" },
      h("thead", {}, h("tr", {}, [t("Game"), t("Version"), t("Status"), t("Added by"), t("Size"), ""].map((text) => h("th", {}, text)))),
      h("tbody", {}, data.items.map((a) => h("tr", {},
        h("td", {}, h("span", { class: "slot-name" }, a.game), h("div", { class: "muted small mono" }, a.module + ".apworld"),
          a.load_error ? h("div", { class: "form-error small" }, tServer(a.load_error)) : null),
        h("td", {}, a.version || "—"), h("td", {}, stateBadge(a)),
        h("td", {}, a.uploader || "—", h("div", { class: "muted small" }, fmtAgo(a.uploaded_at))),
        h("td", { class: "muted" }, fmtBytes(a.size)),
        h("td", { class: "actions" }, h("div", { class: "row", style: { justifyContent: "flex-end" } },
          a.status === "pending" && admin ? h("button", { class: "btn sm primary", type: "button", onclick: action(async () => {
            const r = await post(`/api/apworlds/${a.id}/approve`);
            toast(t("{game} installed", { game: r.game }), "success");
            if (r.load_error) toast(t("It did not load: {error}", { error: tServer(r.load_error) }), "error");
            await load();
          }) }, icon("check", 14), t("Approve")) : null,
          h("a", { class: "btn sm ghost icon-only", href: `/api/apworlds/${a.id}/download`, title: t("Download"), "aria-label": t("Download") }, icon("download", 14)),
          (admin || (a.status === "pending" && a.uploaded_by === state.user.id)) ? h("button", { class: "btn sm ghost icon-only", type: "button", title: t("Remove"), "aria-label": t("Remove"),
            onclick: action(async () => {
              const what = a.status === "pending" ? t("Reject this submission?")
                : t("Remove {game}? YAMLs for it will stop working until it is added again.", { game: a.game });
              if (!(await confirmDialog(what, { danger: true, confirmText: a.status === "pending" ? t("Reject") : t("Remove") }))) return;
              await del(`/api/apworlds/${a.id}`);
              await load();
            }) }, icon("trash", 14)) : null))))))));
  }

  // Every game this server has: as covers (covers.js), or as a compact list of names. The search keeps the focus while
  // the games below it are drawn anew; the choice between both is kept in this browser.
  const VIEW_KEY = "apm-worlds-view";
  let view = "covers";
  try { view = localStorage.getItem(VIEW_KEY) === "list" ? "list" : "covers"; } catch { /* covers, as by default */ }
  let search = null;
  const listHost = h("div");
  function drawAll() {
    clear(allHost);
    if (!worlds) return;
    if (!worlds.available) {
      allHost.append(banner("error", icon("alert", 18), tServer(worlds.error) || t("Archipelago is not available.")));
      return;
    }
    if (!search) {
      search = h("input", { class: "input", type: "search", "aria-label": t("Search games") });
      search.oninput = drawGames;
    }
    search.placeholder = plural(worlds.games.length, "Search {n} game…", "Search {n} games…");
    const views = h("div", { class: "switch", role: "group", "aria-label": t("Show the games as") },
      [["covers", "grid", t("Covers")], ["list", "list", t("List")]].map(([value, glyph, label]) => h("button", {
        type: "button", "aria-pressed": String(view === value), onclick: () => {
          view = value;
          try { localStorage.setItem(VIEW_KEY, value); } catch { /* for this visit only */ }
          for (const b of views.children) b.setAttribute("aria-pressed", String(b === views.children[value === "covers" ? 0 : 1]));
          drawGames();
        } }, icon(glyph, 14), label)));
    allHost.append(h("div", { class: "card stack" },
      h("div", { class: "row spread" }, h("h2", {}, t("Supported games ({n})", { n: worlds.games.length })), h("span", { class: "muted small" }, `Archipelago ${worlds.ap_version}`)),
      h("div", { class: "row" }, h("div", { class: "grow", style: { minWidth: "200px" } }, search), views),
      listHost));
    drawGames();
  }

  // a custom game links its .apworld, for playing it with one's own Archipelago
  const download = (g) => h("a", { class: "btn sm ghost icon-only", href: `/api/apworlds/${g.apworld_id}/download`,
    title: t("Custom APWorld: download it to play it with your own Archipelago"), "aria-label": t("Download {game}", { game: g.name }) }, icon("download", 14));

  // the cover with the game's name on a shade at its bottom; a custom game's badge at the top, an administrator's
  // button to change the cover in the other corner
  function tile(g) {
    return h("div", { class: "cover-tile" }, cover(g.name),
      g.source === "custom" ? h("div", { class: "cover-badges" }, badge(t("custom"), "accent")) : null,
      h("div", { class: "cover-caption" }, h("span", { class: "cover-name", title: g.name }, g.name), g.apworld_id ? download(g) : null),
      admin ? h("button", { class: "btn sm cover-edit icon-only", type: "button", title: t("Change the cover"),
        "aria-label": t("Change the cover of {game}", { game: g.name }),
        onclick: action(() => coverDialog(g.name, { onDone: drawGames })) }, icon("image", 14)) : null);
  }

  function drawGames() {
    const q = search.value.trim().toLowerCase();
    const shown = worlds.games.filter((g) => g.name.toLowerCase().includes(q));
    if (!shown.length) {
      clear(listHost).append(h("p", { class: "muted" }, t("Nothing matches.")));
    } else if (view === "covers") {
      clear(listHost).append(h("div", { class: "cover-grid" }, shown.map(tile)));
    } else {
      clear(listHost).append(h("div", { class: "chips" }, shown.map((g) => (g.apworld_id
        ? h("a", { class: "chip chip-link", href: `/api/apworlds/${g.apworld_id}/download`, title: t("Custom APWorld: download it to play it with your own Archipelago") },
          g.name, badge(t("custom"), "accent"), icon("download", 12))
        : h("span", { class: "chip", title: g.source === "custom" ? t("Custom APWorld") : t("Built into Archipelago") },
          g.name, g.source === "custom" ? badge(t("custom"), "accent") : null)))));
    }
  }

  root.append(
    pageHeader(t("Custom AP Worlds"), t("Games outside of Archipelago's own list are added as .apworld files."),
      canSubmitApworld() ? h("button", { class: "btn", type: "button", onclick: () => githubSourceModal({ onDone: load }) },
        icon("external", 14), t("From GitHub")) : null,
      canSubmitApworld() ? h("button", { class: "btn primary", type: "button", onclick: () => uploadApworldModal({ onDone: load }) },
        icon("upload", 14), admin ? t("Add APWorld") : t("Submit APWorld")) : null),
    missingHost,
    h("div", { class: "section" }, allHost),
    !admin ? banner("info", icon("alert", 16), t("Games and GitHub repositories you submit are reviewed by an administrator before they can be used. To play a custom game, download its APWorld from the list above.")) : null,
    h("div", { class: "section" }, customHost),
    h("div", { class: "section" }, sourcesHost));
  await load();
}
