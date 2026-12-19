// A user's profile (accounts/profiles.py): their picture and name, how the viewer stands with them, and how they play:
// their games and goals, how many locations they checked, how fast they reach a goal, the games they play most, and
// their latest games. The numbers count all their games; the list names only the ones the viewer sees.
import { h, clear, fmtAgo, fmtDay, fmtSpan } from "../util.js";
import { get } from "../api.js";
import { badge, empty, progressBar, progressLabelChars } from "../components.js";
import { t, plural, locale } from "../i18n.js";
import { avatar, friendControl, roleBadge } from "../people.js";
import { loadCovers, cover } from "../covers.js";

const OUTCOMES = () => ({ playing: badge(t("Playing"), "accent"), finished: badge(t("Finished"), "ok"), aborted: badge(t("Aborted"), "muted") });
const number = (n) => n.toLocaleString(locale);
const percent = (part, whole) => (whole ? Math.round((part / whole) * 100) : 0);

export default async function render({ root, params, isCurrent, setTitle }) {
  let name;
  try { name = decodeURIComponent(params[0]); } catch { name = params[0]; }
  const host = h("div");
  root.append(host);

  async function load() {
    const [p] = await Promise.all([get(`/api/profiles/${encodeURIComponent(name)}`), loadCovers()]);
    if (!isCurrent()) return;
    setTitle(p.username);
    draw(p);
  }

  function tile(value, label, sub) {
    return h("div", { class: "tile" }, h("div", { class: "value" }, value), h("div", { class: "label" }, label),
      sub ? h("div", { class: "sub muted small" }, sub) : null);
  }

  function draw(p) {
    const s = p.stats;
    const about = [t("Member since {date}", { date: fmtDay(p.member_since) }),
      s.last_played ? t("last played {ago}", { ago: fmtAgo(s.last_played) }) : null].filter(Boolean);
    const between = p.me ? [h("span", { class: "muted small" }, t("This is you."))]
      : [friendControl(p, load),
        p.friends_since ? h("span", { class: "muted small" }, t("Friends since {date}", { date: fmtDay(p.friends_since) })) : null,
        p.games_together ? h("span", { class: "muted small" }, plural(p.games_together, "{n} game together", "{n} games together")) : null];
    const fastest = s.fastest_goal;
    const outcomes = [s.playing ? plural(s.playing, "{n} ongoing", "{n} ongoing") : null,
      s.finished ? plural(s.finished, "{n} finished", "{n} finished") : null,
      s.aborted ? plural(s.aborted, "{n} aborted", "{n} aborted") : null].filter(Boolean);
    const most = p.worlds.length ? Math.max(...p.worlds.map((w) => w.slots)) : 0;
    const labelChars = progressLabelChars(p.recent.map((g) => [g.checked, g.locations]));

    clear(host).append(
      h("div", { class: "profile-head" }, avatar(p.username, p.avatar, 88),
        h("div", { class: "stack tight" },
          h("h1", {}, p.username, p.role !== "user" ? [" ", roleBadge(p.role)] : null, p.disabled ? [" ", badge(t("disabled"), "bad")] : null),
          h("p", { class: "muted" }, about.flatMap((part, i) => (i ? [" · ", part] : [part]))),
          h("div", { class: "row" }, between.filter(Boolean)))),

      h("div", { class: "grid tiles profile-stats" },
        tile(number(s.games), t("Games"), outcomes.length ? outcomes.flatMap((o, i) => (i ? [" · ", o] : [o])) : null),
        tile(`${number(s.goals)} / ${number(s.slots)}`, t("Goals reached"),
          s.slots ? t("{pct}% of their slots", { pct: percent(s.goals, s.slots) }) : null),
        tile(number(s.checked), t("Locations checked"),
          s.locations ? t("{pct}% of {total}", { pct: percent(s.checked, s.locations), total: number(s.locations) }) : null),
        tile(fastest ? fmtSpan(fastest.seconds) : "—", t("Fastest goal"),
          fastest?.game ? h("a", { href: `#/games/${fastest.game.id}` }, fastest.game.name) : null),
        tile(s.average_goal ? fmtSpan(s.average_goal) : "—", t("Average time to a goal")),
        tile(number(s.friends), t("Friends")),
        tile(number(s.generated), t("Games generated")),
        tile(number(s.yamls), t("YAMLs"), s.signups ? plural(s.signups, "in {n} sign-up round", "in {n} sign-up rounds") : null)),

      // a bar chart, not progress: no track behind the bars, each as long as its slots next to the most played game's,
      // with the slots that reached their goal as its solid part
      h("div", { class: "section" }, h("div", { class: "section-head" }, h("h2", {}, t("Most played"))),
        p.worlds.length ? h("div", { class: "card stack tight" }, p.worlds.map((w) => h("div", { class: "world-bar" },
          h("span", { class: "world-name with-cover" }, cover(w.game, "cover-sm"), h("span", {}, w.game)),
          h("div", { class: "world-amount", "aria-hidden": "true" },
            h("div", { class: "world-slots", style: { width: `${percent(w.slots, most)}%` } },
              h("div", { class: "world-goals", style: { width: `${percent(w.goals, w.slots)}%` } }))),
          h("span", { class: "muted small" }, plural(w.slots, "{n} slot", "{n} slots"), " · ", plural(w.goals, "{n} goal", "{n} goals")))),
          h("p", { class: "muted small" }, t("Each bar is measured against their most played game; its solid part is the slots that reached their goal.")))
          : h("p", { class: "muted" }, t("No games yet"))),

      h("div", { class: "section" }, h("div", { class: "section-head" }, h("h2", {}, t("Latest games"))),
        p.recent.length ? h("div", { class: "card flush table-wrap" }, h("table", { class: "table" },
          h("thead", {}, h("tr", {}, [t("Game"), t("Slots"), t("Progress"), t("Status"), t("Last played")].map((text) => h("th", {}, text)))),
          h("tbody", {}, p.recent.map((g) => h("tr", {},
            h("td", {}, h("a", { href: `#/games/${g.id}`, class: "slot-name" }, g.name),
              h("div", { class: "muted small" }, plural(g.players, "{n} player", "{n} players"))),
            h("td", {}, g.slots.map((slot) => h("div", {}, slot.name, h("span", { class: "muted small" }, ` · ${slot.game}`),
              slot.goal ? [" ", badge(t("goal"), "ok")] : slot.released ? [" ", badge(t("released"), "ok")] : null))),
            h("td", {}, progressBar(g.checked, g.locations, { compact: true, labelChars })),
            h("td", {}, OUTCOMES()[g.outcome], g.status ? h("div", { class: "muted small" }, statusText(g)) : null),
            h("td", { class: "muted" }, g.last_check ? fmtAgo(g.last_check) : "—"))))))
          : empty(t("No games to show"), p.stats.games ? t("Their games are not open to you.") : null)));
  }

  function statusText(g) {
    const said = { playing: t("Playing"), stuck: t("Stuck"), away: t("On a break") }[g.status];
    return g.status_note ? `${said}: ${g.status_note}` : said;
  }

  try {
    await load();
  } catch (err) {
    if (err.status !== 404) throw err;
    setTitle(name);
    clear(host).append(empty(t("There is no such user"), t("Nobody here is called {name}.", { name })));
  }
}
