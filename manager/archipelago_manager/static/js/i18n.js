// The web UI in English, German, French or Dutch. English text is the key: t("Save") shows "Speichern" in German, and
// any text a dictionary does not have yet stays English instead of breaking the page.
//
// - t(text, { name }) fills in {name}; plural(n, one, other, vars) first picks the form for n (and fills in {n}).
// - The server answers in English. tServer() turns its messages into the chosen language: exact texts from the
//   "server" part of i18n/<language>.json, and messages with changing parts ("Game {0} not found") by their pattern.
// - What they give is a Text: a string that knows how it was made. It works wherever a string does, and turned into one
//   (`${text}`, text + "", a property of an element) it is in the language of that moment. Put on the page through
//   util.js (h(), append(), setText(), setAttribute()), it changes in place when the language does: setLanguage()
//   tells the page ("apm-language" on document), and util.js puts every such text in the new language. live(() => ...)
//   makes a Text of anything else, such as several texts put together.

// Each language by its own name
export const LANGUAGES = { en: "English", de: "Deutsch", fr: "Français", nl: "Nederlands" };
// Dates and numbers when the browser does not prefer a variant of the language (en-GB, fr-CA, nl-BE, ...)
const LOCALES = { en: "en", de: "de-DE", fr: "fr-FR", nl: "nl-NL" };
const STORAGE_KEY = "apm-language";

function stored() {
  try { return localStorage.getItem(STORAGE_KEY); } catch { return null; }
}

// The choice also goes into a cookie, so that the server can name its dictionary in the next page (main.py
// page_html), which the browser then fetches with the page's scripts instead of after them
function tellServer(code) {
  document.cookie = LANGUAGES[code] ? `${STORAGE_KEY}=${code}; path=/; max-age=31536000; samesite=lax`
    : `${STORAGE_KEY}=; path=/; max-age=0; samesite=lax`;
}

// The languages the browser asks for, best first. Some systems report tags Intl refuses ("en-US@posix"), which would
// break every date on the page, so those are left out.
function browserLocales() {
  const tags = navigator.languages?.length ? navigator.languages : [navigator.language || ""];
  return tags.flatMap((tag) => {
    try { return Intl.getCanonicalLocales(tag); } catch { return []; }
  });
}

// The language: as chosen in the user menu, else the first one the browser asks for that there is a dictionary for.
// These are live bindings: setLanguage() changes them, and every module that imports them sees the new value.
export let lang = LANGUAGES[stored()] ? stored()
  : browserLocales().map((tag) => tag.split("-")[0].toLowerCase()).find((code) => LANGUAGES[code]) || "en";
{  // a choice made before there was a cookie, or one made in this browser's other tab
  const chosen = LANGUAGES[stored()] ? stored() : null;
  const told = new RegExp(`(?:^|; )${STORAGE_KEY}=([^;]*)`).exec(document.cookie)?.[1] || null;
  if (told !== chosen) tellServer(chosen);
}
export let locale = LOCALES[lang];
let pluralRules = new Intl.PluralRules(locale);
let strings = {}, server = {}, patterns = [];
const loaded = { en: {} };  // the dictionaries fetched so far, so switching back is instant

async function dictionary(code) {
  if (!loaded[code]) {
    // from the build's own address, like this script (main.py page_html): the browser may keep it for good
    const response = await fetch(new URL(`./i18n/${code}.json`, import.meta.url));
    if (!response.ok) throw new Error(`HTTP ${response.status}`);
    loaded[code] = await response.json();
  }
  return loaded[code];
}

// Server messages with changing parts ("Game {0} not found") as patterns that find the parts again
function serverPatterns() {
  const found = [];
  for (const [key, value] of Object.entries(server)) {
    if (!/\{\d+\}/.test(key)) continue;
    const parts = key.split(/\{(\d+)\}/);  // text, index, text, index, ..., text
    const order = parts.filter((_, i) => i % 2).map(Number);
    const source = parts.map((part, i) => (i % 2 ? "([\\s\\S]+?)" : part.replace(/[.*+?^${}()|[\]\\]/g, "\\$&"))).join("");
    found.push({ re: new RegExp(`^${source}$`), order, value });
  }
  return found;
}

function use(code, words) {
  lang = code;
  // dates and numbers in the variant of the language the browser prefers, if it asks for one (en-GB, fr-CA, nl-BE, ...)
  locale = browserLocales().find((tag) => tag.split("-")[0].toLowerCase() === code) || LOCALES[code];
  pluralRules = new Intl.PluralRules(locale);
  ({ strings = {}, server = {} } = words);
  patterns = serverPatterns();
  document.documentElement.lang = code;
}

try {
  use(lang, await dictionary(lang));
} catch (err) {
  console.error("The translation could not be loaded", err);
  use(lang, {});  // English text, rather than no page at all
}

// A value that changes the direction of the text (a player name with such characters, say) is kept to itself, so it
// cannot turn the rest of the sentence around. Other values go in as they are.
const DIRECTION_CHANGES = /[\u202a-\u202e\u2066-\u2069]/;
const isolated = (value) => (DIRECTION_CHANGES.test(value) ? `\u2068${value}\u2069` : value);

function fill(text, vars) {
  return vars ? text.replace(/\{(\w+)\}/g, (match, name) => (name in vars ? isolated(String(vars[name])) : match)) : text;
}

export class Text extends String {
  constructor(make) {
    super(String(make()));
    this.make = make;  // may give a Text itself (fmtAgo gives t()'s)
  }

  toString() { return String(this.make()); }

  valueOf() { return this.toString(); }

  [Symbol.toPrimitive]() { return this.toString(); }
}

export const live = (make) => new Text(make);

export function t(text, vars) {
  return new Text(() => fill(strings[text] ?? text, vars));
}

// The singular is for whatever the language counts as one: 1 in English, German and Dutch, 0 and 1 in French
export function plural(n, one, other, vars) {
  return new Text(() => {
    const form = pluralRules.select(n) === "one" ? one : other;
    return fill(strings[form] ?? form, { n, ...vars });
  });
}

export function tServer(message) {
  return typeof message === "string" ? new Text(() => serverText(message)) : message;
}

function serverText(message, depth = 0) {
  if (lang === "en") return message;
  if (message in server) return server[message];
  if (message in strings) return strings[message];
  for (const { re, order, value } of patterns) {
    const match = re.exec(message);
    if (!match) continue;
    const values = {};
    // the changing parts may be English messages themselves ("Could not start: {0}")
    order.forEach((index, i) => { values[index] = depth < 2 ? serverText(match[i + 1], depth + 1) : match[i + 1]; });
    return value.replace(/\{(\d+)\}/g, (m, index) => (index in values ? values[index] : m));
  }
  return message;
}

// Switches the language without loading or drawing the page again: the dictionary first (if that fails, nothing
// changes), then the choice is kept in this browser and the page told, which puts its texts in the new language where
// they are (util.js). True if it changed.
export async function setLanguage(code) {
  if (!LANGUAGES[code] || code === lang) return false;
  use(code, await dictionary(code));
  try { localStorage.setItem(STORAGE_KEY, code); } catch { /* private mode: the choice lasts until reload only */ }
  tellServer(code);
  document.dispatchEvent(new Event("apm-language"));
  return true;
}
