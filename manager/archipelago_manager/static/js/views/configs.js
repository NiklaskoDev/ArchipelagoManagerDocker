import { h, clear, icon, toast, action, confirmDialog, fmtAgo, fmtBytes, openModal } from "../util.js";
import { api, get, post, put, del, isAdmin, canGenerate, state } from "../api.js";
import { pageHeader, empty, chips, badge, missingGamesPanel, missingRomsPanel, promptMissingGames, checkbox, field,
         defaultPlayerName, configCheckDialog, gameGroups } from "../components.js";
import { t, tServer, plural } from "../i18n.js";

export default async function render({ root, query, isCurrent }) {
  const admin = isAdmin();
  let showAll = false;
  const missingHost = h("div");
  const listHost = h("div");
  const sharedHost = h("div", { class: "card flush", id: "shared", style: { marginTop: "18px" } });

  async function load() {
    const [configs, missing, shared] = await Promise.all([get(`/api/configs${showAll ? "?all=true" : ""}`),
      get("/api/missing-games"), get("/api/configs/shared")]);
    if (!isCurrent()) return;
    clear(missingHost).append(missingGamesPanel(missing, load) || "", missingRomsPanel(configs.map((c) => c.missing_roms)));
    draw(configs);
    drawShared(shared);
  }

  const stopSharing = async (c) => {
    await put(`/api/configs/${c.id}/shared`, { shared: false });
    toast(t("{name} is no longer shared", { name: c.name }), "success");
    await load();
  };

  // Who sees one of the user's configs: every player, their friends, or the friends they choose (configs/sharing.py)
  async function shareDialog(c) {
    const { friends } = await get("/api/friends");
    let choice = c.shared ? c.share_with : "everyone";
    const picked = new Set((c.shared_with || []).map((f) => f.id));
    const friendList = h("div", { class: "stack tight share-friends" }, friends.map((f) => {
      const box = checkbox(f.username, picked.has(f.id));
      box.input.onchange = () => { if (box.input.checked) picked.add(f.id); else picked.delete(f.id); };
      return box;
    }));
    const options = [
      ["everyone", t("Every player on this server"), t("Anyone here can look at it and copy it into their YAMLs.")],
      ["friends", t("All my friends"), t("Also the friends you add later.")],
      ["chosen", t("Only the friends I choose"), null],
    ];
    const radios = options.map(([value, label, hint]) => {
      const input = h("input", { type: "radio", name: `share-${c.id}`, value, checked: value === choice,
        disabled: value !== "everyone" && !friends.length });
      input.onchange = () => { choice = value; friendList.hidden = choice !== "chosen"; };
      return h("label", { class: "check" }, input, h("span", {}, label, hint ? h("span", { class: "hint" }, hint) : null));
    });
    friendList.hidden = choice !== "chosen";
    const save = h("button", { class: "btn primary", type: "button" }, icon("users", 14), c.shared ? t("Save") : t("Share"));
    save.onclick = action(async () => {
      if (choice === "chosen" && !picked.size) throw new Error(t("Choose at least one friend"));
      await put(`/api/configs/${c.id}/shared`, { shared: true, share_with: choice, friends: choice === "chosen" ? [...picked] : [] });
      modal.close();
      toast(choice === "everyone" ? t("{name} is now shared with the other players", { name: c.name })
        : choice === "friends" ? t("{name} is now shared with your friends", { name: c.name })
        : t("{name} is now shared with the friends you chose", { name: c.name }), "success");
      await load();
    });
    const modal = openModal({
      title: t("Share {name}", { name: c.name }),
      body: h("div", { class: "stack" },
        h("div", { class: "stack tight" }, radios[0], radios[1], radios[2], friendList),
        friends.length ? h("p", { class: "muted small" }, t("Friends who see it can also pick it when they generate a game: that puts you in their game."))
          : h("p", { class: "muted small" }, t("To share it with friends alone, add them first."), " ",
            h("a", { href: "#/friends", onclick: () => modal.close() }, t("Add friends")))),
      actions: [h("button", { class: "btn", type: "button", onclick: () => modal.close() }, t("Cancel")),
        c.shared ? h("button", { class: "btn", type: "button", onclick: action(async () => { await stopSharing(c); modal.close(); }) }, t("Stop sharing")) : null,
        save],
    });
  }

  // who sees a shared config, in a few words
  function audience(c) {
    if (c.share_with === "friends") return t("shared with your friends");
    if (c.share_with === "chosen") {
      return c.shared_with?.length === 1 ? t("shared with {name}", { name: c.shared_with[0].username })
        : plural(c.shared_with?.length || 0, "shared with {n} friend", "shared with {n} friends");
    }
    return t("shared");
  }

  // Configs other players share, by game (gameGroups): look at one, download it, or copy it into your own. The search
  // stays where it is while the groups below it change, so it keeps the focus.
  let shared = [];
  const sharedGroups = gameGroups("apm-shared-groups");
  const sharedSearch = h("input", { class: "input", type: "search", placeholder: t("Search by file, player name, game or who shares it…"),
    "aria-label": t("Search shared YAMLs") });
  sharedSearch.oninput = () => drawSharedGroups();
  function drawShared(list) {
    shared = list;
    clear(sharedHost).append(h("div", { class: "stack", style: { padding: "18px 16px 4px" } },
      h("h2", {}, t("Shared by players")),
      h("p", { class: "muted small" }, t("YAMLs players offer to everyone, and those your friends share with you. Copy one into your YAMLs to use it or change it; the original stays as it is."),
        canGenerate() ? [" ", t("Your friends' YAMLs can also be picked when you generate a game, which puts your friend in it.")] : null)));
    if (!shared.length) {
      sharedHost.append(h("p", { class: "muted list-none" }, t("Nobody shares a YAML yet. Share one of yours with the Share button next to it.")));
      return;
    }
    sharedHost.append(h("div", { class: "row list-tools" }, sharedGroups.allButton, h("div", { class: "grow list-search" }, sharedSearch)),
      sharedGroups.host);
    drawSharedGroups();
  }

  function drawSharedGroups() {
    const q = sharedSearch.value.trim().toLowerCase();
    sharedGroups.draw(shared.filter((c) => !q || [c.name, ...c.player_names, ...c.games, c.mine ? "" : c.owner]
      .some((text) => (text || "").toLowerCase().includes(q))), {
      filtering: !!q,
      none: h("p", { class: "muted list-none" }, t("Nothing matches.")),
      head: [[t("File"), "34%"], [t("Player name"), "22%"], [t("Shared by"), "22%"], [""]],
      row: (c, several) => h("tr", {},
        h("td", {}, h("button", { class: "link slot-name", type: "button", onclick: () => preview(c) }, c.name),
          several ? h("div", { class: "group-games" }, chips(c.games, c.missing_games)) : null,
          c.description ? h("div", { class: "muted small" }, c.description) : null),
        h("td", {}, c.player_names.length ? c.player_names.join(", ") : h("span", { class: "muted" }, t("from file name"))),
        h("td", {}, c.mine ? badge(t("you"), "accent") : [c.owner, c.from_friend ? [" ", badge(t("friend"), "ok")] : null],
          h("div", { class: "muted small" }, [c.mine ? audience(c) : c.share_with !== "everyone" ? t("with friends only") : null, fmtAgo(c.shared_at)]
            .filter(Boolean).flatMap((part, i) => (i ? [" · ", part] : [part])))),
        h("td", { class: "actions" }, h("div", { class: "row", style: { justifyContent: "flex-end" } },
          c.mine ? h("button", { class: "btn sm", type: "button", onclick: action(() => shareDialog(c)) }, icon("users", 14), t("Share…"))
            : admin ? h("button", { class: "btn sm", type: "button", onclick: action(() => stopSharing(c)) }, t("Stop sharing")) : null,
          c.mine ? null : h("button", { class: "btn sm", type: "button", onclick: () => copyDialog(c) }, icon("copy", 14), t("Copy")),
          h("a", { class: "btn sm ghost icon-only", href: `/api/configs/${c.id}/download`, "aria-label": t("Download"), title: t("Download") }, icon("download", 14))))),
    });
  }

  async function preview(c) {
    let detail;
    try {
      detail = await get(`/api/configs/shared/${c.id}`);
    } catch (err) {
      toast(err.message, "error");
      await load();
      return;
    }
    const text = h("textarea", { class: "input editor", readOnly: true, rows: 18, wrap: "off", spellcheck: false, "aria-label": "YAML" });
    text.value = detail.content;
    const modal = openModal({
      title: detail.name, wide: true,
      body: h("div", { class: "stack" },
        h("div", { class: "row" }, chips(detail.games, detail.missing_games), h("span", { class: "muted small" },
          t("Shared by {owner}, changed {ago}", { owner: detail.owner, ago: fmtAgo(detail.updated_at) }))),
        detail.description ? h("p", {}, detail.description) : null, text),
      actions: [h("button", { class: "btn", type: "button", onclick: () => modal.close() }, t("Close")),
        detail.mine ? null : h("button", { class: "btn primary", type: "button", onclick: () => { modal.close(); copyDialog(detail); } },
          icon("copy", 14), t("Copy to my YAMLs"))],
    });
  }

  function copyDialog(c) {
    const single = c.player_names.length <= 1;
    const name = h("input", { class: "input", maxLength: 16, value: single ? defaultPlayerName() : "", autocomplete: "off" });
    const copy = h("button", { class: "btn primary", type: "button" }, icon("copy", 14), t("Copy"));
    copy.onclick = action(async () => {
      const created = await post(`/api/configs/${c.id}/copy`, { player_name: name.value.trim() || null });
      modal.close();
      toast(t("Copied to your YAMLs"), "success");
      location.hash = `#/configs/${created.id}`;
    });
    const modal = openModal({
      title: t("Copy {name}", { name: c.name }),
      body: h("div", { class: "stack" },
        h("p", { class: "muted" }, t("The copy is yours: changing it does not change the original, and the original changing does not change it.")),
        field(t("Your player name"), name, single
          ? (c.player_names.length ? t("Replaces {name} in the file. Every player in a game needs a different name.", { name: c.player_names[0] })
            : t("Every player in a game needs a different name."))
          : t("This file holds several players. Leave this empty and change their names in the copy."))),
      actions: [h("button", { class: "btn", type: "button", onclick: () => modal.close() }, t("Cancel")), copy],
    });
    name.focus();
  }

  // The user's configs (everyone's for an administrator who asks), by game (gameGroups). The search stays where it is
  // while the groups below it change, so it keeps the focus.
  let configs = [];
  const groups = gameGroups("apm-yaml-groups");
  const search = h("input", { class: "input", type: "search", placeholder: t("Search by file, player name or game…"),
    "aria-label": t("Search YAMLs") });
  search.oninput = () => drawTable();
  const card = h("div", { class: "card flush", style: { marginTop: "14px" } },
    h("div", { class: "row list-tools" }, groups.allButton, h("div", { class: "grow list-search" }, search)), groups.host);

  function draw(list) {
    configs = list;
    clear(listHost);
    if (!configs.length) {
      listHost.append(dropArea(
        h("h3", {}, t("No YAMLs yet")),
        h("p", { class: "muted" }, t("A YAML file tells the randomizer which game you play and how it should be set up. Drop files here, or:")),
        h("div", { class: "row center" },
          h("button", { class: "btn primary", type: "button", onclick: pickFiles }, icon("upload", 14), t("Upload YAML files")),
          h("a", { class: "btn", href: "#/configs/new" }, icon("file", 14), t("Create a YAML")))));
      return;
    }
    listHost.append(dropArea(null), card);
    drawTable();
  }

  function drawTable() {
    const q = search.value.trim().toLowerCase();
    groups.draw(configs.filter((c) => !q || [c.name, ...c.player_names, ...c.games, showAll ? c.owner : ""]
      .some((text) => (text || "").toLowerCase().includes(q))), {
      filtering: !!q,
      none: h("p", { class: "muted list-none" }, t("Nothing matches.")),
      head: showAll ? [[t("Owner"), "11%"], [t("File"), "27%"], [t("Player name"), "17%"], [t("Updated"), "11%"], [""]]
        : [[t("File"), "32%"], [t("Player name"), "20%"], [t("Updated"), "12%"], [""]],
      row: (c, several) => h("tr", {},
        showAll ? h("td", {}, c.owner) : null,
        h("td", {}, h("a", { href: `#/configs/${c.id}`, class: "slot-name" }, c.name),
          c.source_game_id ? [" ", h("a", { href: `#/games/${c.source_game_id}` }, badge(t("from a game"), "accent"))] : null,
          c.shared ? [" ", h("span", { title: (c.shared_with || []).map((f) => f.username).join(", ") || undefined }, badge(audience(c), "ok"))] : null,
          several ? h("div", { class: "group-games" }, chips(c.games, c.missing_games)) : null,
          h("div", { class: "muted small" }, fmtBytes(c.size))),
        h("td", {}, c.player_names.length ? c.player_names.join(", ") : h("span", { class: "muted" }, t("from file name"))),
        h("td", { class: "muted" }, fmtAgo(c.updated_at)),
        h("td", { class: "actions" }, h("div", { class: "row", style: { justifyContent: "flex-end" } },
          h("button", { class: "btn sm", type: "button", title: t("Find out whether the generator takes this YAML, without generating"),
            onclick: () => configCheckDialog({ name: c.name, load: async () => (await get(`/api/configs/${c.id}`)).content,
              editHref: `#/configs/${c.id}` }) }, icon("check", 14), t("Check")),
          h("a", { class: "btn sm", href: `#/configs/${c.id}` }, icon("edit", 14), t("Edit")),
          c.user_id === state.user.id ? h("button", { class: "btn sm ghost", type: "button",
            title: c.shared ? t("Change who sees this YAML, or stop sharing it") : t("Offer this YAML to the other players or to your friends"),
            onclick: action(() => shareDialog(c)) }, icon("users", 14), t("Share…"))
            : c.shared ? h("button", { class: "btn sm ghost", type: "button", onclick: action(() => stopSharing(c)) }, icon("users", 14), t("Stop sharing")) : null,
          h("a", { class: "btn sm ghost icon-only", href: `/api/configs/${c.id}/download`, "aria-label": t("Download"), title: t("Download") }, icon("download", 14)),
          h("button", { class: "btn sm ghost icon-only", type: "button", "aria-label": t("Delete"), title: t("Delete"), onclick: action(async () => {
            if (!(await confirmDialog(t("Delete {name}?", { name: c.name }), { danger: true, confirmText: t("Delete") }))) return;
            await del(`/api/configs/${c.id}`);
            toast(t("YAML deleted"), "success");
            await load();
          }) }, icon("trash", 14))))),
    });
  }

  const fileInput = h("input", { type: "file", multiple: true, accept: ".yaml,.yml,text/yaml", hidden: true });
  const pickFiles = () => fileInput.click();

  async function upload(files) {
    if (!files.length) return;
    const form = new FormData();
    for (const f of files) form.append("files", f);
    try {
      const result = await api("POST", "/api/configs", form);
      if (result.created.length) toast(plural(result.created.length, "Added {n} YAML", "Added {n} YAMLs"), "success");
      groups.open(result.created);
      for (const e of result.errors) toast(`${e.filename}: ${tServer(e.error)}`, "error");
      const games = [...new Set(result.created.flatMap((c) => c.missing_games))];
      promptMissingGames(games.map((game) => ({
        game, configs: result.created.filter((c) => c.missing_games.includes(game)).map((c) => ({ id: c.id, name: c.name })),
      })), load);
    } catch (err) {
      toast(err.message, "error");
    }
    await load();
  }
  fileInput.onchange = () => { upload([...fileInput.files]); fileInput.value = ""; };

  function dropArea(...content) {
    const zone = h("div", { class: "dropzone" }, content.filter(Boolean).length ? content : t("Drop YAML files here to add them"));
    zone.ondragover = (e) => { e.preventDefault(); zone.classList.add("over"); };
    zone.ondragleave = () => zone.classList.remove("over");
    zone.ondrop = (e) => { e.preventDefault(); zone.classList.remove("over"); upload([...e.dataTransfer.files]); };
    if (!content.filter(Boolean).length) zone.onclick = pickFiles;
    return zone;
  }

  const allToggle = admin ? checkbox(t("Show everyone's YAMLs"), false) : null;
  if (allToggle) allToggle.input.onchange = () => { showAll = allToggle.input.checked; load(); };

  root.append(
    pageHeader(admin ? t("Player YAMLs") : t("My YAMLs"), t("YAML files that describe how each player's game is randomized."),
      allToggle,
      h("button", { class: "btn", type: "button", onclick: pickFiles }, icon("upload", 14), t("Upload YAML")),
      h("a", { class: "btn primary", href: "#/configs/new" }, icon("plus", 14), t("New YAML"))),
    fileInput, missingHost, listHost, sharedHost);
  await load();
  if (query.get("shared")) sharedHost.scrollIntoView({ block: "start" });
}
