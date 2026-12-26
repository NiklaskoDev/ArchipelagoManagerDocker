import { h, clear, icon, toast, action, fmtAgo, setText } from "../util.js";
import { api, get, isAdmin, isOrganizer, state } from "../api.js";
import { pageHeader, chips, banner, badge, field, checkbox, generationChoices, jobBadge, missingGamesPanel, missingRomsPanel, promptMissingGames, empty, apVersionField,
  presetBar, gameSettingsSection, byGame, SEVERAL_GAMES as SEVERAL } from "../components.js";
import { t, tServer, plural } from "../i18n.js";
import { every } from "../live.js";
import { loadCovers, cover } from "../covers.js";

export default async function render({ root, cleanup, isCurrent, query }) {
  const admin = isAdmin();
  const presets = presetBar({ read: readOptions, apply: applyOptions });
  // an administrator generates with anyone's configs; a player with theirs and those their friends share with them
  const configsUrl = `/api/configs?${admin ? "all" : "friends"}=true`;
  const [configs, jobs, apVersions, presetData, status] = await Promise.all([get(configsUrl), get("/api/jobs"),
    get("/api/ap-versions"), presets.load(), get("/api/auth/status"), loadCovers()]);
  const selected = new Set(query.getAll("config").map(Number));

  // ?from=<job>: generate again with the configs and options of an earlier job
  const fromId = Number(query.get("from")) || null;
  const source = fromId ? await get(`/api/jobs/${fromId}`).catch(() => null) : null;
  if (fromId && !source) toast(t("That job no longer exists."), "error");
  const unavailable = [];
  for (const p of source?.players || []) {
    if (configs.some((c) => c.id === p.config_id)) selected.add(p.config_id);
    else unavailable.push(p);
  }
  const opts = source?.options || {};

  const missingHost = h("div");
  const countLabel = h("span", { class: "muted" });
  const filter = h("input", { class: "input", type: "search", placeholder: t("Filter YAMLs…"), "aria-label": t("Filter YAMLs") });
  const groupsHost = h("div");
  const boxes = new Map();
  const groupSyncs = [];
  const openGroups = new Set();  // the games whose group was opened by hand, kept open while the list is drawn anew

  function updateSelection() {
    setText(countLabel, t("{n} selected", { n: selected.size }));
    groupSyncs.forEach((sync) => sync());
    drawPicked();
    const chosen = configs.filter((c) => selected.has(c.id));
    const missing = [...new Set(chosen.flatMap((c) => c.missing_games))];
    clear(missingHost).append(missingGamesPanel(missing.map((game) => ({
      game, pending: [], games: [], configs: chosen.filter((c) => c.missing_games.includes(game)).map((c) => ({ id: c.id, name: c.name, owner: c.owner })),
    })), reloadConfigs) || "", missingRomsPanel(chosen.map((c) => c.missing_roms)));
  }
  async function reloadConfigs() {
    const fresh = await get(configsUrl);
    if (!isCurrent()) return;
    configs.splice(0, configs.length, ...fresh);
    drawRows();
    updateSelection();
  }
  // The configs by game (byGame), each game a group that opens. A group with chosen configs or ones the filter found is
  // open.
  // whose config it is: everyone's for an administrator; for a player, once a friend's config is among theirs
  const me = state.user.id;
  // An administrator can leave out everyone else's configs (kept in this browser). Ones already chosen stay in the list,
  // so nothing that is generated is out of sight.
  const EVERYONE_KEY = "apm-generate-everyone";
  let everyone = true;
  try { everyone = localStorage.getItem(EVERYONE_KEY) !== "no"; } catch { /* private mode: everyone's, as by default */ }
  const everyoneToggle = admin ? checkbox(t("Show everyone's YAMLs"), everyone) : null;
  if (everyoneToggle) {
    everyoneToggle.input.onchange = () => {
      everyone = everyoneToggle.input.checked;
      try { localStorage.setItem(EVERYONE_KEY, everyone ? "yes" : "no"); } catch { /* kept for this visit only */ }
      drawRows();
    };
  }
  const listed = (c) => !admin || everyone || c.user_id === me || selected.has(c.id);
  const withOwners = () => admin || configs.some((c) => c.user_id !== me);
  const ownerCell = (c) => h("td", {}, c.user_id === me ? h("span", { class: "muted" }, t("you")) : c.owner);
  function drawRows() {
    const q = filter.value.trim().toLowerCase();
    boxes.clear();
    groupSyncs.length = 0;
    const games = byGame(configs.filter((c) => listed(c)
      && (!q || `${c.name} ${c.owner ?? ""} ${c.player_names.join(" ")} ${c.games.join(" ")}`.toLowerCase().includes(q))));
    clear(groupsHost).append(games.length ? games.map(([game, list]) => configGroup(game, list, !!q))
      : h("p", { class: "muted list-none" }, !q && !configs.some(listed)
        ? t("You have no YAMLs of your own. Tick “Show everyone's YAMLs” to choose from the others'.") : t("Nothing matches.")));
  }

  function configGroup(game, list, filtering) {
    const picked = () => list.filter((c) => selected.has(c.id)).length;
    const all = h("input", { type: "checkbox", "aria-label": game === SEVERAL ? t("Choose all YAMLs of several games")
      : t("Choose all {game} YAMLs", { game }) });
    const count = h("span", { class: "muted small" });
    const sync = () => {
      const n = picked();
      all.checked = n === list.length;
      all.indeterminate = n > 0 && n < list.length;
      setText(count, n ? t("{n} of {total} chosen", { n, total: list.length }) : plural(list.length, "{n} YAML", "{n} YAMLs"));
    };
    all.onchange = () => {
      for (const c of list) {
        if (all.checked) selected.add(c.id); else selected.delete(c.id);
        boxes.get(c.id).checked = all.checked;
      }
      updateSelection();
    };
    const rows = list.map((c) => {
      const box = h("input", { type: "checkbox", checked: selected.has(c.id), "aria-label": t("Include {name}", { name: c.name }) });
      const toggle = () => { if (box.checked) selected.add(c.id); else selected.delete(c.id); updateSelection(); };
      box.addEventListener("change", toggle);
      boxes.set(c.id, box);
      return h("tr", { onclick: (e) => { if (e.target !== box && !e.target.closest("a")) { box.checked = !box.checked; toggle(); } }, style: { cursor: "pointer" } },
        h("td", { class: "select-col" }, box),
        withOwners() ? ownerCell(c) : null,
        h("td", {}, h("span", { class: "slot-name" }, c.name)),
        h("td", {}, c.player_names.length ? c.player_names.join(", ") : h("span", { class: "muted" }, t("from file name"))),
        game === SEVERAL ? h("td", {}, chips(c.games, c.missing_games)) : null);
    });
    const missing = game !== SEVERAL && list.some((c) => c.missing_games.includes(game));
    const group = h("details", { class: "config-group", open: filtering || openGroups.has(game) || picked() > 0 },
      h("summary", {}, all, game === SEVERAL ? h("span", { class: "grow" }, t("Several games"))
        : [cover(game, "cover-sm"), h("span", { class: "grow" }, chips([game], missing ? [game] : []))],
        count),
      h("div", { class: "table-wrap" }, h("table", { class: "table" },
        h("thead", {}, h("tr", {}, h("th", { class: "select-col" }), withOwners() ? h("th", {}, t("Owner")) : null, h("th", {}, t("YAML")), h("th", {}, t("Player")),
          game === SEVERAL ? h("th", {}, t("Games")) : null)),
        h("tbody", {}, rows))));
    group.addEventListener("toggle", () => { if (group.open) openGroups.add(game); else openGroups.delete(game); });
    groupSyncs.push(sync);
    sync();
    return group;
  }
  filter.oninput = drawRows;

  // What is generated, next to the button: each chosen YAML with its players, game and owner, in the order of the list
  // above (the groups there may be closed or far up), and a way to take it out again
  const pickedHost = h("div", { class: "picked" });
  function drawPicked() {
    const chosen = byGame(configs.filter((c) => selected.has(c.id))).flatMap(([game, list]) => list.map((c) => [game, c]));
    const players = chosen.reduce((n, [, c]) => n + Math.max(1, c.player_names.length), 0);
    const leave = (c) => {
      selected.delete(c.id);
      if (boxes.has(c.id)) boxes.get(c.id).checked = false;
      updateSelection();
    };
    clear(pickedHost).append(
      h("div", { class: "row spread" }, h("h3", {}, t("Selected YAMLs")),
        chosen.length ? h("span", { class: "muted small" }, plural(players, "{n} player", "{n} players")) : null),
      chosen.length ? h("ul", { class: "picked-list" }, chosen.map(([game, c]) => h("li", {},
        game === SEVERAL ? h("span", { class: "cover cover-sm cover-none cover-several", "aria-hidden": "true" }, h("span", {}, c.games.length))
          : cover(game, "cover-sm"),
        h("span", { class: "grow picked-text" },
          h("span", { class: "slot-name" }, c.player_names.join(", ") || c.name),
          h("span", { class: "muted small" }, [game === SEVERAL ? c.games.join(", ") : game, c.player_names.length ? c.name : null,
            c.user_id !== me ? c.owner : null].filter(Boolean).join(" · "))),
        h("button", { class: "btn ghost sm icon-only", type: "button", title: t("Remove"), "aria-label": t("Remove {name}", { name: c.name }),
          onclick: () => leave(c) }, icon("x", 14)))))
        : h("p", { class: "muted small", style: { margin: 0 } }, t("None yet: tick the YAMLs to generate with in the list above.")));
  }

  // options -------------------------------------------------------------------------------------------------------------
  const name = h("input", { class: "input", placeholder: t("Optional, e.g. Friday run"), maxLength: 120, value: source?.name || "" });
  const generation = generationChoices(opts);
  const seed = h("input", { class: "input", inputMode: "numeric", placeholder: t("Random"), pattern: "[0-9]*" });
  const meta = h("textarea", { class: "input", rows: 8, placeholder: t("meta_description: My meta file\nnull:\n  progression_balancing: 50"), spellcheck: false, value: source?.meta || "" });
  const version = apVersionField(apVersions, opts.ap_version || "");
  const metaDetails = h("details", { open: !!source?.meta }, h("summary", { class: "muted" }, t("Advanced: meta.yaml")),
    h("div", { class: "stack", style: { marginTop: "10px" } },
      h("p", { class: "muted small" }, t("A meta file can override player options for everyone. It must contain a meta_description.")), meta));
  const hostAfter = checkbox(t("Start the server when generation finishes"), source && !source.test ? source.host_after : true);
  // organizers and administrators set up the game it makes; a player who generates does not run it
  const gameSettings = isOrganizer() ? gameSettingsSection(opts.server_options, presetData.server_defaults) : null;

  // what a template (presets.py) holds: everything but the name, the seed and the players
  function readOptions() {
    return { ...generation.read(), host_after: hostAfter.input.checked, meta: meta.value.trim() || null, ap_version: version ? version.read() || null : null,
      server_options: gameSettings ? gameSettings.read() : null };
  }
  function applyOptions(o) {
    generation.apply(o);
    hostAfter.input.checked = o.host_after;
    meta.value = o.meta || "";
    if (o.meta) metaDetails.open = true;
    const left = [];
    if (version ? !version.set(o.ap_version) : o.ap_version) left.push(t("Archipelago {version} is not installed here, so this server's version is used.", { version: o.ap_version }));
    if (gameSettings) gameSettings.apply(o.server_options);
    else if (o.server_options) left.push(t("Its settings for the new game apply only when an organizer generates."));
    return left.join(" ");
  }
  // what a player (not an organizer) may have of the games they generate (limits.py)
  const limits = status.limits;
  const limitsNote = !limits ? null : limits.unfinished_now >= limits.unfinished
    ? banner("warn", icon("alert", 16), h("div", { class: "grow" },
      t("You have {games} unfinished games of your own, the most you can have at a time. Move one to the archive to generate another.", { games: limits.unfinished }),
      " ", h("a", { href: "#/games" }, t("Your games"))))
    : h("p", { class: "muted small", style: { margin: 0 } }, t("A game you generate can have up to {worlds} worlds. You can have {games} unfinished games of your own at a time, one of them running: {left} more for now.",
      { worlds: limits.worlds, games: limits.unfinished, left: limits.unfinished - limits.unfinished_now }));
  const errorHost = h("div");
  const submit = h("button", { class: "btn primary", type: "button" }, icon("zap", 14), t("Generate"));
  submit.onclick = action(async () => {
    clear(errorHost);
    if (!selected.size) throw new Error(t("Select at least one YAML"));
    if (seed.value && !/^\d+$/.test(seed.value.trim())) throw new Error(t("The seed must be a number"));
    try {
      const job = await api("POST", "/api/jobs", {
        config_ids: [...selected], name: name.value || null, ...generation.read(),
        seed: seed.value.trim() ? Number(seed.value.trim()) : null, meta: meta.value.trim() || null,
        host_after: hostAfter.input.checked, ap_version: version ? version.read() || null : null,
        ...(gameSettings ? { server_options: gameSettings.read() } : {}),
      });
      location.hash = `#/jobs/${job.id}`;
    } catch (err) {
      errorHost.append(banner("error", icon("alert", 16), err.message));
      if (err.data?.missing_games?.length) {
        const chosen = configs.filter((c) => selected.has(c.id));
        promptMissingGames(err.data.missing_games.map((game) => ({
          game, configs: chosen.filter((c) => c.missing_games.includes(game)).map((c) => ({ id: c.id, name: c.name, owner: c.owner })),
        })), reloadConfigs);
      }
      throw new Error(t("Generation was not started"));
    }
  });

  const jobsHost = h("div");
  function drawJobs(list) {
    clear(jobsHost);
    if (!list.length) { jobsHost.append(h("p", { class: "muted" }, t("Nothing generated yet."))); return; }
    jobsHost.append(h("div", { class: "card flush table-wrap" }, h("table", { class: "table" },
      h("thead", {}, h("tr", {}, [t("Job"), t("Status"), t("Started"), t("Result"), ""].map((text) => h("th", {}, text)))),
      h("tbody", {}, list.slice(0, 12).map((j) => h("tr", {},
        h("td", {}, h("a", { href: `#/jobs/${j.id}`, class: "slot-name" }, j.name || t("Job #{id}", { id: j.id })), j.test ? [" ", badge(t("Test"), "accent")] : null,
          admin && j.creator ? h("div", { class: "muted small" }, j.creator) : null),
        h("td", {}, jobBadge(j.status), j.queue_position ? h("span", { class: "muted small" }, " ", t("#{n} in queue", { n: j.queue_position })) : null),
        h("td", { class: "muted" }, fmtAgo(j.started_at || j.created_at)),
        h("td", {}, j.game_id ? h("a", { href: `#/games/${j.game_id}` }, t("Open game"))
          : j.test && j.status === "succeeded" ? h("span", { class: "muted small" }, t("Test passed"))
          : j.error ? h("span", { class: "muted small" }, tServer(j.error.split("\n")[0]).slice(0, 70)) : "—"),
        h("td", { class: "actions" }, h("div", { class: "row", style: { justifyContent: "flex-end" } },
          !j.test && !["queued", "running"].includes(j.status) ? h("a", { class: "btn sm", href: `#/generate?from=${j.id}`, title: t("Generate again"), "aria-label": t("Generate again") }, icon("restart", 14)) : null,
          h("a", { class: "btn sm", href: `#/jobs/${j.id}` }, t("Log"))))))))));
  }
  async function pollJobs() {
    const list = await get("/api/jobs");
    if (isCurrent()) drawJobs(list);
  }

  if (!configs.length) {
    root.append(pageHeader(t("Generate"), t("Create a new multiworld from player YAMLs.")),
      empty(t("No YAMLs to generate from"), admin ? t("Players can upload their YAML files under “My YAMLs”.") : t("Upload a YAML first."),
        h("a", { class: "btn primary", href: "#/configs" }, t("Go to My YAMLs"))));
    root.append(h("div", { class: "section" }, h("h2", {}, t("Recent jobs")), jobsHost));
    drawJobs(jobs);
  } else {
    root.append(
      pageHeader(t("Generate"), admin ? t("Pick the players for a new multiworld, then generate it.")
        : t("Generate a multiworld from your YAMLs and those your friends share with you.")),
      source ? banner("info", icon("restart", 18), h("div", { class: "grow" },
        h("strong", {}, t("Generating again:")), " ", h("a", { href: `#/jobs/${source.id}` }, source.name || t("Job #{id}", { id: source.id })), ". ",
        t("Its YAMLs and options are filled in. The YAMLs are used as they are now, with a new seed."),
        unavailable.length ? h("div", { class: "small" }, t("No longer available, so not selected: {players}",
          { players: unavailable.map((p) => (p.names.join(", ") || p.filename) + (p.owner && p.user_id !== me ? ` (${p.owner})` : "")).join(", ") })) : null)) : null,
      limitsNote,
      missingHost,
      h("div", { class: "card flush" },
        h("div", { class: "row spread", style: { padding: "14px 16px" } },
          h("div", { class: "grow", style: { minWidth: "200px" } }, filter), everyoneToggle, countLabel),
        groupsHost,
        admin ? null : h("p", { class: "muted small list-none" }, configs.some((c) => c.user_id !== me)
          ? t("Picking a friend's YAML puts them in the game: it shows up under their games.")
          : [t("Want to play with friends? Once they share a YAML with you, it is listed here, and picking it puts them in the game."), " ",
            h("a", { href: "#/friends" }, t("Friends"))])),
      h("div", { class: "card stack section" },
        h("h2", {}, t("Options")),
        presets.node,
        h("div", { class: "form-grid" }, field(t("Name"), name, t("Shown in the games list")), field(t("Spoiler log"), generation.spoiler), field(t("Seed"), seed, t("Leave empty for a random seed")),
          version?.node),
        h("div", { class: "stack tight" }, generation.race, generation.skipBalance, hostAfter),
        generation.plando,
        metaDetails, gameSettings?.node,
        pickedHost, errorHost, h("div", { class: "row" }, submit)),
      h("div", { class: "section" }, h("div", { class: "section-head" }, h("h2", {}, t("Recent jobs"))), jobsHost));
    drawRows();
    updateSelection();
    drawJobs(jobs);
  }
  every(3000, pollJobs, cleanup);
}
