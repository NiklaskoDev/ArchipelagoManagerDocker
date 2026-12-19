import { h, clear, icon, toast, action, confirmDialog, openModal, fmtBytes, fmtAgo, fmtDate, fmtUntil, fmtSpan, shortName,
         toLocalInput, fromLocalInput, withNodes, setText, copyText } from "../util.js";
import { api, get, post, patch, del, isAdmin, canGenerate, state } from "../api.js";
import { stateBadge, badge, chips, progressBar, progressLabelChars, copyField, copyButton, controlButtons, banner, field, checkbox, select,
         missingGamesPanel, isActive, serverOptionsForm, deliveryStatus, canLaunch, launchButton, watchUrl, dropdown, empty } from "../components.js";
import { t, tServer, plural, lang, live } from "../i18n.js";
import { textClientSection } from "../textclient.js";
import { activitySection } from "../feed.js";
import { awaySummary } from "../away.js";
import { progressSection, playedText } from "../progresschart.js";
import { recapSection } from "../recap.js";
import { sphereSection } from "../spheres.js";
import { spoilerSection } from "../spoiler.js";
import { personButton } from "../people.js";
import { every } from "../live.js";

// what a backup was made for, and the kind of a game file, as the server names them
const BACKUP_REASONS = () => ({ auto: t("automatic"), manual: t("made by hand"), "before-reset": t("before a reset"), "before-restore": t("before a restore"),
  "before-import": t("before taking over from archipelago.gg") });
const FILE_KINDS = () => ({ patch: t("patch"), spoiler: t("spoiler"), yaml: t("yaml"), other: t("other") });
// what a player says about how they are doing (PUT /api/games/{id}/slots/{slot}/status)
const SLOT_STATUSES = { playing: ["ok", () => t("Playing")], stuck: ["warn", () => t("Stuck")], away: ["muted", () => t("On a break")] };
// A slot that reached its goal, or whose player released the rest of their items: nothing is left for them to do
const isDone = (slot) => slot.status === "goal" || slot.status === "released";
const STATUS_NOTE_LENGTH = 140;

export default async function render({ root, params, cleanup, isCurrent, query, setTitle, setUnread }) {
  const id = Number(params[0]);
  const admin = isAdmin();
  let game = await get(`/api/games/${id}`);
  const manage = game.can_manage;  // an administrator, or the organizer who added or generated the game
  const users = manage ? await get("/api/users/names") : [];
  const apVersions = manage ? await get("/api/ap-versions") : null;

  const headerHost = h("div");
  // what happened while the player was away, for players of the game
  const awayHost = game.my_slots.length ? awaySummary({ gameId: id, cleanup, isCurrent }) : h("div");
  const infoHost = h("div");
  const trackerHost = h("div");
  const chatHost = h("div");
  const progressHost = h("div");
  const archiveHost = h("div");
  const slotsHost = h("div");
  let drawnSignature = "";

  // -------------------------------------------------------------------------------------------------------------------
  // header
  // -------------------------------------------------------------------------------------------------------------------
  function drawHeader() {
    setTitle(game.name);
    clear(headerHost).append(
      h("div", { class: "muted small" }, h("a", { href: "#/games" }, t("← All games"))),
      h("div", { class: "page-head", style: { marginTop: "8px" } },
        h("div", {},
          h("div", { class: "row" }, h("h1", {}, game.name), stateBadge(game.state), game.race_mode ? badge(t("Race mode"), "warn") : null,
            game.finished_at ? badge(t("Finished"), "ok") : null),
          h("p", { class: "muted" }, live(() => [
            game.seed_name ? t("Seed {name}", { name: game.seed_name }) : null,
            game.source === "generated" ? t("generated here") : t("uploaded"),
            t("added {date}", { date: fmtDate(game.created_at) }),
          ].filter(Boolean).join(" · ")))),
        h("div", { class: "page-actions" }, controlButtons(game, applyGame),
          // the same configs and options once more, with a new seed
          game.job_available && canGenerate()
            ? h("a", { class: "btn sm", href: `#/generate?from=${game.job_id}` }, icon("restart", 14), t("Generate again")) : null)),
      startBanner(),
      waitingBanner(),
      heldBanners(),
      offersBanner(),
      game.state === "crashed" ? banner("error", icon("alert", 18), h("div", { class: "grow" },
        h("strong", {}, t("The server stopped unexpectedly.")), " ", game.error ? tServer(game.error) : t("See the console for details."))) : null,
      game.ap_version_missing ? banner("error", icon("alert", 18), h("div", { class: "grow" },
        h("strong", {}, t("Archipelago {version} is not installed on this server.", { version: game.ap_version })), " ",
        admin ? t("This game runs on it. Install it again under Admin → Settings, or choose another version in the game's settings.")
          : t("This game runs on it, so it cannot start until an administrator installs it again."))) : null,
      game.missing_games.length ? missingGamesPanel(game.missing_games.map((g) => ({ game: g, configs: [], games: [{ id, name: game.name }], pending: [] })),
        refresh) : null);
  }

  // A planned start: when, when the server opens, and a clock counting down to it
  let startTimer = null;
  cleanup(() => clearInterval(startTimer));
  function startBanner() {
    clearInterval(startTimer);
    const start = game.start;
    if (!start || start.stage === "started") return null;
    const left = h("strong");
    const tick = () => {
      const s = Math.round(start.at - Date.now() / 1000);
      setText(left, s <= 0 ? t("now") : s < 60 ? t("in {n} s", { n: s }) : fmtUntil(start.at));
    };
    tick();
    startTimer = setInterval(tick, 1000);
    const opened = start.stage === "opened";
    const how = [
      opened ? t("The server is open: connect now and get ready.")
        : start.open_minutes ? t("The server opens at {time}, so everyone can connect and get ready first.", { time: fmtDate(start.opens_at) })
          : t("The server opens at the start."),
      start.countdown ? t("A countdown in every client ends at the start.") : null,
    ].filter(Boolean).join(" ");
    return banner(opened ? "ok" : "info", icon("calendar", 18), h("div", { class: "grow" },
      h("div", {}, t("Starts {date}", { date: fmtDate(start.at) }), " · ", left), h("div", { class: "muted small" }, how)),
      h("a", { class: "btn sm", href: live(() => `/api/games/${id}/start.ics?lang=${lang}`), title: t("A calendar file, with a reminder when the server opens") },
        icon("calendar", 14), t("Add to calendar")));
  }

  // The player was reminded that the others play on without them (reminders.py)
  function waitingBanner() {
    return game.my_slots.filter((s) => s.idle_since).map((mine) => {
      const slot = game.slots.find((s) => s.slot === mine.slot);
      return banner("warn", icon("bell", 18), h("div", { class: "grow" },
        h("div", {}, t("You have not played {slot} for {time}, and the others play on.", { slot: mine.name, time: fmtSpan(Date.now() / 1000 - mine.idle_since) })),
        h("div", { class: "muted small" }, t("Say how you are doing, so the others know. No time any more? Hand the slot over and someone plays on from where you are."))),
      slot ? h("div", { class: "row" },
        h("button", { class: "btn sm", type: "button", onclick: () => statusDialog(slot) }, t("Set status")),
        slot.handover ? null : h("button", { class: "btn sm", type: "button", onclick: () => handoverDialog(slot) }, t("Hand over"))) : null);
    });
  }

  // Players at their goal whose worlds still hold items of players who play on: the server's release mode leaves them
  // there until the player releases them (holding.py). The player sees it about their own slots, the others about the
  // slots that hold some of theirs; whoever runs the game can release them on the player's behalf.
  function heldBanners() {
    const mine = game.slots.filter((s) => s.mine && s.held);
    const theirs = game.slots.filter((s) => !s.mine && s.held_for_me);
    if (!mine.length && !theirs.length) return null;
    return h("div", { class: "stack tight page-banner" },
      mine.map((s) => banner("warn", icon("package", 18), h("div", { class: "grow" },
        h("div", {}, plural(s.held, "You reached your goal with {slot}, but an item of a player who plays on is still in your world.",
          "You reached your goal with {slot}, but {n} items of players who play on are still in your world.", { slot: s.name })),
        h("div", { class: "muted small" }, game.players_can_release
          ? t("Release them, so they reach their players without anyone checking your locations.")
          : t("On this server only whoever runs the game can send them out."))),
      game.players_can_release ? releaseMineButton(s) : manage ? releaseForButton(s) : null)),
      theirs.map((s) => banner("info", icon("package", 18), h("div", { class: "grow" },
        h("div", {}, plural(s.held_for_me, "{slot} reached their goal, but an item of yours is still in their world.",
          "{slot} reached their goal, but {n} of your items are still in their world.", { slot: s.name })),
        h("div", { class: "muted small" }, game.players_can_release
          ? t("They are reminded to release them.")
          : t("On this server only whoever runs the game can send them out."))),
      manage ? releaseForButton(s) : null)));
  }

  // !release for the viewer's own slot, through their text client connection (slot_action), as the tracker offers it
  function releaseMineButton(slot) {
    const running = game.state === "running";
    return h("button", { class: "btn sm", type: "button", disabled: !running,
      title: running ? t("Sends the items still in your world to their players (!release)") : t("Start the server first"),
      onclick: action(async () => {
        if (!(await confirmDialog(t("Every item still in your world goes to the player it belongs to, as if you had checked all your locations. This cannot be undone."),
          { title: t("Release your items?"), confirmText: t("Release my items"), danger: true }))) return;
        const result = await post(`/api/games/${id}/slots/${slot.slot}/action`, { action: "release" });
        toast(result.done ? t("Released: your remaining items are on their way to their players.") : tServer(result.message),
          result.done ? "success" : "error", result.done ? 4500 : 8000);
        if (result.done) setTimeout(refresh, 2500);  // the server saves right away
      }) }, t("Release my items"));
  }

  // /release on the server's console, for whoever runs the game (release_items)
  function releaseForButton(slot) {
    const running = game.state === "running";
    return h("button", { class: "btn sm", type: "button", disabled: !running,
      title: running ? t("Sends the items still in the world of {slot} to their players (/release)", { slot: slot.name }) : t("Start the server first"),
      onclick: action(async () => {
        if (!(await confirmDialog(t("Every item still in the world of {slot} goes to the player it belongs to, as if all its locations were checked. This cannot be undone.", { slot: slot.name }),
          { title: t("Release the items of {slot}?", { slot: slot.name }), confirmText: t("Release for them"), danger: true }))) return;
        await post(`/api/games/${id}/slots/${slot.slot}/release-items`);
        toast(t("The server releases the items of {slot}.", { slot: slot.name }), "success");
        setTimeout(refresh, 2500);
      }) }, t("Release for them"));
  }

  // Slots their players hand over to this user, or to whoever takes them
  function offersBanner() {
    if (!game.offered_slots.length) return null;
    return h("div", { class: "stack tight page-banner" }, game.offered_slots.map((o) => banner("info", icon("users", 18),
      h("div", { class: "grow" },
        h("div", {}, o.to_me ? t("{owner} wants to hand {slot} ({game}) over to you.", { owner: o.from, slot: o.name, game: o.game })
          : t("{owner} is looking for someone to take over {slot} ({game}).", { owner: o.from, slot: o.name, game: o.game })),
        h("div", { class: "muted small" }, o.note ? `“${o.note}” · ` : "", t("You get its files and continue where they left off."))),
      h("div", { class: "row" }, acceptButton(o, "primary"), o.to_me ? declineButton(o) : null))));
  }

  function acceptButton(slot, kind = "") {
    return h("button", { class: `btn sm ${kind}`, type: "button", onclick: action(async () => {
      if (!(await confirmDialog(t("You become the player of {slot}: its files, its YAML and everything found so far are yours, and {owner} no longer plays it.",
        { slot: slot.name, owner: slot.handover?.from ?? slot.from }), { title: t("Take over {slot}?", { slot: slot.name }), confirmText: t("Take over") }))) return;
      const result = await post(`/api/games/${id}/slots/${slot.slot}/handover/accept`);
      applyGame(result);
      toast(t("You now own {slot}", { slot: slot.name }), "success");
      if (result.configs_added) toast(t("Your YAML was added to “My YAMLs”"), "success");
    }) }, t("Take over"));
  }

  function declineButton(slot) {
    return h("button", { class: "btn sm ghost", type: "button", onclick: action(async () => {
      const result = await del(`/api/games/${id}/slots/${slot.slot}/handover`);
      toast(t("You said no to {slot}", { slot: slot.name }), "success");
      if (result.declined) location.hash = "#/games";  // the game was only visible for the offer
      else applyGame(result);
    }) }, t("No, thanks"));
  }

  // The player hands their slot over: to a user they name, or to whoever takes it. It stays theirs until then.
  function handoverDialog(slot) {
    let anyone = true;
    const name = `handover-${slot.slot}`;
    const user = h("input", { class: "input", autocomplete: "off", disabled: true, placeholder: t("Their user name on this server") });
    const choices = [[true, t("Whoever takes it"), game.visibility === "all" ? t("Everyone on this server can see this game and take the slot.")
      : t("Everyone in this game can take the slot.")], [false, t("A particular user"), t("Only they can take it; they see this game until they do or say no.")]];
    const radios = choices.map(([value, label, hint]) => {
      const input = h("input", { type: "radio", name, checked: value === anyone });
      input.onchange = () => { anyone = value; user.disabled = anyone; if (!anyone) user.focus(); };
      return h("label", { class: "check" }, input, h("span", {}, label, h("span", { class: "hint" }, hint)));
    });
    const note = h("input", { class: "input", maxlength: STATUS_NOTE_LENGTH, placeholder: t("For example: I have no time any more, the next item is in the Water Temple") });
    const save = h("button", { class: "btn primary", type: "button" }, t("Hand over"));
    const modal = openModal({
      title: t("Hand over {slot}", { slot: slot.name }),
      body: h("div", { class: "stack" },
        h("p", { class: "muted small" }, t("Whoever takes the slot over gets its files and its YAML, and plays on from where you are. Until then it stays yours, and you can take the offer back.")),
        h("div", { class: "stack tight" }, radios), field(t("User"), user), field(t("Note"), note)),
      actions: [h("button", { class: "btn", type: "button", onclick: () => modal.close() }, t("Cancel")), save],
    });
    save.onclick = action(async () => {
      if (!anyone && !user.value.trim()) throw new Error(t("Enter the user name of whoever should take it over"));
      applyGame(await api("PUT", `/api/games/${id}/slots/${slot.slot}/handover`, { to: anyone ? null : user.value.trim(), note: note.value }));
      modal.close();
      toast(t("{slot} is offered", { slot: slot.name }), "success");
    });
  }

  // Who a slot is handed over to, and what the viewer can do about it
  function handoverLine(slot) {
    const o = slot.handover;
    if (!o) return null;
    const mine = slot.mine || manage;
    return h("div", { class: "stack tight" },
      h("span", { class: "small" }, badge(t("Handing over"), "warn"), " ",
        o.to ? (o.to_me ? t("to you") : t("to {user}", { user: o.to })) : t("to whoever takes it")),
      o.note ? h("span", { class: "muted small" }, o.note) : null,
      h("div", { class: "row" },
        o.can_accept && !slot.mine ? acceptButton(slot, "primary") : null,
        o.to_me ? declineButton(slot) : null,
        mine ? h("button", { class: "btn sm ghost", type: "button", onclick: action(async () => {
          applyGame(await del(`/api/games/${id}/slots/${slot.slot}/handover`));
          toast(t("The offer is taken back"), "success");
        }) }, t("Take back")) : null));
  }

  // A game that falls asleep: a player's visit wakes it up, and keeps it from falling asleep for a while
  const wakes = () => game.sleep_minutes && game.my_slots.length && !game.finished_at && ["sleeping", "running"].includes(game.state);
  async function wake() {
    const next = await post(`/api/games/${id}/wake`);
    if (isCurrent()) applyGame(next);
  }
  function sleepNote() {
    if (game.state === "sleeping") {
      return h("div", { class: "row spread" },
        h("span", { class: "muted small" }, t("It wakes up when one of its players opens this page.")),
        game.my_slots.length && !game.can_control
          ? h("button", { class: "btn sm primary", type: "button", onclick: action(wake) }, icon("play", 14), t("Wake up")) : null);
    }
    if (!game.sleep_minutes || !isActive(game)) return null;
    return h("p", { class: "muted small" }, plural(game.sleep_minutes,
      "Falls asleep after {n} minute with nobody connected. Opening this page wakes it up again.",
      "Falls asleep after {n} minutes with nobody connected. Opening this page wakes it up again."));
  }

  function drawInfo() {
    const running = game.state === "running";
    clear(infoHost).append(h("div", { class: "card stack" },
      h("div", { class: "card-head" }, h("h2", {}, t("Connect")),
        game.state === "sleeping" ? h("span", { class: "muted small" }, t("The server is asleep."))
          : !running && game.state !== "starting" ? h("span", { class: "muted small" }, t("The server is not running right now.")) : null),
      sleepNote(),
      h("dl", { class: "kv" },
        h("dt", {}, t("Server")), h("dd", {}, game.address ? h("div", { class: "row" }, copyField(game.address),
          game.tls ? h("span", { class: "badge ok" }, icon("lock", 12), t("encrypted")) : null)
          : h("span", { class: "muted" }, game.state === "sleeping" ? t("Gets a port when it wakes up") : t("No port assigned"))),
        game.password ? [h("dt", {}, t("Password")), h("dd", {}, copyField(game.password))] : null,
        game.my_slots.length ? [h("dt", {}, plural(game.my_slots.length, "Your slot", "Your slots")),
          h("dd", { class: "stack" }, game.slots.filter((s) => s.mine).map(mySlot), allMyFiles())] : null,
        h("dt", {}, "Archipelago"), h("dd", {}, game.ap_version || "—",
          game.ap_version_own ? h("span", { class: "muted small" }, " ", t("(use a client of this version)")) : null),
        h("dt", {}, t("Progress")), h("dd", {}, progressBar(game.progress.checked, game.progress.total)),
        game.spectate_token ? [h("dt", {}, t("Spectators")), h("dd", {}, spectateLinks())] : null),
      h("p", { class: "muted small" }, game.password
        ? t("In your Archipelago client, enter the server address, your slot name and the password.")
        : t("In your Archipelago client, enter the server address and your slot name."),
        game.tls && game.address ? [" ", withNodes(t("The connection is encrypted; a client that does not find that out by itself takes {address}."),
          { address: h("span", { class: "mono" }, `wss://${game.address}`) })] : null,
        game.my_slots.length && canLaunch(game) ? [" ", t("Or press “{button}”: with Archipelago installed, its Launcher opens the client for your game already connected (the Text Client, if your game's client does not take links).",
          { button: t("Open in Archipelago") })] : null),
      !manage && game.claimable && !game.my_slots.length ? h("div", { class: "row" },
        h("span", { class: "muted small grow" }, t("Find your slot among the players and press “{button}” to get your files.", { button: t("This is mine") })),
        h("button", { class: "btn sm", type: "button", onclick: () => showTab("players") }, icon("users", 14), t("Players"))) : null));
  }

  // The game's spectator page and its overlay, for everyone in the game to pass on: to viewers, or into their stream
  function spectateLinks() {
    const page = watchUrl(game.spectate_token), overlay = watchUrl(game.spectate_token, true);
    return h("div", { class: "row" },
      h("a", { class: "btn sm", href: page, target: "_blank", rel: "noopener" }, icon("eye", 14), t("Spectator page")),
      h("button", { class: "btn sm ghost", type: "button", title: page, onclick: () => copyText(page, t("Spectator link copied")) },
        icon("copy", 14), t("Copy link")),
      h("button", { class: "btn sm ghost", type: "button", title: t("Transparent, with every player's progress and the race clock. A width of about 400 pixels suits it."),
        onclick: () => copyText(overlay, t("Overlay link copied")) }, icon("copy", 14), t("Overlay for OBS")));
  }

  // One of the viewer's slots: what they connect with, its files, how they are doing, and handing it on
  function mySlot(s) {
    const said = s.player_status && !isDone(s) ? SLOT_STATUSES[s.player_status] : null;
    return h("div", { class: "stack tight" },
      h("div", { class: "row" }, copyField(s.name), h("span", { class: "muted" }, s.game), canLaunch(game) ? launchButton(game, s) : null),
      s.type === 1 ? h("div", { class: "row" },
        s.files.map(fileButton),
        said ? h("span", { class: "slot-said", title: fmtDate(s.status_at) }, h("span", { class: `badge ${said[0]}` }, said[1]()),
          s.status_note ? h("span", { class: "small" }, ` ${s.status_note}`) : null) : null,
        !isDone(s) ? h("button", { class: "btn sm ghost", type: "button", onclick: () => statusDialog(s) },
          s.player_status ? t("Change status") : t("Set status")) : null,
        s.handover ? null : h("button", { class: "btn sm ghost", type: "button", title: t("Let someone else play on from where you are"),
          onclick: () => handoverDialog(s) }, t("Hand over")),
        h("button", { class: "btn sm ghost", type: "button", onclick: action(() => leaveSlot(s)) }, t("Leave slot"))) : null,
      handoverLine(s));
  }

  // The player gives up a slot: it stays in the game with its progress, for someone else (or nobody) to take. In a game
  // for its players only, leaving the last slot there is leaving the game too.
  async function leaveSlot(s) {
    const lastHere = game.visibility === "participants" && game.my_slots.length === 1 && !manage;
    const message = [t("{slot} stays in the game with everything found in it so far, but is no longer yours.", { slot: s.name }),
      game.claimable ? t("You can claim it again as long as nobody else has.") : t("Only whoever runs the game can give it back to you."),
      lastHere ? t("You will no longer see this game.") : null].filter(Boolean).join(" ");
    if (!(await confirmDialog(message, { title: t("Leave {slot}?", { slot: s.name }), confirmText: t("Leave slot") }))) return;
    const result = await post(`/api/games/${id}/slots/${s.slot}/unclaim`);
    toast(t("You left {slot}", { slot: s.name }), "success");
    if (result.left) location.hash = "#/games";
    else applyGame(result);
  }

  function allMyFiles() {
    const count = game.slots.filter((s) => s.mine).flatMap((s) => s.files).length;
    return count > 1 ? h("div", {}, h("a", { class: "btn sm", href: `/api/games/${id}/my-files.zip` }, icon("download", 14), t("Download all my files"))) : null;
  }

  function fileButton(f) {
    return h("a", { class: "btn sm", href: `/api/games/${id}/files/${f.id}`, title: f.filename },
      icon("download", 14), shortName(f.filename), h("span", { class: "muted" }, fmtBytes(f.size)));
  }
  // in the slots table just the icon, so the status and what the players say about it have the room
  function fileIcon(f) {
    const label = t("Download {file} ({size})", { file: f.filename, size: fmtBytes(f.size) });
    return h("a", { class: "btn sm icon-only", href: `/api/games/${id}/files/${f.id}`, title: label, "aria-label": label }, icon("download", 14));
  }

  // -------------------------------------------------------------------------------------------------------------------
  // slots
  // -------------------------------------------------------------------------------------------------------------------
  // Whether the player is connected, and what they say about how they are doing. A click sets it for the player's own
  // slots, and for every slot when the viewer runs the game (set_slot_status lets them).
  function statusCell(slot) {
    if (slot.type === 2) return h("span", { class: "muted" }, t("Group"));
    if (slot.type !== 1) return h("span", { class: "muted" }, t("Spectator"));
    // released: the player gave the rest of their items away without reaching their goal, and is done all the same
    const kind = { online: "ok", goal: "ok", released: "ok", offline: "muted" }[slot.status];
    const label = { online: t("Online"), goal: t("Goal complete"), released: t("Released"),
      offline: slot.last_activity ? t("Seen {ago}", { ago: fmtAgo(slot.last_activity) }) : t("Offline") }[slot.status];
    const said = slot.player_status && !isDone(slot) ? SLOT_STATUSES[slot.player_status] : null;
    const doneAt = slot.status === "goal" ? slot.goal_at : slot.status === "released" ? slot.released_at : null;
    const parts = [
      h("span", { class: "status-line" }, h("span", { class: `dot ${kind}` }), label),
      doneAt ? h("span", { class: "muted small" }, fmtDate(doneAt)) : null,
      said ? h("span", { class: "slot-said", title: fmtDate(slot.status_at) }, h("span", { class: `badge ${said[0]}` }, said[1]()),
        slot.status_note ? h("span", { class: "small" }, ` ${slot.status_note}`) : null) : null,
      // at their goal, with items of players who play on still in their world (heldBanners)
      slot.held ? h("span", { class: "muted small" }, plural(slot.held, "still holds {n} item for others", "still holds {n} items for others")) : null,
      slot.held && manage ? h("span", {}, releaseForButton(slot)) : null];
    if (isDone(slot) || !(slot.mine || manage)) return h("div", { class: "stack tight" }, parts);
    return h("button", { class: "status-edit", type: "button", onclick: () => statusDialog(slot),
      title: slot.mine ? t("Set your status") : t("Set the status of {slot}", { slot: slot.name }) },
      h("span", { class: "stack tight" }, parts, slot.mine && !said ? h("span", { class: "status-prompt small" }, t("Set status")) : null),
      icon("edit", 14));
  }

  // The player says how they are doing: everyone in the game sees it, and Discord hears when someone is stuck
  function statusDialog(slot) {
    let chosen = slot.player_status || "";
    const options = [["playing", t("Playing"), t("Busy with the game right now.")],
      ["stuck", t("Stuck"), t("Waiting for items from the others (BK). Say what you need.")],
      ["away", t("On a break"), t("Back later; nobody needs to wait for you.")],
      ["", t("No status"), null]];
    const name = `status-${slot.slot}`;
    // stuck: whose worlds hold the player's next items, for themselves and, if they say so, for the others (waiting.py)
    const share = checkbox(t("Tell the others whose worlds hold my next items"),
      false, t("In the Discord message that says you are stuck: only worlds and counts, never where."));
    const stuckHost = slot.mine && !game.race_mode ? h("div", { class: "stack tight", hidden: chosen !== "stuck" },
      waitingOnPanel(slot.slot), slot.player_status === "stuck" ? null : share) : null;
    const radios = options.map(([value, label, hint]) => {
      const input = h("input", { type: "radio", name, value, checked: value === chosen });
      input.onchange = () => { chosen = value; note.disabled = !chosen; if (stuckHost) stuckHost.hidden = chosen !== "stuck"; };
      return h("label", { class: "check" }, input, h("span", {}, label, hint ? h("span", { class: "hint" }, hint) : null));
    });
    const note = h("input", { class: "input", maxlength: STATUS_NOTE_LENGTH, value: slot.status_note || "", disabled: !chosen,
      placeholder: t("For example: need the Hookshot") });
    const save = h("button", { class: "btn primary", type: "button" }, t("Save"));
    const modal = openModal({
      title: slot.mine ? t("Your status in {slot}", { slot: slot.name }) : t("Set the status of {slot}", { slot: slot.name }),
      body: h("div", { class: "stack" }, h("div", { class: "stack tight" }, radios), field(t("Note"), note), stuckHost),
      actions: [h("button", { class: "btn", type: "button", onclick: () => modal.close() }, t("Cancel")), save],
    });
    save.onclick = action(async () => {
      applyGame(await api("PUT", `/api/games/${id}/slots/${slot.slot}/status`, { status: chosen || null, note: chosen ? note.value : "",
        share_waiting: chosen === "stuck" && share.input.checked }));
      modal.close();
      toast(t("Status saved"), "success");
    });
  }

  // Whose worlds hold the player's next progression items, worlds and counts only (waiting.py): on a click, as it tells
  // a little of where items are, and never in a race
  function waitingOnPanel(slotNumber) {
    const host = h("div", { class: "stack tight" });
    let shown = false;
    const show = async () => {
      const result = await get(`/api/games/${id}/slots/${slotNumber}/waiting-on`);
      shown = true;
      clear(host).append(waitingOnView(result));
    };
    host.append(h("div", { class: "stack tight" },
      h("div", {}, h("button", { class: "btn sm", type: "button", onclick: action(show) }, icon("users", 14), t("Who am I waiting on?"))),
      h("span", { class: "muted small" }, t("Shows whose worlds hold your next items: only worlds and counts, never where."))));
    host.refresh = () => (shown ? show().catch(() => {}) : null);  // the tracker, when the save changed
    return host;
  }

  function waitingOnView(result) {
    if (!result.left) return h("span", { class: "small" }, t("None of your progression items is left in any world."));
    return h("div", { class: "stack tight" },
      h("span", { class: "small" }, result.sphere != null
        ? t("Your next progression items (sphere {n}) are in:", { n: result.sphere }) : t("Your progression items are in:")),
      h("div", { class: "chips" }, result.worlds.map((w) => h("span", { class: "chip" },
        w.own ? t("your own world") : w.name, h("strong", {}, w.count)))),
      h("span", { class: "muted small" }, plural(result.left, "{n} progression item of yours is left in all.",
        "{n} progression items of yours are left in all.")));
  }

  function ownerCell(slot) {
    if (slot.type !== 1) return h("span", { class: "muted" }, "—");
    if (manage) {
      const sel = h("select", { class: "input", "aria-label": t("Owner of {slot}", { slot: slot.name }) },
        h("option", { value: "" }, t("— nobody —")),
        users.map((u) => h("option", { value: u.id, selected: u.id === slot.user_id }, u.username)));
      sel.onchange = async () => {
        try {
          const result = await post(`/api/games/${id}/slots/${slot.slot}/assign`, { user_id: sel.value ? Number(sel.value) : null });
          applyGame(result);
          if (result.configs_added) toast(plural(result.configs_added, "Copied {n} YAML file from this game into the user's library",
            "Copied {n} YAML files from this game into the user's library"), "success");
        } catch (err) { toast(err.message, "error"); applyGame(await get(`/api/games/${id}`)); }
      };
      // the owner's card opens from the slot's name instead (drawSlots)
      return h("div", { class: "stack tight" }, sel, handoverLine(slot));
    }
    if (slot.mine) return h("strong", {}, t("You"));  // what they do with it is under Connect
    if (slot.owner) {
      // their name opens their card (people.js); a disabled account (friend: null) has none
      const line = slot.friend ? personButton(slot.owner) : h("span", {}, slot.owner);
      return slot.handover ? h("div", { class: "stack tight" }, line, handoverLine(slot)) : line;
    }
    if (slot.claimable) {
      return h("button", { class: "btn sm primary", type: "button", onclick: action(async () => {
        const result = await post(`/api/games/${id}/slots/${slot.slot}/claim`);
        applyGame(result);
        toast(t("You now own {slot}", { slot: slot.name }), "success");
        if (result.configs_added) toast(t("Your YAML was added to “My YAMLs”"), "success");
      }) }, t("This is mine"));
    }
    return h("span", { class: "muted" }, t("unclaimed"));
  }

  // The slots in the order picked with a click on a column's header (on a phone, where the table has no header row, in
  // a list above it), by the slot's number at first; remembered in this browser. A slot with nothing in a column (a
  // group's progress, a slot nobody owns) comes last either way.
  const SLOT_ORDER_KEY = "apm-slots-order";
  const SLOT_FIRST_WAY = { slot: "asc", name: "asc", game: "asc", owner: "asc", progress: "desc", status: "asc" };
  let slotOrder = { key: "slot", dir: "asc" };
  try {
    const [key, dir] = (localStorage.getItem(SLOT_ORDER_KEY) || "").split(":");
    if (Object.hasOwn(SLOT_FIRST_WAY, key) && ["asc", "desc"].includes(dir)) slotOrder = { key, dir };
  } catch { /* private mode: by number */ }
  // picking the column the list is in order of already turns it around
  const orderSlots = (key, dir = slotOrder.key !== key ? SLOT_FIRST_WAY[key] : slotOrder.dir === "asc" ? "desc" : "asc") => {
    slotOrder = { key, dir };
    try { localStorage.setItem(SLOT_ORDER_KEY, `${key}:${dir}`); } catch { /* for this visit only */ }
    drawSlots();
  };
  // status: who is online, then the others by when they were last seen, then who reached their goal (the first first),
  // then who released their items
  const STATUS_RANK = { online: 0, offline: 1, goal: 2, released: 3 };
  const SLOT_VALUES = {
    slot: (s) => [s.slot],
    name: (s) => [s.name],
    game: (s) => [s.game],
    owner: (s) => (s.owner ? [s.owner] : null),
    progress: (s) => (s.type === 1 && s.locations ? [s.checked / s.locations, s.checked] : null),
    status: (s) => (s.type === 1 ? [STATUS_RANK[s.status] ?? 4,
      s.status === "offline" ? -(s.last_activity || 0) : s.status === "goal" ? s.goal_at || 0 : s.status === "released" ? s.released_at || 0 : 0] : null),
  };
  const compareValues = (a, b) => {
    for (let i = 0; i < a.length; i++) {
      const x = a[i], y = b[i];
      const c = typeof x === "string" ? x.localeCompare(y, undefined, { numeric: true, sensitivity: "base" }) : x - y;
      if (c) return c;
    }
    return 0;
  };
  function sortedSlots(slots) {
    const value = SLOT_VALUES[slotOrder.key], way = slotOrder.dir === "asc" ? 1 : -1;
    return [...slots].sort((a, b) => {
      const x = value(a), y = value(b);
      if (!x || !y) return (!x) - (!y) || a.slot - b.slot;
      return way * compareValues(x, y) || a.slot - b.slot;
    });
  }

  function drawSlots() {
    const rows = sortedSlots(game.slots);
    const labelChars = progressLabelChars(rows.filter((s) => s.type === 1).map((s) => [s.checked, s.locations]));
    // the players get their own files under Connect; whoever runs the game hands out everyone's
    const columns = [["slot", "#"], ["name", t("Player")], ["game", t("Game")], ["owner", t("Owner")], ["progress", t("Progress")],
      ["status", t("Status")], manage ? [null, t("Files")] : null].filter(Boolean);
    const head = ([key, label]) => {
      if (!key) return h("th", {}, label);
      const on = slotOrder.key === key;
      return h("th", { "aria-sort": on ? (slotOrder.dir === "asc" ? "ascending" : "descending") : null },
        h("button", { class: `sort${on ? ` ${slotOrder.dir}` : ""}`, type: "button", onclick: () => orderSlots(key),
          title: key === "slot" ? t("Slot number") : null }, label, on ? icon("expand", 12) : null));
    };
    const phoneOrder = select([["slot:asc", t("Slot number")], ["name:asc", t("Player, A to Z")], ["name:desc", t("Player, Z to A")],
      ["game:asc", t("Game, A to Z")], ["game:desc", t("Game, Z to A")], ["owner:asc", t("Owner, A to Z")], ["owner:desc", t("Owner, Z to A")],
      ["progress:desc", t("Most progress first")], ["progress:asc", t("Least progress first")], ["status:asc", t("By status")]],
    `${slotOrder.key}:${slotOrder.dir}`);
    phoneOrder.setAttribute("aria-label", t("Order"));
    phoneOrder.onchange = () => { const [key, dir] = phoneOrder.value.split(":"); orderSlots(key, dir); };
    clear(slotsHost).append(h("div", { class: "section" },
      h("div", { class: "section-head" }, h("h2", {}, t("Slots")), h("div", { class: "narrow-only" }, phoneOrder)),
      h("div", { class: "card flush table-wrap" }, h("table", { class: "table" },
        h("thead", {}, h("tr", {}, columns.map(head))),
        h("tbody", {}, rows.map((s) => h("tr", {},
          h("td", { class: "muted" }, s.slot),
          // whoever runs the game sees the owner in a select: the slot's name opens the owner's card (people.js)
          h("td", {}, manage && s.type === 1 && s.owner ? personButton(s.owner, { label: s.name, className: "slot-name" })
            : h("span", { class: "slot-name" }, s.name), s.mine ? [" ", badge(t("you"), "accent")] : null),
          h("td", {}, s.game),
          h("td", {}, ownerCell(s)),
          h("td", {}, s.type === 1 ? progressBar(s.checked, s.locations, { compact: true, labelChars }) : h("span", { class: "muted" }, "—")),
          h("td", { class: "status-cell" }, statusCell(s)),
          manage ? h("td", { class: "files-cell" }, s.files.length ? h("div", { class: "row tight" }, s.files.map(fileIcon))
            : h("span", { class: "muted" }, s.type === 1 ? t("no file") : "")) : null))))),
      !manage && game.claimable && !game.my_slots.length
        ? h("p", { class: "muted small", style: { marginTop: "8px" } }, t("Find your slot above and press “{button}” to get your files.", { button: t("This is mine") }),
          game.single_claim ? [" ", t("Each player can claim one slot.")] : null) : null,
      !manage && game.claimable && game.single_claim && game.my_slots.length && game.slots.some((s) => s.type === 1 && !s.user_id)
        ? h("p", { class: "muted small", style: { marginTop: "8px" } }, t("Each player can claim one slot. To swap, leave yours first.")) : null));
  }

  function signature() {
    return JSON.stringify([game.state, game.error, game.slots, game.progress, game.password, game.address, game.tls, game.missing_games, game.my_slots,
      game.finished_at, game.start, game.sleep_minutes, game.offered_slots, game.return_blocked,
      game.connected,  // Stop and Restart wait until nobody is connected
      game.spectate_token, game.players_can_release]);
  }
  function drawLive() {
    drawnSignature = signature();
    drawHeader();
    drawInfo();
    drawSlots();
    syncTracker();
    syncChat();
    if (game.can_archive) drawArchive();
    loadHistory().catch(() => {});  // progress, a goal or the archive changed
  }

  // -------------------------------------------------------------------------------------------------------------------
  // progress over time, and the results once everyone is done
  // -------------------------------------------------------------------------------------------------------------------
  let historySignature = "";
  const historyStops = [];
  cleanup(() => historyStops.splice(0).forEach((fn) => fn()));
  async function loadHistory() {
    const data = await get(`/api/games/${id}/history`);
    const { now: _now, ...rest } = data;
    const sig = JSON.stringify([rest, game.slots.filter((s) => s.mine).map((s) => s.slot)]);
    if (!isCurrent() || sig === historySignature) return;
    historySignature = sig;
    historyStops.splice(0).forEach((fn) => fn());
    // once the game is over, its recap above the results (recap.js); none for a game whose server never ran here
    const recap = data.finished_at && data.recorded_from ? await get(`/api/games/${id}/recap`).catch(() => null) : null;
    if (!isCurrent() || sig !== historySignature) return;
    clear(progressHost);
    if (!data.recorded_from) return;  // the server never ran since the manager keeps a history
    const mine = new Set(game.slots.filter((s) => s.mine).map((s) => s.slot));
    if (recap) progressHost.append(recapSection(recap));
    progressHost.append(h("div", { class: "section" }, h("div", { class: "card stack" },
      h("div", { class: "card-head" }, h("h2", {}, data.finished_at ? t("Results") : t("Progress over time")),
        h("span", { class: "muted small" }, playedText(data))),
      progressSection(data, { mine, cleanup: (fn) => historyStops.push(fn), table: Boolean(data.finished_at) }),
      h("p", { class: "muted small", style: { margin: 0 } }, t("Read from the server's save about once a minute while the server runs.")))));
  }
  every(30000, loadHistory, cleanup);

  // Games finish by themselves when everyone is done: reached their goal, or released their items. Whoever runs one, and
  // the player who generated it, can move it to the archive by hand: aborted, if not everyone got there.
  function drawArchive() {
    const aborting = !game.finished_at && game.goal_count + game.released_count < game.player_count;
    clear(archiveHost).append(h("div", { class: "card row spread" },
      h("div", {}, h("strong", {}, game.finished_at ? t("In the archive since {date}", { date: fmtDate(game.finished_at) }) : t("Archive")),
        game.outcome ? [" ", game.outcome === "finished" ? badge(t("Finished"), "ok") : badge(t("Aborted"), "muted")] : null,
        h("div", { class: "muted small" }, game.finished_at
          ? t("Games that are over are listed in the archive. Taking a game back out does not change its progress.")
          : t("A game moves to the archive by itself once every player has reached their goal or released their items. Move one there by hand when it will not be played to the end."))),
      // only an aborted game comes back, and only on an Archipelago version this server has (routes/games.py)
      game.return_blocked ? h("span", { class: "muted small" }, game.return_blocked === "finished"
        ? t("Every player reached their goal or released their items, so it stays in the archive.")
        : t("Archipelago {version} is not installed on this server, so it cannot come back.", { version: game.ap_version }))
        : h("button", { class: "btn", type: "button", onclick: action(async () => {
          if (aborting && !(await confirmDialog(t("Not every player has reached their goal or released their items, so it is listed as aborted. Its server is stopped; you can take the game back out later."),
            { title: t("Move this game to the archive?"), confirmText: t("Move to the archive") }))) return;
          applyGame(await post(`/api/games/${id}/archive`, { archived: !game.finished_at }));
        }) }, game.finished_at ? t("Back to the running games") : t("Move to the archive"))));
  }

  // Chat and activity in one card: what happens in the whole multiworld, for everyone, and for a player of the game the
  // text client, which chats and sends commands in their name. Rebuilt only when the viewer's own slots change.
  let chatKey = null;
  const chatStops = [];
  cleanup(() => chatStops.splice(0).forEach((fn) => fn()));
  const chatViewKey = `apm-chat-view-${id}`;
  function syncChat() {
    const names = game.my_slots.map((s) => s.name);
    const playing = game.slots.filter((s) => s.type === 1 && s.mine);
    const key = JSON.stringify([names, playing.map((s) => s.slot)]);
    if (key === chatKey) return;
    chatKey = key;
    chatStops.splice(0).forEach((fn) => fn());
    setUnread(0);
    const stop = (fn) => chatStops.push(fn);
    const activity = activitySection({ gameId: id, mySlots: names, cleanup: stop, isCurrent, onUnread: setUnread, bare: true });
    const head = h("div", { class: "card-head" }, h("h2", {}, playing.length ? t("Chat and activity") : t("Activity")));
    const card = h("div", { class: "card stack" }, head, activity);
    clear(chatHost).append(h("div", { class: "section" }, card));
    if (!playing.length) return;
    const client = textClientSection({ gameId: id, slots: playing, cleanup: stop, isCurrent, bare: true });
    const views = { activity: [activity, t("Activity")], client: [client, t("Text client")] };
    const buttons = Object.entries(views).map(([key, [, label]]) => {
      const button = h("button", { type: "button" }, label);
      button.onclick = () => show(key);
      return [key, button];
    });
    // which of the two this browser showed last for the game
    function show(view) {
      for (const [key, [node]] of Object.entries(views)) node.hidden = key !== view;
      for (const [key, button] of buttons) button.setAttribute("aria-pressed", String(key === view));
      try { localStorage.setItem(chatViewKey, view); } catch { /* private mode: for this visit only */ }
    }
    let last = null;
    try { last = localStorage.getItem(chatViewKey); } catch { /* private mode */ }
    head.append(h("div", { class: "switch", role: "group", "aria-label": t("Show") }, buttons.map(([, b]) => b)));
    card.append(client);
    show(last === "client" ? "client" : "activity");
  }

  // -------------------------------------------------------------------------------------------------------------------
  // tracker: what a slot received, which of its locations are checked, and its hints
  // -------------------------------------------------------------------------------------------------------------------
  let trackerKey = null;
  let reloadTracker = null;  // when its tab opens: it is read again only while it is shown
  const trackerStops = [];
  cleanup(() => trackerStops.splice(0).forEach((fn) => fn()));

  // Players get their own slots, whoever runs the game every player slot; rebuilt only when that list changes (a claim,
  // an assignment). Without a slot, where to get one.
  function syncTracker() {
    const slots = game.slots.filter((s) => s.type === 1 && (manage || s.mine));
    const key = slots.length ? slots.map((s) => s.slot).join(",") : `none:${game.claimable}`;
    if (key === trackerKey) return;
    trackerKey = key;
    trackerStops.splice(0).forEach((fn) => fn());
    reloadTracker = null;
    clear(trackerHost);
    if (slots.length) trackerHost.append(trackerSection(slots));
    else {
      trackerHost.append(h("div", { class: "section" }, empty(t("No slot of yours in this game"), game.claimable
        ? t("The tracker follows the slots you play. Find yours on the Players tab and press “{button}”.", { button: t("This is mine") })
        : t("The tracker follows the slots you play."))));
    }
  }

  // Which slot the tracker shows: a button with its name and game, opening the list of slots, the viewer's own first,
  // each with its game and how far it got (as the game page knows it when the list opens). Many slots get a filter.
  function slotPicker(slots, value, onPick) {
    const FILTER_FROM = 8;
    const latest = (slot) => game.slots.find((s) => s.slot === slot) || slots.find((s) => s.slot === slot);
    const label = h("span", { class: "slot-pick-label" });
    const button = h("button", { class: "btn slot-pick", type: "button" }, label, icon("expand", 14));
    const filter = h("input", { class: "input", type: "search", placeholder: t("Player or game…"), "aria-label": t("Find a slot") });
    const list = h("div", { class: "slot-menu-list" });
    const menu = h("div", { class: "menu slot-menu", role: "menu" },
      slots.length >= FILTER_FROM ? h("div", { class: "slot-menu-filter" }, filter) : null, list);
    const byName = (a, b) => a.name.localeCompare(b.name, undefined, { numeric: true, sensitivity: "base" });
    const mixed = slots.some((s) => s.mine) && slots.some((s) => !s.mine);  // only then is "you" news

    const drawLabel = () => {
      const s = latest(value);
      button.title = `${s.name} (${s.game})`;
      clear(label).append(h("span", { class: "slot-pick-name" }, s.name), h("span", { class: "slot-pick-game" }, s.game),
        s.mine && mixed ? badge(t("you"), "accent") : null);
    };
    const option = (slot, tagMine) => {
      const s = latest(slot);
      const on = s.slot === value;
      return h("button", { class: "menu-item slot-option", type: "button", role: "menuitemradio", "aria-checked": String(on),
        onclick: () => {
          wrap.close();
          button.focus();
          if (on) return;
          value = s.slot;
          drawLabel();
          onPick(s.slot);
        } },
        h("span", { class: "slot-option-text" }, h("span", { class: "slot-option-name" }, s.name, s.mine && tagMine ? [" ", badge(t("you"), "accent")] : null),
          h("span", { class: "muted small" }, s.game)),
        h("span", { class: "menu-value" }, s.goal_at ? badge(t("Goal"), "ok") : s.released_at ? badge(t("Released"), "ok")
          : s.locations ? h("span", { title: t("Locations checked") }, `${s.checked}/${s.locations}`) : null),
        h("span", { class: "slot-option-check" }, on ? icon("check", 14) : null));
    };
    const drawList = () => {
      const q = filter.value.trim().toLowerCase();
      const shown = slots.map((s) => latest(s.slot)).filter((s) => !q || `${s.name} ${s.game}`.toLowerCase().includes(q));
      const mine = shown.filter((s) => s.mine).sort(byName);
      const others = shown.filter((s) => !s.mine).sort(byName);
      const both = mine.length && others.length;
      clear(list).append(
        both ? h("div", { class: "menu-note" }, plural(mine.length, "Your slot", "Your slots")) : null,
        mine.map((s) => option(s.slot, mixed && !both)),  // under their heading they need no mark
        both ? [h("div", { class: "menu-sep" }), h("div", { class: "menu-note" }, t("The other players"))] : null,
        others.map((s) => option(s.slot, false)),
        shown.length ? null : h("div", { class: "menu-note" }, t("Nothing matches.")));
    };

    filter.oninput = drawList;
    filter.addEventListener("keydown", (e) => {  // Enter takes the first that matches
      if (e.key !== "Enter") return;
      e.preventDefault();
      list.querySelector(".slot-option")?.click();
    });
    const wrap = dropdown(button, menu, {
      onOpen: () => {
        filter.value = "";
        drawList();
        if (slots.length >= FILTER_FROM) filter.focus();
        else menu.querySelector("[aria-checked=true]")?.focus();
        menu.querySelector("[aria-checked=true]")?.scrollIntoView({ block: "nearest" });
      },
      stretch: () => matchMedia("(max-width: 600px)").matches,
    });
    wrap.classList.add("slot-pick-wrap");
    trackerStops.push(() => wrap.close());
    drawLabel();
    return wrap;
  }

  function trackerSection(slots) {
    let current = (slots.find((s) => s.mine) || slots[0]).slot;
    let tab = "items", data = null, loaded = "";
    const openPlaces = new Set();  // the groups of locations opened by hand, kept open while the list is drawn anew
    const picker = slots.length > 1 ? slotPicker(slots, current, (slot) => {
      current = slot;
      loaded = "";
      data = null;
      drawWaiting();
      clear(content).append(h("span", { class: "muted" }, t("Loading…")));
      load();
    }) : null;
    const search = h("input", { class: "input", type: "search", placeholder: t("Filter…"), "aria-label": t("Filter the tracker") });
    const summary = h("div", { class: "muted small" });
    const rulesHost = h("div", { class: "row", style: { gap: "8px 16px" } });
    const waitingHost = h("div");
    let waitingPanel = null;
    const drawWaiting = () => {
      waitingPanel = slots.find((s) => s.slot === current)?.mine && !game.race_mode ? waitingOnPanel(current) : null;
      clear(waitingHost).append(waitingPanel ?? "");
    };
    drawWaiting();
    const tabs = h("div", { class: "tabs", role: "tablist" });
    const content = h("div");
    const byName = (a, b) => a.localeCompare(b, undefined, { numeric: true, sensitivity: "base" });
    const matches = (...texts) => {
      const q = search.value.trim().toLowerCase();
      return !q || texts.some((text) => (text || "").toLowerCase().includes(q));
    };
    const itemLabel = (name, flags) => h("span", { class: flags & 1 ? "slot-name" : "" }, name,
      flags & 4 ? [" ", badge(t("trap"), "bad")] : flags & 1 ? null : flags & 2 ? [" ", badge(t("useful"), "muted")] : null);

    // The items list in the order picked: by name, by how many, or by when the last one came (the column headers, or
    // on a phone, where the table has none, a list above it); remembered in this browser
    const ITEM_ORDER_KEY = "apm-tracker-items-order";
    const FIRST_WAY = { name: "asc", count: "desc", time: "desc" };  // a column's direction when it is picked
    let itemOrder = { key: "name", dir: "asc" };
    try {
      const [key, dir] = (localStorage.getItem(ITEM_ORDER_KEY) || "").split(":");
      if (Object.hasOwn(FIRST_WAY, key) && ["asc", "desc"].includes(dir)) itemOrder = { key, dir };
    } catch { /* private mode: by name */ }
    // picking the column the list is in order of already turns it around
    const orderItems = (key, dir = itemOrder.key !== key ? FIRST_WAY[key] : itemOrder.dir === "asc" ? "desc" : "asc") => {
      itemOrder = { key, dir };
      try { localStorage.setItem(ITEM_ORDER_KEY, `${key}:${dir}`); } catch { /* for this visit only */ }
      draw();
    };
    // "5 min ago" goes stale while the list stays as it is: each load brings the times shown up to date
    const clocks = [];
    const when = (at) => {
      const text = fmtAgo(at);
      const node = document.createTextNode(String(text));
      clocks.push([node, text]);
      return node;
    };

    function itemsTab() {
      const since = data.new_since;  // the player was away: what came since is new to them
      const groups = new Map();
      for (const it of data.items) {
        const g = groups.get(it.item) || { name: it.item, count: 0, flags: it.flags, last: it, fresh: 0 };
        g.count += 1;
        g.last = it;
        if (since && it.at > since) g.fresh += 1;
        groups.set(it.item, g);
      }
      const compare = {
        name: (a, b) => byName(a.name, b.name),
        count: (a, b) => a.count - b.count,
        time: (a, b) => (a.last.at || 0) - (b.last.at || 0),  // the starting inventory and unknown times count as oldest
      }[itemOrder.key];
      const way = itemOrder.dir === "asc" ? 1 : -1;
      const rows = [...groups.values()].filter((g) => matches(g.name, g.last.from, g.last.location))
        .sort((a, b) => way * compare(a, b) || byName(a.name, b.name));
      if (!data.items.length) return h("p", { class: "muted" }, t("Nothing received yet."));
      clocks.length = 0;
      const columns = [["name", t("Item")], ["count", t("Count")], ["time", t("Received")], [null, t("Last one from")]];
      const head = ([key, label]) => {
        if (!key) return h("th", {}, label);
        const on = itemOrder.key === key;
        return h("th", { "aria-sort": on ? (itemOrder.dir === "asc" ? "ascending" : "descending") : null },
          h("button", { class: `sort${on ? ` ${itemOrder.dir}` : ""}`, type: "button", onclick: () => orderItems(key) },
            label, on ? icon("expand", 12) : null));
      };
      const phoneOrder = select([["time:desc", t("Newest first")], ["time:asc", t("Oldest first")], ["name:asc", t("Name, A to Z")],
        ["name:desc", t("Name, Z to A")], ["count:desc", t("Most first")], ["count:asc", t("Fewest first")]], `${itemOrder.key}:${itemOrder.dir}`);
      phoneOrder.setAttribute("aria-label", t("Order"));
      phoneOrder.onchange = () => { const [key, dir] = phoneOrder.value.split(":"); orderItems(key, dir); };
      return h("div", { class: "stack tight" },
        h("div", { class: "narrow-only" }, phoneOrder),
        h("div", { class: "table-wrap" }, h("table", { class: "table" },
          h("thead", {}, h("tr", {}, columns.map(head))),
          h("tbody", {}, rows.map((g) => h("tr", {},
            h("td", {}, itemLabel(g.name, g.flags),
              // "new" when all of them are, "1 new" of three
              g.fresh ? [" ", badge(g.fresh === g.count ? t("new") : plural(g.fresh, "1 new", "{n} new"), "accent")] : null),
            h("td", {}, g.count > 1 ? `× ${g.count}` : ""),
            h("td", g.last.at ? { title: fmtDate(g.last.at) } : { class: "muted" }, g.last.at ? when(g.last.at) : "—"),
            h("td", { class: "muted" }, g.last.start ? t("Starting inventory")
              : g.last.from === data.name ? t("Your own world · {location}", { location: g.last.location }) : `${g.last.from} · ${g.last.location}`)))))));
    }

    // A long list of locations is grouped by the place in their names ("Alpine Skyline - Bird Pass Fork",
    // "Act Completion (Award Ceremony)"), each place a group that opens; a place with only a few is not worth a group
    const GROUP_FROM = 30, GROUP_MIN = 3;
    const placeOf = (name) => {
      const dash = name.indexOf(" - ");
      // a bracket before the dash holds the rest: "Act Completion (Time Rift - Alpine Skyline)"
      const bracket = name.match(/^(.+?) \((.+)\)$/);
      if (bracket && (dash < 0 || bracket[1].length < dash)) return [bracket[1], bracket[2]];
      return dash > 0 ? [name.slice(0, dash), name.slice(dash + 3)] : [null, name];
    };
    function locationsTab() {
      const visible = data.locations.filter((l) => matches(l.location));
      const open = visible.filter((l) => !l.checked).map((l) => l.location).sort(byName);
      const done = visible.filter((l) => l.checked).map((l) => l.location).sort(byName);
      const totals = new Map();  // every location of a place, checked or not: "3 left of 12"
      for (const l of data.locations) {
        const [place] = placeOf(l.location);
        if (place) totals.set(place, (totals.get(place) || 0) + 1);
      }
      const chips = (names) => h("div", { class: "chips" }, names.map((n) => h("span", { class: "chip" }, n)));
      const list = (names) => {
        if (data.locations.length < GROUP_FROM) return chips(names);
        const groups = new Map(), loose = [];
        for (const name of names) {
          const [place, rest] = placeOf(name);
          if (place && totals.get(place) >= GROUP_MIN) {
            if (!groups.has(place)) groups.set(place, []);
            groups.get(place).push(rest);
          } else loose.push(name);
        }
        if (groups.size < 2) return chips(names);
        const filtering = !!search.value.trim();
        return h("div", { class: "place-groups" },
          [...groups.keys()].sort(byName).map((place) => {
            const group = h("details", { class: "place-group", open: filtering || openPlaces.has(place) },
              h("summary", {}, h("span", { class: "grow", title: place }, place),
                h("span", { class: "muted small" }, t("{n} of {total}", { n: groups.get(place).length, total: totals.get(place) }))),
              chips(groups.get(place)));
            group.addEventListener("toggle", () => { if (group.open) openPlaces.add(place); else openPlaces.delete(place); });
            return group;
          }),
          loose.length ? chips(loose) : null);
      };
      return h("div", { class: "stack" },
        h("div", { class: "stack tight" }, h("strong", {}, t("Still to check ({n})", { n: open.length })),
          open.length ? list(open) : h("span", { class: "muted" }, data.locations.some((l) => !l.checked) ? t("Nothing matches.") : t("Everything is checked."))),
        done.length ? h("details", {}, h("summary", { class: "muted" }, t("Checked ({n})", { n: done.length })), h("div", { style: { marginTop: "8px" } }, list(done))) : null);
    }

    const HINT_LABELS = { 0: t("Not found yet"), 10: t("No priority"), 20: t("Avoid"), 30: t("Priority") };
    const HINT_CHOICES = [10, 30, 20];  // what the receiver can mark a hint as, in the order Archipelago's client has
    const HINT_RANK = { 30: 0, 0: 1, 10: 1, 20: 2 };  // the items others need most come first

    // The player marks a hint for one of their items: the player in whose world it is sees that in their client
    function hintPicker(x) {
      const running = game.state === "running";
      const picker = select([...(HINT_CHOICES.includes(x.status) ? [] : [[x.status, HINT_LABELS[x.status] || HINT_LABELS[0]]]),
        ...HINT_CHOICES.map((status) => [status, HINT_LABELS[status]])], x.status);
      Object.assign(picker, { disabled: !running, title: running ? t("Tell the others how much you need this item") : t("Start the server first") });
      picker.style.maxWidth = "180px";
      picker.setAttribute("aria-label", t("Status of the hint for {item}", { item: x.item }));
      picker.onchange = async () => {
        picker.disabled = true;
        try {
          const result = await api("PUT", `/api/games/${id}/slots/${current}/hints/${x.finder_slot}/${x.location_id}`, { status: Number(picker.value) });
          x.status = result.status;
          toast(t("Marked {item} as {status}", { item: x.item, status: HINT_LABELS[x.status] }), "success");
        } catch (err) {
          toast(err.message, "error");
        }
        draw();
      };
      return picker;
    }

    function hintsTab() {
      const canMark = slots.find((s) => s.slot === current)?.mine;
      const status = (x, mine) => {
        if (x.found) return badge(t("Found"), "ok");
        if (mine && canMark && x.location_id != null) return hintPicker(x);
        return x.status === 30 ? badge(HINT_LABELS[30], "warn") : h("span", { class: "muted" }, HINT_LABELS[x.status] || HINT_LABELS[0]);
      };
      const table = (hints, mine) => h("div", { class: "table-wrap" }, h("table", { class: "table" },
        h("thead", {}, h("tr", {}, [t("Item"), mine ? t("Is at") : t("For"), t("Status")].map((text) => h("th", {}, text)))),
        h("tbody", {}, hints.map((x) => h("tr", { style: x.found ? { opacity: 0.6 } : undefined },
          h("td", {}, itemLabel(x.item, x.flags)),
          h("td", {}, mine ? [x.location, h("div", { class: "muted small" }, x.finder === data.name ? t("in your own world") : t("in {player}'s world", { player: x.finder }),
            x.entrance ? ` · ${x.entrance}` : "")] : [x.receiver, h("div", { class: "muted small" }, t("at {location}", { location: x.location }), x.entrance ? ` · ${x.entrance}` : "")]),
          h("td", {}, status(x, mine)))))));
      const forMe = data.hints.filter((x) => x.for_me && matches(x.item, x.location, x.finder, x.entrance));
      const inMine = data.hints.filter((x) => !x.for_me && x.in_my_world && matches(x.item, x.location, x.receiver, x.entrance))
        .sort((a, b) => a.found - b.found || (HINT_RANK[a.status] ?? 1) - (HINT_RANK[b.status] ?? 1));
      if (!data.hints.length) return h("p", { class: "muted" }, t("No hints yet. Ask for one in your client with !hint followed by an item name."));
      return h("div", { class: "stack" },
        h("div", { class: "stack tight" }, h("strong", {}, t("Where your items are")),
          canMark && forMe.some((x) => !x.found) ? h("span", { class: "muted small" }, t("Mark the items you need most as priority, and those you can do without as avoid: whoever has them in their world sees it in their client.")) : null,
          forMe.length ? table(forMe, true) : h("span", { class: "muted" }, t("None."))),
        h("div", { class: "stack tight" }, h("strong", {}, t("Other players' items in your world")), inMine.length ? table(inMine, false) : h("span", { class: "muted" }, t("None."))));
    }

    // Hint points, and !release and !collect as the server's rules allow them now (the server has the last word)
    const ACTIONS = {
      release: { label: t("Release my items"), title: t("Release your items?"),
        hint: t("Sends the items still in your world to their players (!release)"),
        confirm: t("Every item still in your world goes to the player it belongs to, as if you had checked all your locations. This cannot be undone."),
        done: t("Released: your remaining items are on their way to their players."),
        after_goal: t("Release: once you reach your goal"), automatic: t("Release: happens by itself when you reach your goal"),
        disabled: t("Release: turned off on this server") },
      collect: { label: t("Collect my items"), title: t("Collect your items?"),
        hint: t("Gets your items that are still in other worlds (!collect)"),
        confirm: t("Every item of yours still in another world comes to you, and the places they were in count as checked for their players. This cannot be undone."),
        done: t("Collected: your remaining items are on their way to you."),
        after_goal: t("Collect: once you reach your goal"), automatic: t("Collect: happens by itself when you reach your goal"),
        disabled: t("Collect: turned off on this server") },
    };
    function drawRules() {
      const points = data.hint_cost
        ? t("{points} hint points · a hint costs {cost}", { points: data.hint_points, cost: data.hint_cost })
        : t("{points} hint points · hints are free", { points: data.hint_points });
      let next = null;
      const affordable = data.hint_cost ? Math.floor(data.hint_points / data.hint_cost) : 0;
      const checksToGo = data.points_per_check ? Math.ceil((data.hint_cost - data.hint_points) / data.points_per_check) : 0;
      if (affordable > 0) {
        next = plural(affordable, "enough for {n} hint", "enough for {n} hints");
      } else if (data.hint_cost && checksToGo > 0) {
        next = plural(checksToGo, "next hint after {n} more check", "next hint after {n} more checks");
      } else if (data.hint_cost) {
        next = t("checks earn no hint points on this server");
      }
      const mine = slots.find((s) => s.slot === current)?.mine;
      const running = game.state === "running";
      const controls = mine ? Object.entries(ACTIONS).map(([key, a]) => {
        const rule = data[key];
        if (rule === "done") return null;
        if (rule !== "available") return h("span", { class: "muted small" }, a[rule]);
        const button = h("button", { class: "btn sm", type: "button", disabled: !running, title: running ? a.hint : t("Start the server first") }, a.label);
        button.onclick = action(async () => {
          if (!(await confirmDialog(a.confirm, { title: a.title, confirmText: a.label, danger: true }))) return;
          const result = await post(`/api/games/${id}/slots/${current}/action`, { action: key });
          toast(result.done ? a.done : tServer(result.message), result.done ? "success" : "error", result.done ? 4500 : 8000);
          if (result.done) setTimeout(load, 2500);  // the server saves right away; the tracker reads the save
        });
        return button;
      }) : [];
      clear(rulesHost).append(h("span", { class: "small" }, points, next ? h("span", { class: "muted" }, " · ", next) : null), ...controls.filter(Boolean));
    }

    function draw() {
      if (!data) return;
      drawRules();
      const checked = data.locations.filter((l) => l.checked).length;
      const openHints = data.hints.filter((x) => !x.found && x.for_me).length;
      clear(summary).append(live(() => [
        plural(data.items.length, "{n} item received", "{n} items received"),
        plural(data.locations.length, "{checked} of {n} location checked", "{checked} of {n} locations checked", { checked }),
        plural(openHints, "{n} open hint", "{n} open hints"),
      ].join(" · ")), data.goal ? [" · ", badge(t("Goal complete"), "ok")]
        : game.slots.find((s) => s.slot === current)?.released_at ? [" · ", badge(t("Released"), "ok")] : null);
      const labels = { items: t("Items ({n})", { n: data.items.length }),
        locations: t("Locations ({n})", { n: `${checked}/${data.locations.length}` }), hints: t("Hints ({n})", { n: data.hints.length }) };
      clear(tabs).append(["items", "locations", "hints"].map((key) => h("button", { class: "tab", type: "button", role: "tab",
        "aria-selected": String(key === tab), "aria-current": key === tab ? "page" : undefined,
        onclick: () => { tab = key; draw(); } }, labels[key])));
      clear(content).append({ items: itemsTab, locations: locationsTab, hints: hintsTab }[tab]());
    }

    async function load() {
      for (const [node, text] of clocks) node.textContent = String(text);
      try {
        const fresh = await get(`/api/games/${id}/slots/${current}/tracker`);
        const sig = JSON.stringify(fresh) + game.state;  // the buttons need a running server
        if (!isCurrent() || sig === loaded) return;
        if (loaded) waitingPanel?.refresh();  // something changed since it was shown
        loaded = sig;
        data = fresh;
        draw();
      } catch (err) {
        clear(content).append(banner("error", icon("alert", 16), err.message));
      }
    }
    search.oninput = draw;
    content.append(h("span", { class: "muted" }, t("Loading…")));
    load();
    reloadTracker = load;
    // the server reads the save again only when it changed, so asking often is cheap
    every(10000, () => (panes.tracker.hidden ? null : load()), (fn) => trackerStops.push(fn));
    return h("div", { class: "section" }, h("div", { class: "card stack" },
      h("div", { class: "card-head tracker-head" }, h("h2", {}, manage && !slots.some((s) => s.mine) ? t("Tracker") : t("Your tracker")), picker),
      summary, rulesHost, waitingHost, h("div", { class: "row spread" }, tabs, h("div", { style: { minWidth: "200px" } }, search)), content,
      h("p", { class: "muted small" }, t("Read from the server's save, so it can be up to a minute behind the game."))));
  }
  function applyGame(next) {
    game = next;
    if (signature() !== drawnSignature) drawLive();
  }
  async function refresh() {
    const next = await get(`/api/games/${id}`);
    if (isCurrent()) applyGame(next);
  }

  // -------------------------------------------------------------------------------------------------------------------
  // administration
  // -------------------------------------------------------------------------------------------------------------------
  function settingsSection() {
    const opts = game.options;
    const name = h("input", { class: "input", value: game.name, maxLength: 120 });
    const port = h("input", { class: "input", type: "number", min: 1024, max: 65535, value: game.port ?? "" });
    const password = h("input", { class: "input", value: game.password ?? "", placeholder: t("none"), autocomplete: "off" });
    const adminPassword = h("input", { class: "input", value: game.server_password ?? "", placeholder: t("none (no remote admin)"), autocomplete: "off" });
    const visibility = select([["participants", t("Only players in the game")], ["all", t("Every user on this server")]], game.visibility);
    const singleClaim = checkbox(t("Players may claim only one slot each"), game.single_claim,
      t("Administrators can still assign more slots to someone by hand."));
    const claimable = checkbox(t("Let users claim unowned slots themselves"), game.claimable,
      t("Handy when you upload a seed and your friends should pick their own slot."));
    const notes = h("textarea", { class: "input", rows: 2, maxLength: 2000, placeholder: t("Only visible to whoever runs this game") }, game.notes ?? "");
    const shareSpoiler = checkbox(t("Share the spoiler log with the players when everyone has finished"), game.share_spoiler_when_done,
      t("When every player has reached their goal or released their items (or you move the game to the archive), the spoiler log becomes visible to every player in the game."));
    const rules = serverOptionsForm(opts);
    // the Archipelago version the server runs on: the server's own, or one installed besides it
    const versionChoices = [["", t("This server's ({version})", { version: apVersions.default || "?" })],
      ...apVersions.versions.filter((v) => v.status === "installed" || v.version === game.ap_version_own)
        .map((v) => [v.version, v.status === "installed" ? v.version : t("{version} (not installed)", { version: v.version })])];
    if (game.ap_version_own && !versionChoices.some(([value]) => value === game.ap_version_own)) {
      versionChoices.push([game.ap_version_own, t("{version} (not installed)", { version: game.ap_version_own })]);
    }
    const apVersion = select(versionChoices, game.ap_version_own || "");
    // after how many days without playing, while the others play on, a player is reminded (null: the server's default)
    const remindChoices = [["", game.remind_days_default ? plural(game.remind_days_default, "As on this server (after {n} day)", "As on this server (after {n} days)")
      : t("As on this server (never)")], ["0", t("Never")],
      ...[1, 2, 3, 5, 7, 14].map((n) => [String(n), plural(n, "After {n} day", "After {n} days")])];
    if (game.remind_days != null && !remindChoices.some(([value]) => value === String(game.remind_days))) {
      remindChoices.push([String(game.remind_days), plural(game.remind_days, "After {n} day", "After {n} days")]);
    }
    const remind = select(remindChoices, game.remind_days == null ? "" : String(game.remind_days));
    // a planned start; the field holds minutes, so an unchanged value is not sent back
    let plannedValue = toLocalInput(game.start?.at);
    const startAt = h("input", { class: "input", type: "datetime-local", value: plannedValue });
    const openMinutes = h("input", { class: "input", type: "number", min: 0, max: 1440, value: game.start?.open_minutes ?? 10 });
    const countdown = checkbox(t("Count down to the start in every client"), game.start ? game.start.countdown : true,
      t("Archipelago's countdown, so that everyone starts at the same moment, as in a race."));
    // the game's own Discord channel
    const webhook = h("input", { class: "input", type: "url", value: game.discord_webhook_url ?? "", autocomplete: "off",
      placeholder: t("Empty: the main channel") });
    const webhookStatus = h("div");
    const drawWebhookStatus = (status) => clear(webhookStatus).append(deliveryStatus(status) || "");
    drawWebhookStatus(game.notify_status);
    const testWebhook = h("button", { class: "btn", type: "button" }, icon("bell", 14), t("Send a test message"));
    testWebhook.onclick = action(async () => {
      const result = await post(`/api/games/${id}/test-notification`, { discord_webhook_url: webhook.value.trim() || null });
      drawWebhookStatus(result.notify_status);
      toast(t("Test message sent. Check your Discord channel."), "success");
    });
    const save = h("button", { class: "btn primary", type: "button" }, t("Save settings"));
    save.onclick = action(async () => {
      const options = rules.read();
      const body = { name: name.value, password: password.value, server_password: adminPassword.value, options,
        visibility: visibility.value, claimable: claimable.input.checked, single_claim: singleClaim.input.checked,
        notes: notes.value, share_spoiler_when_done: shareSpoiler.input.checked, discord_webhook_url: webhook.value.trim(),
        start_open_minutes: Number(openMinutes.value || 0), start_countdown: countdown.input.checked, ap_version: apVersion.value,
        remind_days: remind.value === "" ? null : Number(remind.value) };
      if (startAt.value !== plannedValue) body.start_at = fromLocalInput(startAt.value);
      if (port.value) body.port = Number(port.value);
      const result = await patch(`/api/games/${id}`, body);
      game = result;
      plannedValue = toLocalInput(game.start?.at);
      drawLive();
      toast(result.restart_required ? t("Saved. Restart the server for the changes to take effect.") : t("Settings saved"), "success");
    });
    return h("details", { class: "card" }, h("summary", {}, t("Settings")),
      h("div", { class: "stack" },
        h("div", { class: "form-grid" },
          field(t("Name"), name), field(t("Port"), port, t("Must be mapped in Docker. Takes effect after a restart.")),
          field(t("Room password"), password, t("Players need it to connect")),
          field(t("Remote admin password"), adminPassword, t("Lets clients use !admin; leave empty to disable")),
          field(t("Who can see this game"), visibility),
          field(t("Archipelago version"), apVersion, t("What the server runs, and what players need a client of. Further versions are installed under Admin → Settings."))),
        claimable, singleClaim, shareSpoiler, field(t("Notes"), notes),
        h("h3", {}, t("Planned start")),
        h("p", { class: "muted small" }, t("The server opens by itself before the start and is announced on Discord; until then only whoever runs the game can start it. The results time every goal from the start, to the second.")),
        h("div", { class: "form-grid" },
          field(t("Start time"), startAt, t("In your own time zone. Empty for no planned start.")),
          field(t("Open the server this many minutes before"), openMinutes)),
        countdown,
        h("h3", {}, t("Discord")),
        field(t("Webhook for this game"), webhook,
          t("Messages about this game (online, crashes, goals, hinted items found) go to this channel instead of the main one. Which kinds are sent is set under Admin → Settings.")),
        webhookStatus, h("div", { class: "row" }, testWebhook),
        field(t("Remind players who stopped playing"), remind,
          t("After this many days without playing, while the others play on, a player is reminded on their dashboard and on Discord, where they can ask to be mentioned. Players who said they are on a break are not reminded.")),
        h("h3", {}, t("Server rules")), rules.node,
        h("div", { class: "row" }, save)));
  }

  // A link that shows the game without signing in (spectate.py), for viewers and as an overlay in a stream
  function spectateSection() {
    const host = h("div", { class: "stack" });
    const draw = () => {
      const link = game.spectate;
      const intro = h("p", { class: "muted small" }, t("A link that shows this game without signing in: how far everyone got, the standings and race times. Nothing to connect with, and no user names. Open it for viewers, or add the overlay to OBS as a browser source."),
        " ", t("Everyone who sees the game finds it under Connect too, to pass it on."));
      if (!link) {
        clear(host).append(intro, h("div", { class: "row" }, h("button", { class: "btn", type: "button", onclick: action(async () => {
          applyGame(await post(`/api/games/${id}/spectate`));
          draw();
          toast(t("Spectator link made"), "success");
        }) }, icon("link", 14), t("Make a link"))));
        return;
      }
      const activityBox = checkbox(t("Also show what happens: items, hints, joins and goals"), link.activity, t("Never the chat. Hints show where items are, which is a spoiler for viewers who play along."));
      activityBox.input.onchange = action2(async () => {
        game = await patch(`/api/games/${id}`, { spectate_activity: activityBox.input.checked });
        draw();
      });
      clear(host).append(intro,
        field(t("Spectator page"), copyField(watchUrl(link.token))),
        field(t("Overlay for OBS"), copyField(watchUrl(link.token, true)), t("Transparent, with every player's progress and the race clock. A width of about 400 pixels suits it.")),
        activityBox,
        h("div", { class: "row" },
          h("a", { class: "btn", href: watchUrl(link.token), target: "_blank", rel: "noopener" }, icon("external", 14), t("Open")),
          h("button", { class: "btn", type: "button", onclick: action(async () => {
            if (!(await confirmDialog(t("The current link stops working. Everyone who should keep watching needs the new one."), { title: t("Make a new link?"), confirmText: t("New link") }))) return;
            applyGame(await post(`/api/games/${id}/spectate`));
            draw();
            toast(t("New spectator link made"), "success");
          }) }, icon("restart", 14), t("New link")),
          h("button", { class: "btn ghost", type: "button", onclick: action(async () => {
            applyGame(await del(`/api/games/${id}/spectate`));
            draw();
            toast(t("Spectating is turned off"), "success");
          }) }, t("Turn off"))));
    };
    draw();
    return h("details", { class: "card" }, h("summary", {}, t("Spectators")), host);
  }

  function filesSection() {
    const all = [...game.slots.flatMap((s) => s.files), ...game.shared_files];
    const slotChoices = [["", t("— none —")], ...game.slots.filter((s) => s.type === 1).map((s) => [s.slot, `#${s.slot} ${s.name}`])];
    const input = h("input", { type: "file", class: "input" });
    const slotSel = select(slotChoices, "");
    const pub = checkbox(t("Visible to every player in the game"), false);
    const upload = h("button", { class: "btn", type: "button" }, icon("upload", 14), t("Add file"));
    upload.onclick = action(async () => {
      if (!input.files[0]) throw new Error(t("Choose a file first"));
      const form = new FormData();
      form.append("file", input.files[0]);
      if (slotSel.value) form.append("slot", slotSel.value);
      form.append("public", pub.input.checked ? "true" : "false");
      game = await api("POST", `/api/games/${id}/files`, form);
      drawLive();
      redrawFiles();
      toast(t("File added"), "success");
    });
    const host = h("div", { class: "stack" });
    const kindBadge = { patch: "accent", spoiler: "warn", yaml: "muted", other: "muted" };
    const redrawFiles = () => {
      const files = [...game.slots.flatMap((s) => s.files), ...game.shared_files];
      clear(host).append(
        files.length ? h("div", { class: "table-wrap" }, h("table", { class: "table" },
          h("thead", {}, h("tr", {}, [t("File"), t("Type"), t("Assigned to"), t("Players can see"), "", ""].map((text) => h("th", {}, text)))),
          h("tbody", {}, files.map((f) => {
            const sel = select(slotChoices, f.slot ?? "");
            sel.onchange = action2(async () => { game = await patch(`/api/games/${id}/files/${f.id}`, { slot: sel.value === "" ? null : Number(sel.value) }); drawLive(); redrawFiles(); });
            const pubBox = h("input", { type: "checkbox", checked: f.public, "aria-label": t("Visible to everyone"),
              onchange: action2(async () => { game = await patch(`/api/games/${id}/files/${f.id}`, { public: pubBox.checked }); drawLive(); redrawFiles(); }) });
            return h("tr", {},
              h("td", {}, h("span", { class: "mono" }, f.filename), h("div", { class: "muted small" }, fmtBytes(f.size))),
              h("td", {}, badge(FILE_KINDS()[f.kind] || f.kind, kindBadge[f.kind])), h("td", {}, sel),
              h("td", {}, f.kind === "patch" ? h("span", { class: "muted small" }, t("its owner")) : null, pubBox),
              h("td", {}, h("a", { class: "btn sm ghost icon-only", href: `/api/games/${id}/files/${f.id}`, "aria-label": t("Download") }, icon("download", 14))),
              h("td", {}, h("button", { class: "btn sm ghost icon-only", type: "button", "aria-label": t("Delete"),
                onclick: action(async () => { if (await confirmDialog(t("Delete {name}?", { name: f.filename }), { danger: true, confirmText: t("Delete") })) { game = await del(`/api/games/${id}/files/${f.id}`); drawLive(); redrawFiles(); } }) }, icon("trash", 14))));
          })))) : h("p", { class: "muted" }, t("No files.")));
    };
    redrawFiles();
    return h("details", { class: "card" }, h("summary", {}, t("Files ({n})", { n: all.length })),
      h("div", { class: "stack" },
        h("p", { class: "muted small" }, t("Patch files go to the owner of the slot they are assigned to. Spoiler logs and YAMLs stay hidden unless you share them.")),
        host, h("hr"),
        h("div", { class: "form-grid" }, field(t("Add a file"), input), field(t("Assign to slot"), slotSel)), pub,
        h("div", { class: "row" }, upload,
          h("a", { class: "btn", href: `/api/games/${id}/multidata` }, icon("download", 14), t("Download multiworld data")))));
  }

  function consoleSection() {
    const out = h("div", { class: "console", tabIndex: 0, "aria-label": t("Server log") });
    const input = h("input", { class: "input mono", placeholder: t("Server command, e.g. /send Alice Hammer or /help"), autocomplete: "off" });
    let after = 0, timer = null, polling = false;
    const addLines = (lines) => {
      const pinned = out.scrollTop + out.clientHeight >= out.scrollHeight - 24;
      for (const line of lines) {
        const cls = line.text.startsWith("> ") ? "cmd" : line.text.startsWith("---") ? "sys" : /\b(error|exception|traceback)\b/i.test(line.text) ? "err" : "";
        out.append(h("div", { class: cls }, line.text));
      }
      while (out.childElementCount > 1500) out.firstChild.remove();
      if (pinned) out.scrollTop = out.scrollHeight;
    };
    const poll = async () => {
      if (polling) return;
      polling = true;
      try {
        const r = await get(`/api/games/${id}/log?after=${after}`);
        if (r.lines.length) addLines(r.lines);
        after = r.last;
      } catch { /* the next tick retries */ } finally { polling = false; }
    };
    const send = async () => {
      const text = input.value.trim();
      if (!text) return;
      input.value = "";
      try { await post(`/api/games/${id}/command`, { command: text }); setTimeout(poll, 300); } catch (err) { toast(err.message, "error"); input.value = text; }
    };
    input.onkeydown = (e) => { if (e.key === "Enter") send(); };
    const details = h("details", { class: "card" }, h("summary", {}, t("Console")),
      h("div", { class: "stack" }, out,
        h("div", { class: "row" }, h("div", { class: "grow" }, input), h("button", { class: "btn", type: "button", onclick: send }, t("Send"))),
        h("p", { class: "muted small" }, t("Commands run on the server console. Type /help to list them."))));
    details.addEventListener("toggle", () => {
      clearInterval(timer);
      if (details.open) { poll(); timer = setInterval(() => { if (!document.hidden) poll(); }, 1500); }
    });
    cleanup(() => clearInterval(timer));
    return details;
  }

  function backupsSection() {
    const host = h("div", { class: "stack" });
    const draw = (data) => {
      clear(host).append(
        h("p", { class: "muted small" }, t("While the save changes, a copy is kept every {minutes} minutes (the latest {keep}), and one before every reset or restore. Restoring needs the server stopped; the current progress is kept as a backup first.",
          { minutes: data.interval_minutes, keep: data.keep_auto })),
        data.backups.length ? h("div", { class: "table-wrap" }, h("table", { class: "table" },
          h("thead", {}, h("tr", {}, [t("Progress as of"), t("Kind"), t("Size"), ""].map((text) => h("th", {}, text)))),
          h("tbody", {}, data.backups.map((b) => h("tr", {},
            h("td", {}, fmtDate(b.saved_at), h("div", { class: "muted small" }, fmtAgo(b.saved_at))),
            h("td", {}, BACKUP_REASONS()[b.reason] || b.reason),
            h("td", { class: "muted" }, fmtBytes(b.size)),
            h("td", { class: "actions" }, h("div", { class: "row", style: { justifyContent: "flex-end" } },
              h("button", { class: "btn sm", type: "button", disabled: isActive(game), title: isActive(game) ? t("Stop the server first") : undefined,
                onclick: action(async () => {
                  if (!(await confirmDialog(t("The game goes back to its progress of {date}. The current progress is kept as a backup.", { date: fmtDate(b.saved_at) }),
                    { title: t("Restore this backup?"), confirmText: t("Restore") }))) return;
                  applyGame(await post(`/api/games/${id}/backups/${encodeURIComponent(b.name)}/restore`));
                  toast(t("Backup restored. Start the server to continue from there."), "success");
                  await load();
                }) }, icon("restart", 14), t("Restore")),
              h("a", { class: "btn sm ghost icon-only", href: `/api/games/${id}/backups/${encodeURIComponent(b.name)}`, title: t("Download"), "aria-label": t("Download") }, icon("download", 14)),
              h("button", { class: "btn sm ghost icon-only", type: "button", title: t("Delete"), "aria-label": t("Delete"), onclick: action(async () => {
                if (await confirmDialog(t("Delete this backup?"), { danger: true, confirmText: t("Delete") })) draw(await del(`/api/games/${id}/backups/${encodeURIComponent(b.name)}`));
              }) }, icon("trash", 14))))))))) : h("p", { class: "muted" }, data.has_save ? t("No backups yet.") : t("No backups yet: the game has no saved progress.")),
        h("div", { class: "row" }, h("button", { class: "btn", type: "button", disabled: !data.has_save, onclick: action(async () => {
          draw(await post(`/api/games/${id}/backups`));
          toast(t("Backup made"), "success");
        }) }, icon("download", 14), t("Back up now"))));
    };
    const load = async () => draw(await get(`/api/games/${id}/backups`));
    const details = h("details", { class: "card" }, h("summary", {}, t("Backups")), host);
    details.addEventListener("toggle", () => { if (details.open) load().catch((err) => toast(err.message, "error")); });
    return details;
  }

  // Moving a game here from archipelago.gg: its progress comes from the room's tracker (ggimport.py)
  function importSection() {
    const room = h("input", { class: "input", placeholder: "https://archipelago.gg/room/…", autocomplete: "off" });
    const go = h("button", { class: "btn", type: "button" }, icon("download", 14), t("Take over the progress"));
    const note = h("p", { class: "muted small" });
    const sync = () => {
      go.disabled = isActive(game);
      setText(note, isActive(game) ? t("Stop the server first") : "");
    };
    go.onclick = action(async () => {
      if (!room.value.trim()) throw new Error(t("Paste the address of the room first"));
      if (!(await confirmDialog(t("The progress of this game is replaced by the room's. The current progress is kept as a backup."),
        { title: t("Take over the progress?"), confirmText: t("Take over") }))) return;
      const result = await post(`/api/games/${id}/import-gg`, { room: room.value.trim() });
      applyGame(result);
      const r = result.imported;
      toast(t("Taken over: {checked} locations checked, {received} items received, {hints} hints.", r)
        + (r.patches ? ` ${plural(r.patches, "{n} patch file downloaded.", "{n} patch files downloaded.")}` : ""), "success", 9000);
      room.value = "";
    });
    const details = h("details", { class: "card" }, h("summary", {}, t("Move from archipelago.gg")),
      h("div", { class: "stack" },
        h("p", { class: "muted small" }, t("Continue a game that was hosted on archipelago.gg here. archipelago.gg does not hand out a room's multiworld, so add this game from the zip the generator made (the one uploaded there), then paste the room's address: the locations checked, the items received, the hints and who reached their goal are taken from the room's tracker.")),
        h("p", { class: "muted small" }, t("The room must hold this very multiworld. Hint points already spent and what some games keep in the server's data storage are not carried over. Patch files this game has none of yet are downloaded from the room. Let everyone stop playing there first: the tracker is up to a minute behind.")),
        h("div", { class: "row" }, h("div", { class: "grow" }, room), go), note));
    details.addEventListener("toggle", sync);
    return details;
  }

  function dangerSection() {
    return h("details", { class: "card" }, h("summary", {}, t("Danger zone")),
      h("div", { class: "stack" },
        h("div", { class: "row spread" },
          h("div", {}, h("strong", {}, t("Reset progress")), h("div", { class: "muted small" }, t("Deletes the server's save so the game starts from zero. The server must be stopped. A backup is made first, so this can be undone under Backups."))),
          h("button", { class: "btn danger", type: "button", disabled: isActive(game) || !game.has_save, onclick: action(async () => {
            if (!(await confirmDialog(t("All progress, received items and hints go back to zero. A backup of the current progress is made first."), { title: t("Reset progress?"), danger: true, confirmText: t("Reset") }))) return;
            applyGame(await post(`/api/games/${id}/reset-save`));
            toast(t("Progress reset"), "success");
          }) }, t("Reset progress"))),
        h("div", { class: "row spread" },
          h("div", {}, h("strong", {}, t("Delete this game")), h("div", { class: "muted small" }, t("Removes the multiworld, its save and all files for every player."))),
          h("button", { class: "btn danger", type: "button", onclick: action(async () => {
            if (!(await confirmDialog(t("“{name}” and everything stored for it will be deleted.", { name: game.name }), { title: t("Delete game?"), danger: true, confirmText: t("Delete game") }))) return;
            await del(`/api/games/${id}`);
            toast(t("Game deleted"), "success");
            location.hash = "#/games";
          }) }, icon("trash", 14), t("Delete game")))));
  }

  // -------------------------------------------------------------------------------------------------------------------
  // -------------------------------------------------------------------------------------------------------------------
  // the page in five parts: playing the game, its players, the tracker, its spheres, and running it; and for the
  // administrators where the items lie
  // -------------------------------------------------------------------------------------------------------------------
  const runs = manage || game.can_archive;
  const group = (title, ...sections) => h("div", { class: "section stack" }, h("h2", {}, title), ...sections);
  const panes = {
    play: h("div", {}, awayHost, infoHost, chatHost),
    players: h("div", {}, progressHost, slotsHost),
    tracker: h("div", {}, trackerHost),
    spheres: h("div", {}),
    spoiler: admin ? h("div", {}) : null,
    manage: runs ? h("div", {}) : null,
  };
  const spheres = sphereSection(id, { cleanup, shown: () => !panes.spheres.hidden });
  panes.spheres.append(spheres.node);
  const spoiler = admin ? spoilerSection(id, { cleanup, shown: () => !panes.spoiler.hidden }) : null;
  if (spoiler) panes.spoiler.append(spoiler.node);
  const consoleCard = manage ? consoleSection() : null;
  if (manage) {
    panes.manage.append(
      group(t("Server"), settingsSection(), consoleCard),
      group(t("Files and saves"), filesSection(), backupsSection(), importSection()),
      group(t("Sharing"), spectateSection()),
      group(t("Ending the game"), archiveHost, dangerSection()));
  } else if (runs) {  // a player who generated the game (and so may archive it) without running it
    panes.manage.append(group(t("Ending the game"), archiveHost));
  }
  const tabs = [["play", t("Play")], ["players", t("Players")], ["tracker", t("Tracker")], ["spheres", t("Spheres")],
    admin ? ["spoiler", t("Spoiler")] : null,
    runs ? ["manage", t("Manage")] : null].filter(Boolean);
  const tabBar = h("div", { class: "tabs page-tabs", role: "tablist" });
  function showTab(next, first = false) {
    clear(tabBar).append(tabs.map(([key, label]) => h("button", { class: "tab", type: "button", role: "tab",
      "aria-selected": String(key === next), "aria-current": key === next ? "page" : undefined, onclick: () => showTab(key) }, label)));
    for (const [key, pane] of Object.entries(panes)) if (pane) pane.hidden = key !== next;
    if (next === "tracker" && !first) reloadTracker?.();  // (it loaded as the page was drawn)
    if (next === "spheres") spheres.load();
    if (next === "spoiler") spoiler.load();
    // in the address, so a reload or a link opens the same part (without a step in the browser's history)
    const [path] = location.hash.split("?");
    history.replaceState(null, "", next === "play" ? path : `${path}?tab=${next}`);
  }
  const asked = query.get("tab");
  if (asked === "console" && consoleCard) consoleCard.open = true;
  root.append(headerHost, tabBar, ...Object.values(panes).filter(Boolean));
  drawLive();
  showTab(asked === "console" ? "manage" : panes[asked] ? asked : "play", true);
  every(4000, refresh, cleanup);
  if (wakes()) wake().catch((err) => toast(err.message, "error"));
}

// change handlers on plain elements still need error toasts
function action2(fn) {
  return async (event) => {
    try { await fn(event); } catch (err) { toast(err.message, "error"); }
  };
}
