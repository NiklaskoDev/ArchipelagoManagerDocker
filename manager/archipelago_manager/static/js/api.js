// Thin fetch wrapper plus the small amount of global state the UI needs.
import { t, tServer } from "./i18n.js";

export const state = {
  user: null,
  status: null,        // /api/auth/status: version, permissions, registration
};

export class ApiError extends Error {
  constructor(message, status, data) {
    super(message);
    this.text = message;  // a Text (i18n.js): shown on the page, it follows a change of language
    this.status = status;
    this.data = data;
  }
}

let onUnauthorized = () => {};
export function setUnauthorizedHandler(fn) { onUnauthorized = fn; }

// The build of the web UI this page runs, from the address its scripts came from (/v/<build>/js/api.js; main.ui_build).
// Every API answer names the server's (X-UI-Build): when they differ, a new version of the manager was installed while
// the page ran, or a browser brought the page back as it was, and the page reloads (app.js, watch.js).
const PAGE_BUILD = /^\/v\/([^/]+)\//.exec(new URL(import.meta.url).pathname)?.[1] ?? null;
let serverBuild = null;
let onOutdated = () => {};
export function setOutdatedHandler(fn) { onOutdated = fn; }
// the build the server has, once it is not this page's
export const newerBuild = () => serverBuild;

function noteBuild(response) {
  const build = response.headers.get("X-UI-Build");
  if (!PAGE_BUILD || !build || build === PAGE_BUILD || build === serverBuild) return;
  serverBuild = build;
  onOutdated(build);
}

// Reloads the page for the server's build, once per tab and build: should the reload bring the same old page back
// (a cache that keeps pages), the page stays rather than reloading again and again.
export function reloadForBuild(build) {
  try {
    if (sessionStorage.getItem("apm-reloaded-for") === build) return false;
    sessionStorage.setItem("apm-reloaded-for", build);
  } catch { /* storage unavailable: reload anyway */ }
  location.reload();
  return true;
}

function describe(data, fallback) {
  const detail = data && data.detail;
  if (typeof detail === "string") return tServer(detail);
  if (Array.isArray(detail)) {  // pydantic validation errors
    return detail.map((d) => `${(d.loc || []).slice(1).join(".") || t("value")}: ${d.msg}`).join("; ");
  }
  return fallback;
}

// The last answer to each GET, with its ETag (main.JSONAnswers). Asked again, as the pages that update themselves are
// every few seconds (live.js), the server answers 304 Not Modified when nothing changed, and the answer comes from here
// instead of being sent again. Kept as text, so that what a page does with its copy cannot change the next one; and
// forgotten when someone signs in or out.
const answers = new Map();
const KEEP_ANSWERS = 40;  // the least recently used go first
const KEEP_AT_MOST = 2_000_000;  // characters: a larger answer is not kept

function remember(path, answer) {
  answers.delete(path);
  if (!answer.etag || answer.text.length > KEEP_AT_MOST) return;
  answers.set(path, answer);
  if (answers.size > KEEP_ANSWERS) answers.delete(answers.keys().next().value);
}

export async function api(method, path, body, { raw = false } = {}) {
  const headers = { "X-Requested-With": "archipelago-manager" };
  const init = { method, headers, credentials: "same-origin" };
  if (body instanceof FormData) {
    init.body = body;
  } else if (body !== undefined) {
    headers["Content-Type"] = "application/json";
    init.body = JSON.stringify(body);
  }
  const reusable = method === "GET" && !raw;
  const known = reusable ? answers.get(path) : undefined;
  if (known) headers["If-None-Match"] = known.etag;
  if (method !== "GET" && path.startsWith("/api/auth/")) answers.clear();  // someone signing in or out, for example
  let response;
  try {
    response = await fetch(path, init);
  } catch {
    throw new ApiError(t("Cannot reach the server. Check your connection."), 0);
  }
  noteBuild(response);
  if (response.status === 304 && known) {
    remember(path, known);
    return JSON.parse(known.text);
  }
  if (raw && response.ok) return response;
  const type = response.headers.get("content-type") || "";
  let data = await response.text().catch(() => "");
  if (type.includes("json")) {
    const text = data;
    try { data = JSON.parse(text); } catch { data = null; }
    if (reusable && response.ok) remember(path, { etag: response.headers.get("ETag"), text });
  }
  if (!response.ok) {
    if (response.status === 401) answers.clear();
    if (response.status === 401 && state.user) onUnauthorized();
    throw new ApiError(describe(data, t("Request failed ({status})", { status: response.status })), response.status, data);
  }
  return data;
}

// A file as the whole body of a POST, telling how much of it went (fetch cannot): for a backup of everything, which
// can be large. Answers and errors as api() has them.
export function upload(path, file, onProgress = () => {}) {
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    xhr.open("POST", path);
    xhr.setRequestHeader("X-Requested-With", "archipelago-manager");
    xhr.upload.onprogress = (event) => { if (event.lengthComputable) onProgress(event.loaded / event.total); };
    xhr.upload.onload = () => onProgress(1);
    xhr.onerror = () => reject(new ApiError(t("Cannot reach the server. Check your connection."), 0));
    xhr.onload = () => {
      let data = xhr.responseText;
      try { data = JSON.parse(data); } catch { /* not JSON: an error page on the way, such as a proxy's */ }
      if (xhr.status >= 200 && xhr.status < 300) return resolve(data);
      if (xhr.status === 401 && state.user) onUnauthorized();
      reject(new ApiError(describe(data, t("Request failed ({status})", { status: xhr.status })), xhr.status, data));
    };
    xhr.send(file);
  });
}

export const get = (path) => api("GET", path);
export const post = (path, body) => api("POST", path, body ?? {});
export const patch = (path, body) => api("PATCH", path, body);
export const put = (path, body) => api("PUT", path, body);
export const del = (path) => api("DELETE", path);

export const isAdmin = () => state.user?.role === "admin";
// Organizers add games, generate and open sign-up rounds, and run those, without administering the server
export const isOrganizer = () => ["admin", "organizer"].includes(state.user?.role);
export const canGenerate = () => isOrganizer() || !!state.status?.permissions?.generate;

export async function refreshStatus() {
  state.status = await get("/api/auth/status");
  state.user = state.status.user;
  return state.status;
}
