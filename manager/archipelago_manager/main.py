"""Application entry point."""
from __future__ import annotations

import asyncio
import functools
import gzip
import hashlib
import logging
import mimetypes
import os
import posixpath
import re
import stat
import time
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from starlette.datastructures import Headers, MutableHeaders
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.staticfiles import NotModifiedResponse

from . import __version__, notify
from .notify import push
from .archipelago import apbridge, sources, updates, versions
from .core import audit, db
from .games import backups, reminders, schedule
from .generation import signups
from .core.config import CONFIG
from .generation.jobs import GENERATION
from .games.rooms import ROOMS
from .games.textclient import TEXT_CLIENTS
from .routes import admin, apworlds, auth, configs, friends, games, jobs, roms
from .routes import presets as preset_routes, profiles as profile_routes, push as push_routes, tokens, versions as version_routes
from .routes import signups as signup_routes
from .routes import sources as source_routes
from .routes import covers as cover_routes
from .core.security import CSRF_HEADER, CSRF_VALUE, SAFE_METHODS, bearer_token, token_for_request, user_for_request

log = logging.getLogger("archipelago_manager")
STARTED = time.time()  # tells a page waiting for a restart (a restore of everything) that it happened

STATIC_DIR = Path(__file__).resolve().parent / "static"
# Python knows it only from 3.13 on; browsers read the web app manifest (static/manifest.webmanifest) by it
mimetypes.add_type("application/manifest+json", ".webmanifest")

# Images may also come from Discord's image server: the pictures of linked Discord accounts (discord_auth.avatar_url)
CONTENT_SECURITY_POLICY = ("default-src 'self'; img-src 'self' data: https://cdn.discordapp.com; "
                           "style-src 'self' 'unsafe-inline'; "
                           "frame-ancestors 'none'; base-uri 'none'; form-action 'self'")


async def init_archipelago() -> None:
    """Prepares the Archipelago side in the background so the web UI is available immediately."""
    try:
        await apbridge.get_where()
        async with apworlds.CHANGES:  # an install that comes in while the server starts waits for this
            await apbridge.sync_apworlds()
            await apworlds.adopt_orphans()
    except apbridge.APBridgeError as e:
        apbridge.STATE.error = str(e)
        log.error("Archipelago is not usable: %s", e)
        return
    await ROOMS.start_saved()
    await apworlds.refresh_load_status()
    await ROOMS.catch_up_history()
    log.info("Archipelago %s ready, %d games available", apbridge.ap_version(),
             len(apbridge.installed_games(include_hidden=True)))
    # The yaml templates and options forms, made now when the games changed (a new version, a custom game), rather
    # than while the first player to open "New config" waits for them
    try:
        await apbridge.ensure_templates()
    except apbridge.APBridgeError as e:
        log.warning("Could not prepare the yaml templates and options forms: %s", e)
    for row in db.query("SELECT version FROM ap_versions WHERE status = 'installed'"):
        if versions.present(row["version"]):  # what the further versions offer, for checks and the settings page
            try:
                await apbridge.extra_info(row["version"])
            except apbridge.APBridgeError as e:
                log.error("Archipelago %s is not usable: %s", row["version"], e)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    restored = backups.apply_restore()  # a backup of everything an admin put back, before the database opens
    db.init_db()
    db.analyze()
    if restored:
        audit.restored(restored)
    signups.count_slots()
    versions.reset()
    audit.prune()
    auth.bootstrap_admin()
    auth.prepare_setup()
    ROOMS.reset()
    notify.start()
    push.start()
    await GENERATION.start()
    tasks = [asyncio.create_task(init_archipelago()), asyncio.create_task(ROOMS.watch_progress()),
             asyncio.create_task(ROOMS.watch_idle()), asyncio.create_task(ROOMS.watch_certificate()),
             asyncio.create_task(signups.run_periodically()), asyncio.create_task(TEXT_CLIENTS.run_periodically()),
             asyncio.create_task(schedule.run_periodically()), asyncio.create_task(reminders.run_periodically()),
             asyncio.create_task(db.analyze_periodically())]
    if CONFIG.update_check:  # both talk to GitHub on their own, which UPDATE_CHECK=false rules out
        tasks.append(asyncio.create_task(updates.run_periodically()))
        tasks.append(asyncio.create_task(sources.run_periodically()))
    log.info("Archipelago Manager %s listening, data in %s", __version__, CONFIG.data_dir)
    yield
    for task in [*tasks, versions.STATE.task]:
        if task:
            task.cancel()
    await GENERATION.stop()
    await TEXT_CLIENTS.shutdown()
    await ROOMS.shutdown()
    notify.stop()
    push.stop()


class BodyLimit:
    """Rejects oversized request bodies before Starlette spools them to disk.

    FastAPI reads a form, files and all, before the route checks who is asking. So the limit depends on the session up
    front: without one only the tiny sign-in requests fit, and only the uploads of those allowed to upload may be large.
    Everything else is a small JSON document or a handful of yaml files.
    """

    ANONYMOUS_LIMIT = 64 * 1024
    SMALL_LIMIT = 16 * 1024 * 1024
    PLAYER_APWORLD_LIMIT = 100 * 1024 * 1024  # a submission still waits for approval; admins may upload more

    def __init__(self, app) -> None:
        self.app = app

    def limit_for(self, scope) -> int:
        user = user_for_request(Request(scope))
        if user is None:
            return self.ANONYMOUS_LIMIT
        path, upload = scope["path"], CONFIG.max_upload_bytes + 1024 * 1024
        admin = user["role"] == "admin"
        if path == "/api/apworlds":
            return upload if admin else min(upload, self.PLAYER_APWORLD_LIMIT)
        if admin and path == "/api/roms":
            return upload  # base ROMs
        if admin and path == "/api/system/restore":
            return 1 << 50  # a backup of everything: only the free space limits it (routes/admin.py)
        if user["role"] in ("admin", "organizer") and (
                path == "/api/games" or (path.startswith("/api/games/") and path.endswith("/files"))):
            return upload  # multiworld zips, extra files of a game (whose game it is, the route checks)
        return self.SMALL_LIMIT

    async def __call__(self, scope, receive, send) -> None:
        if scope["type"] != "http" or scope["method"] not in ("POST", "PUT", "PATCH"):
            await self.app(scope, receive, send)
            return
        limit = self.limit_for(scope)
        declared = dict(scope["headers"]).get(b"content-length")
        started = False
        received = 0

        async def reject() -> None:
            body = b'{"detail":"The upload is too large"}'
            await send({"type": "http.response.start", "status": 413,
                        "headers": [(b"content-type", b"application/json"), (b"content-length", str(len(body)).encode()),
                                    (b"connection", b"close")]})
            await send({"type": "http.response.body", "body": body})

        if declared and declared.isdigit() and int(declared) > limit:
            await reject()
            return

        class TooLarge(Exception):
            pass

        async def counting_receive():
            nonlocal received
            message = await receive()
            if message["type"] == "http.request":
                received += len(message.get("body", b""))
                if received > limit:  # chunked uploads have no Content-Length to check up front
                    raise TooLarge
            return message

        async def tracking_send(message) -> None:
            nonlocal started
            started = started or message["type"] == "http.response.start"
            await send(message)

        try:
            await self.app(scope, counting_receive, tracking_send)
        except TooLarge:
            if not started:
                await reject()


app = FastAPI(title="Archipelago Manager", version=__version__, lifespan=lifespan,
              docs_url=None, redoc_url=None, openapi_url=None)


_proxy_warned = False


def _warn_about_untrusted_proxy(request: Request) -> None:
    """Behind a reverse proxy that FORWARDED_ALLOW_IPS does not list, every visitor seems to come from the proxy: they
    share one budget of failed logins, so a few wrong passwords lock everyone out. Say so once in the log."""
    global _proxy_warned
    forwarded = request.headers.get("x-forwarded-for")
    peer = request.client.host if request.client else None
    if _proxy_warned or not forwarded or not peer or forwarded.split(",")[-1].strip() == peer:
        return  # (uvicorn puts the forwarded address in place of the proxy's when it trusts the proxy)
    _proxy_warned = True
    log.warning("Requests arrive through a reverse proxy at %s that is not trusted, so all visitors look like %s. "
                "Set FORWARDED_ALLOW_IPS=%s on the container.", peer, peer, peer)


def _token_refusal(request: Request) -> JSONResponse | None:
    """Why a request with an API token cannot go ahead, if it cannot. Tokens do not manage tokens, passwords, sign-ins,
    Discord links or user accounts: a leaked token must not be able to lock its owner out, make itself new tokens or
    make an administrator of its own."""
    path = request.url.path
    if user_for_request(request) is None:
        return JSONResponse(status_code=401, content={"detail": "This API token is not valid (any more)"})
    if path.startswith("/api/tokens") or (path.startswith("/api/auth/") and path != "/api/auth/status") or (
            path.startswith("/api/users") and request.method not in SAFE_METHODS):
        return JSONResponse(status_code=403, content={"detail": "API tokens cannot be used for this. Sign in instead."})
    if request.method not in SAFE_METHODS and token_for_request(request)["access"] != "write":
        return JSONResponse(status_code=403, content={"detail": "This API token can only read"})
    return None


def _refusal(request: Request) -> JSONResponse | None:
    if request.url.path.startswith("/api/") and bearer_token(request) is not None:
        # A browser cannot send an Authorization header of its own choosing to another site without a CORS preflight,
        # which we never allow, so a token is no CSRF risk and needs no extra header
        return _token_refusal(request)
    # Browsers cannot attach a custom header to a cross-site request without a CORS preflight, which we never allow.
    # Requiring it on every state-changing call is therefore a complete CSRF defence next to the SameSite cookie.
    if (request.method not in SAFE_METHODS and request.url.path.startswith("/api/")
            and request.headers.get(CSRF_HEADER) != CSRF_VALUE):
        return JSONResponse(status_code=403, content={"detail": "Missing request header"})
    return None


def _secure(request: Request, response: Response) -> None:
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "same-origin"
    response.headers["Content-Security-Policy"] = CONTENT_SECURITY_POLICY
    if request.url.path.startswith("/api/"):
        # nothing of the API is kept, but what says itself how long (a game's cover, routes/covers.py)
        response.headers.setdefault("Cache-Control", "no-store")
        response.headers["X-UI-Build"] = ui_build()  # a page running another one reloads (api.js)
    elif "cache-control" not in response.headers:
        response.headers["Cache-Control"] = "no-cache"


SLOW_REQUEST = 5.0  # seconds
# Requests no page waits for: the settings page shows itself at once and fills in the data folder's size when it is known
NOT_WAITED_FOR = {"/api/system/data-size"}


def note_if_slow(request: Request, took: float) -> None:
    """Writes API requests that kept a page waiting to the log, by route (some paths hold a token): a page stays empty
    until its requests are answered, and the log then says which one held it up."""
    route = getattr(request.scope.get("route"), "path", "(no route)")
    if took >= SLOW_REQUEST and request.url.path.startswith("/api/") and route not in NOT_WAITED_FOR:
        log.warning("Slow request: %s %s took %.1f s", request.method, route, took)


@app.middleware("http")
async def around_requests(request: Request, call_next):
    """What every request goes through, in one middleware (each of Starlette's costs a quarter of a millisecond a
    request): the CSRF and token checks, the audit trail of administrators' changes and game starts and stops
    (audit.py, once they succeeded), security headers, and the log of slow requests."""
    started = time.monotonic()
    refusal = _refusal(request)
    if refusal is not None:
        return refusal
    _warn_about_untrusted_proxy(request)
    audited = user_for_request(request) if audit.watched(request) else None
    before = audit.target(request.url.path) if audited else None  # its name, before a delete takes it away
    response = await call_next(request)
    if audited is not None and response.status_code < 400:
        try:
            audit.finish(request, audited, before)
        except Exception:  # noqa: BLE001 - the change happened; a missing line must not turn it into an error
            log.exception("Writing the audit log failed")
    _secure(request, response)
    note_if_slow(request, time.monotonic() - started)
    return response


app.add_middleware(BodyLimit)


def _tags(if_none_match: str) -> set[str]:
    """The entity tags an If-None-Match header lists, compared weakly (as RFC 9110 has it for If-None-Match)."""
    return {tag.strip().removeprefix("W/") for tag in if_none_match.split(",") if tag.strip()}


class JSONAnswers:
    """The API's JSON answers on their way out, collected first: they come in parts (around_requests passes each on that
    way).

    - An answer to a GET carries an ETag, made from what it says. Pages ask again every few seconds (live.js) and mostly
      hear the same as before, so api.js sends back the ETag of what it has (If-None-Match) and, when nothing changed,
      gets 304 Not Modified without the answer: it keeps what it had. The answer is still worked out each time; what is
      saved is sending it.
    - Larger answers go gzipped to clients that take it: lists of games, a game with its slots and history, a game's
      options form (item and location names make a big game's half a megabyte, a tenth of that as gzip).

    Only JSON: downloads and the web UI's files (with ETags and compressed copies of their own, WebUIFiles) pass as
    they are."""

    MINIMUM = 1024  # bytes: a smaller answer saves less than compressing it costs
    IN_THREAD = 128 * 1024  # bytes: a larger one is compressed in a thread, so other requests do not wait for it

    def __init__(self, app) -> None:
        self.app = app

    async def __call__(self, scope, receive, send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        asked = Headers(scope=scope)
        compress = accepts(asked.get("accept-encoding", ""), "gzip")
        tag = scope["method"] == "GET" and scope["path"].startswith("/api/")
        if not (compress or tag):
            await self.app(scope, receive, send)
            return
        start = None  # a JSON answer's beginning, held back until its body is complete
        parts: list[bytes] = []

        async def send_on(message) -> None:
            nonlocal start
            if message["type"] == "http.response.start":
                headers = Headers(raw=message["headers"])
                media_type = headers.get("content-type", "").partition(";")[0].strip().lower()
                if media_type == "application/json" and "content-encoding" not in headers:
                    start = message
                    return
            elif message["type"] == "http.response.body" and start is not None:
                parts.append(message.get("body", b""))
                if message.get("more_body", False):
                    return
                body = b"".join(parts)
                headers = MutableHeaders(scope=start)
                if tag and start["status"] == 200 and "etag" not in headers:
                    etag = f'"{hashlib.blake2b(body, digest_size=16).hexdigest()}"'
                    # weak: the same for the gzipped answer and the plain one, which say the same
                    headers["ETag"] = f"W/{etag}"
                    if etag in _tags(asked.get("if-none-match", "")):
                        del headers["content-type"]
                        del headers["content-length"]
                        await send({**start, "status": 304})
                        await send({"type": "http.response.body", "body": b""})
                        start = None
                        return
                if compress and len(body) >= self.MINIMUM:
                    if len(body) >= self.IN_THREAD:
                        body = await asyncio.to_thread(gzip.compress, body, 6, mtime=0)
                    else:
                        body = gzip.compress(body, 6, mtime=0)
                    headers["Content-Encoding"] = "gzip"
                    headers["Content-Length"] = str(len(body))
                    headers.add_vary_header("Accept-Encoding")
                message = {"type": "http.response.body", "body": body}
                await send(start)
                start = None
            await send(message)

        await self.app(scope, receive, send_on)


app.add_middleware(JSONAnswers)


@app.exception_handler(apbridge.APBridgeError)
async def bridge_error(_request: Request, exc: apbridge.APBridgeError):
    return JSONResponse(status_code=503, content={"detail": str(exc)})


@app.get("/api/health")
def health() -> dict:
    return {"ok": True, "version": __version__, "started": STARTED, "archipelago": apbridge.ap_version(),
            # False until the list of installed games has been loaded (a few seconds after startup)
            "ready": apbridge.STATE.info is not None, "archipelago_error": apbridge.STATE.error}


for module in (auth, configs, apworlds, source_routes, games, jobs, signup_routes, admin, roms, version_routes, tokens,
               preset_routes, friends, push_routes, profile_routes, cover_routes):
    app.include_router(module.router)

def accepts(accept_encoding: str, coding: str) -> bool:
    """Whether an Accept-Encoding header takes a coding (gzip, br): by name or by "*", and not with q=0 ("gzip;q=0"
    turns it down even next to "*")."""
    weights = {}
    for part in accept_encoding.lower().split(","):
        name, *params = (piece.strip() for piece in part.split(";"))
        try:
            weights[name] = float(next((p[2:] for p in params if p.startswith("q=")), "1"))
        except ValueError:
            weights[name] = 0.0
    return weights.get(coding, weights.get("*", 0.0)) > 0


# The web UI's build: a name for its files as they are, worked out again at most every few seconds
UI_BUILD_SECONDS = 2.0
_ui_build: list = ["", 0.0]  # the name, and when it was worked out (time.monotonic)


def ui_build() -> str:
    """A name for the web UI's files as they are now, which changes whenever one of them does (a new image, an edit).

    The pages load their scripts and styles from /v/<it>/…, so that a new version comes from addresses no cache has
    seen: a browser keeps what it has for an address as long as it is told, and caches in between may tell it longer
    than the server does (Cloudflare's Browser Cache TTL turns "no-cache" into four hours). API answers carry it too
    (X-UI-Build), so that a page still running an older version finds out and reloads (api.js)."""
    now = time.monotonic()
    if not _ui_build[0] or now - _ui_build[1] > UI_BUILD_SECONDS:
        digest = hashlib.sha256()
        for path in sorted(STATIC_DIR.rglob("*")):
            try:
                info = path.stat()
            except OSError:  # gone while being looked at (a file replaced): the next look takes the new one
                continue
            if stat.S_ISREG(info.st_mode):
                digest.update(f"{path.relative_to(STATIC_DIR).as_posix()}\0{info.st_size}\0{info.st_mtime_ns}\n".encode())
        _ui_build[:] = [digest.hexdigest()[:16], now]
    return _ui_build[0]


# A page's own scripts and styles: src="js/app.js", href="style.css" (not an address of its own, nor a fragment)
_PAGE_ASSET = re.compile(r'\b(src|href)="(?![a-z][a-z0-9+.-]*:|/|#)([^"?#]+\.(?:js|css))"')


# A page's modules (<script type="module" src="js/app.js">), and what a module imports before it runs: import … from
# "./x.js", import "./x.js", export … from "./x.js" (not import("./x.js"), which loads a part of the app when it is needed)
_MODULE_SCRIPT = re.compile(r'<script\b(?=[^>]*\btype="module")[^>]*\bsrc="(?!/)([^"?#:]+\.js)"')
_STATIC_IMPORT = re.compile(r'(?<![\w$.])(?:import|export)\s*(?:[\w$*{}\s,]*?\bfrom\s*)?["\'](\.\.?/[^"\'?#]+\.js)["\']')


@functools.lru_cache(maxsize=16)
def module_imports(build: str, entry: str) -> tuple[str, ...]:
    """All the scripts the module entry (a path in STATIC_DIR) imports, directly or through others, in no set order.
    By build: another one may import other files."""
    found: dict[str, None] = {}
    todo = [entry]
    while todo:
        name = todo.pop()
        try:
            text = (STATIC_DIR / name).read_text(encoding="utf-8")
        except (OSError, ValueError):
            continue
        for spec in _STATIC_IMPORT.findall(text):
            path = posixpath.normpath(posixpath.join(posixpath.dirname(name), spec))
            if path != entry and path not in found and not path.startswith("../"):
                found[path] = None
                todo.append(path)
    return tuple(found)


def page_html(text: str, build: str, language: str | None = None) -> str:
    """A page of the web UI as browsers get it: its scripts and styles from /v/<build>/ (ui_build), and a modulepreload
    for each script its modules import. A browser otherwise finds them one level of imports at a time, a round trip
    each: app.js imports i18n.js, which imports …; with the list it asks for all of them at once. With a language
    (page_language), the dictionary i18n.js fetches first thing comes along too, rather than after the scripts."""
    imports = [path for entry in _MODULE_SCRIPT.findall(text) for path in sorted(module_imports(build, entry))]
    preload = "".join(f'<link rel="modulepreload" href="/v/{build}/{path}">\n' for path in imports)
    if language and "js/i18n.js" in imports:  # (as i18n.js fetches it: same address, same mode)
        preload += f'<link rel="preload" href="/v/{build}/js/i18n/{language}.json" as="fetch" crossorigin>\n'
    text = _PAGE_ASSET.sub(lambda m: f'{m[1]}="/v/{build}/{m[2]}"', text)
    return text.replace("</head>", preload + "</head>", 1) if preload else text


@functools.lru_cache(maxsize=1)
def dictionaries() -> frozenset[str]:
    """The languages the web UI has a dictionary for (static/js/i18n/<code>.json). English, its own, needs none."""
    return frozenset(path.stem for path in (STATIC_DIR / "js" / "i18n").glob("*.json"))


def page_language(cookie: str | None, accept_language: str) -> str | None:
    """The language of the dictionary a page will fetch, as i18n.js chooses it: the one chosen in this browser (which it
    keeps in a cookie for this), else the first the browser asks for that there is one for. None for English."""
    known = dictionaries() | {"en"}
    if cookie in known:
        return None if cookie == "en" else cookie
    asked = []
    for position, part in enumerate(accept_language.split(",")):
        tag, *params = (piece.strip() for piece in part.split(";"))
        try:
            weight = float(next((p[2:] for p in params if p.startswith("q=")), "1"))
        except ValueError:
            continue
        if weight > 0:
            asked.append((-weight, position, tag.split("-")[0].lower()))
    language = next((code for *_, code in sorted(asked) if code in known), "en")
    return None if language == "en" else language


# The compressed copies the image has next to each of the web UI's text files (docker/build-assets.mjs), best first:
# brotli is a sixth smaller than gzip, but browsers take it over HTTPS only
COMPRESSED_COPIES = (("br", ".br"), ("gzip", ".gz"))


class WebUIFiles(StaticFiles):
    """The web UI's files. The image has compressed copies next to each text file (docker/build-assets.mjs, which also
    takes the comments and spaces out of the scripts and styles); a browser gets the best one it takes instead.

    The pages (index.html, watch.html) name the build of the files they load (page_html), so a browser never keeps
    one: what it gets is always the current page, which brings the current scripts and styles."""

    pages = True

    def file_response(self, full_path, stat_result: os.stat_result, scope, status_code: int = 200) -> Response:
        if self.pages and str(full_path).endswith(".html"):
            request = Request(scope)
            language = page_language(request.cookies.get("apm-language"), request.headers.get("accept-language", ""))
            text = page_html(Path(full_path).read_text(encoding="utf-8"), ui_build(), language)
            return HTMLResponse(text, status_code=status_code, headers={"Cache-Control": "no-store"})
        request_headers = Headers(scope=scope)
        accept_encoding = request_headers.get("accept-encoding", "")
        response = None
        copies = False
        for coding, suffix in COMPRESSED_COPIES:
            try:
                copy_stat = os.stat(f"{full_path}{suffix}")
            except OSError:
                continue
            if not stat.S_ISREG(copy_stat.st_mode):
                continue
            copies = True
            if accepts(accept_encoding, coding):
                response = FileResponse(f"{full_path}{suffix}", status_code=status_code, stat_result=copy_stat,
                                        media_type=mimetypes.guess_type(str(full_path))[0] or "text/plain",
                                        headers={"Content-Encoding": coding})
                # the copies have the file's time, and two of the same size would otherwise have the same ETag
                response.headers["ETag"] = response.headers["etag"][:-1] + f'-{coding}"'
                break
        if not copies:
            return super().file_response(full_path, stat_result, scope, status_code)
        if response is None:
            response = FileResponse(full_path, status_code=status_code, stat_result=stat_result)
        response.headers["Vary"] = "Accept-Encoding"  # the answers differ by it, for caches in between
        if self.is_not_modified(response.headers, request_headers):
            return NotModifiedResponse(response.headers)
        return response


class BuildFiles(WebUIFiles):
    """The web UI's files at /v/<build>/…, the addresses its pages load scripts and styles from (page_html). Those of
    the current build never change, so browsers and caches may keep them for good. Another build's are gone: a page
    still running it gets "not found" for a part it loads later (a page of the app), and reloads (app.js)."""

    pages = False

    async def get_response(self, path: str, scope) -> Response:
        if scope["path_params"].get("build") != ui_build():
            raise StarletteHTTPException(status_code=404)
        response = await super().get_response(path, scope)
        response.headers["Cache-Control"] = "public, max-age=31536000, immutable"
        return response


app.mount("/v/{build}", BuildFiles(directory=STATIC_DIR), name="build")
app.mount("/", WebUIFiles(directory=STATIC_DIR, html=True), name="static")
