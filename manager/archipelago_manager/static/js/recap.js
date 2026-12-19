// The recap of a game that is over (GET /api/games/{id}/recap, games/recap.py), above its results: how long it took,
// the items found and given away, the hints, the first and last goal, the sphere the game took longest to get to, and
// per player what they gave the others and their longest stretch without a check.
import { h, fmtSpan } from "./util.js";
import { t, plural, locale } from "./i18n.js";
import { raceTime } from "./progresschart.js";

const number = (n) => n.toLocaleString(locale);

function tile(value, label, sub) {
  return h("div", { class: "tile" }, h("div", { class: "value" }, value), h("div", { class: "label" }, label),
    sub ? h("div", { class: "sub muted small" }, sub) : null);
}

export function recapSection(r) {
  // a race is timed to the second, from its planned start
  const span = (seconds) => (r.race ? raceTime(seconds) : fmtSpan(seconds));
  const goal = (g, label) => (g ? tile(g.name, label, g.after != null ? t("after {time}", { time: span(g.after) }) : null) : null);
  const players = [...r.players].sort((a, b) => b.for_others - a.for_others || a.name.localeCompare(b.name));
  return h("div", { class: "section" }, h("div", { class: "card stack" },
    h("div", { class: "card-head" }, h("h2", {}, t("Recap"))),
    h("div", { class: "grid tiles" },
      tile(r.duration != null ? span(r.duration) : "—", t("Playing time")),
      tile(number(r.found), t("Items found"),
        plural(r.for_others, "{n} of them for another player", "{n} of them for other players")),
      r.generous ? tile(r.generous.name, t("Gave the others the most"), plural(r.generous.count, "{n} item", "{n} items")) : null,
      tile(number(r.hints), t("Hints used")),
      goal(r.first_goal, t("First goal")),
      goal(r.last_goal, t("Last goal")),
      r.slowest ? tile(t("Sphere {n}", { n: r.slowest.sphere }), t("Slowest sphere"),
        t("{time} after the one before", { time: fmtSpan(r.slowest.after) })) : null),
    h("div", { class: "table-wrap" }, h("table", { class: "table" },
      h("thead", {}, h("tr", {}, [t("Player"), t("Items for others"), t("Hints used"), t("Longest without a check")]
        .map((text) => h("th", {}, text)))),
      h("tbody", {}, players.map((p) => h("tr", {},
        h("td", {}, h("span", { class: "slot-name" }, p.name)),
        h("td", {}, number(p.for_others)),
        h("td", {}, number(p.hints)),
        h("td", {}, p.longest_wait != null ? fmtSpan(p.longest_wait) : h("span", { class: "muted" }, "—"))))))),
    h("p", { class: "muted small", style: { margin: 0 } },
      r.slowest ? t("The slowest sphere is the one the game took longest to get to: from half of the locations of the sphere before it being found to half of its own.") : null,
      r.slowest ? " " : null,
      t("A stretch without a check runs from the start, or the check before, to the next check, or until the player was done; read from the server's save about once a minute."))));
}
